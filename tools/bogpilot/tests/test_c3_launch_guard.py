"""Shell side of the comma 3 identity gate: c3_require_tici() in launch_env.sh and its call in
launch_chffrplus.sh. Every refusal must stop the launcher before any sudo, abctl, tmux, ln or manager step."""
import importlib.util
import os
import shutil
import signal
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASHES = [b for b in ("/bin/bash", "/opt/homebrew/bin/bash", "/usr/bin/bash") if os.path.exists(b)]
MODEL_PATH = "/sys/firmware/devicetree/base/model"

_spec = importlib.util.spec_from_file_location("c3_device_id_cases", Path(__file__).with_name("test_c3_device_id.py"))
_cases = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_cases)


def _gate(bash, model_path, log_dir):
  p = subprocess.run([bash, "-c", 'source "$1"; c3_require_tici "$2" "$3"', "x", str(ROOT / "launch_env.sh"), str(model_path), str(log_dir)],
                     capture_output=True, text=True, timeout=20)
  return p.returncode, p.stderr


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("data", _cases.ACCEPTED)
def test_tici_accepted(tmp_path, bash, data):
  model = tmp_path / "model"
  model.write_bytes(data)
  rc, err = _gate(bash, model, tmp_path / "log")
  assert rc == 0 and err == ""
  assert not (tmp_path / "log").exists()


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("data", _cases.REFUSED.values(), ids=_cases.REFUSED.keys())
def test_everything_else_refused(tmp_path, bash, data):
  model = tmp_path / "model"
  model.write_bytes(data)
  rc, err = _gate(bash, model, tmp_path / "log")
  assert rc == 1
  assert "unsupported hardware" in err
  assert len(list((tmp_path / "log").glob("bogpilot_c3_refused_*.log"))) == 1


@pytest.mark.parametrize("bash", BASHES)
def test_missing_model_file_refused(tmp_path, bash):
  rc, err = _gate(bash, tmp_path / "nope", tmp_path / "log")
  assert rc == 1 and "unreadable or missing" in err


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_unreadable_model_file_refused(tmp_path, bash):
  model = tmp_path / "model"
  model.write_bytes(b"comma tici\x00")
  model.chmod(0)
  try:
    rc, err = _gate(bash, model, tmp_path / "log")
  finally:
    model.chmod(stat.S_IRUSR | stat.S_IWUSR)
  assert rc == 1 and "unreadable or missing" in err


@pytest.mark.parametrize("bash", BASHES)
def test_directory_instead_of_model_refused(tmp_path, bash):
  rc, _ = _gate(bash, tmp_path, tmp_path / "log")
  assert rc == 1


@pytest.mark.parametrize("bash", BASHES)
def test_only_first_refusal_is_logged(tmp_path, bash):
  model = tmp_path / "model"
  model.write_bytes(b"comma mici\x00")
  for _ in range(3):
    assert _gate(bash, model, tmp_path / "log")[0] == 1
  assert len(list((tmp_path / "log").glob("bogpilot_c3_refused_*.log"))) == 1


@pytest.mark.parametrize("bash", BASHES)
def test_unwritable_log_dir_still_refuses(tmp_path, bash):
  model = tmp_path / "model"
  model.write_bytes(b"comma tizi\x00")
  blocker = tmp_path / "file"
  blocker.write_text("x")
  assert _gate(bash, model, blocker / "log")[0] == 1


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("data", _cases.ACCEPTED + list(_cases.REFUSED.values()))
def test_shell_and_python_agree(tmp_path, bash, data):
  model = tmp_path / "model"
  model.write_bytes(data)
  assert (_gate(bash, model, tmp_path / "log")[0] == 0) == _cases.device_id.is_tici(str(model))


def test_gate_reads_only_the_devicetree_model():
  env_src = (ROOT / "launch_env.sh").read_text()
  assert env_src.count(MODEL_PATH) == 1
  gate = env_src[env_src.index("c3_require_tici()"):]
  assert "/AGNOS" not in gate and "/TICI" not in gate


def test_launcher_calls_the_gate_first():
  lines = [l for l in (ROOT / "launch_chffrplus.sh").read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
  i = lines.index('source "$DIR/launch_env.sh"')
  assert lines[i + 1] == "c3_require_device || exit 1"
  # nothing that touches the device runs before the gate
  assert not any(w in l for l in lines[:i + 2] for w in ("sudo", "abctl", "agnos", "reboot"))


# --- whole launcher, with every device-touching command replaced by a recorder ---

STUBS = ("sudo", "abctl", "tmux", "ln", "reboot", "python3")


def _launcher_sandbox(tmp_path, model_bytes, mkprebuilt=True):
  box = tmp_path / "box"
  (box / "openpilot/system/manager").mkdir(parents=True)
  (box / "bin").mkdir()
  calls = tmp_path / "calls.txt"
  for name in STUBS:
    stub = box / "bin" / name
    stub.write_text(f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n')
    stub.chmod(0o755)
  mgr = box / "openpilot/system/manager/manager.py"
  mgr.write_text(f'#!/bin/sh\necho manager_started >> "{calls}"\n')
  mgr.chmod(0o755)
  if mkprebuilt:
    (box / "prebuilt").write_text("")
  model = tmp_path / "model"
  if model_bytes is not None:
    model.write_bytes(model_bytes)
  log_dir = tmp_path / "log"
  env_src = (ROOT / "launch_env.sh").read_text()
  # point the gate at the fake model and log dir; the real paths are checked by test_gate_reads_only_the_devicetree_model
  env_src = env_src.replace(MODEL_PATH, str(model)).replace("${2:-/data/log}", f"${{2:-{log_dir}}}")
  (box / "launch_env.sh").write_text(env_src)
  shutil.copy(ROOT / "launch_chffrplus.sh", box / "launch_chffrplus.sh")
  (box / "launch_chffrplus.sh").chmod(0o755)
  return box, calls, log_dir


def _run_launcher(box, timeout, extra_env=None):
  env = {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box), **(extra_env or {})}
  p = subprocess.Popen([str(box / "launch_chffrplus.sh")], cwd=box, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, start_new_session=True)
  try:
    out, err = p.communicate(timeout=timeout)
  except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL)  # the exact process group started here
    out, err = p.communicate()
    return None, out, err
  return p.returncode, out, err


def test_launcher_control_tici_reaches_the_manager(tmp_path):
  box, calls, _ = _launcher_sandbox(tmp_path, b"comma tici\x00")
  rc, _, _ = _run_launcher(box, timeout=3)
  # the launcher ends in its keep-alive loop, so it has to be killed: rc None. It got as far as the manager.
  assert rc is None
  assert "manager_started" in calls.read_text()


@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma mici\x00", b"Dell Inc.\x00", b"", None], ids=["tizi", "mici", "pc", "empty", "missing"])
def test_launcher_refuses_before_any_device_step(tmp_path, model):
  box, calls, log_dir = _launcher_sandbox(tmp_path, model)
  # the comma 3 branch behaviour: with the test-branch flag off a comma 3X is refused like every other device
  rc, _, err = _run_launcher(box, timeout=10, extra_env={"C3_TIZI_TEST_BRANCH": "0"})
  assert rc == 1
  assert "unsupported hardware" in err
  assert not calls.exists(), calls.read_text()  # no sudo, abctl, tmux, ln, reboot, python3 or manager
  assert len(list(log_dir.glob("bogpilot_c3_refused_*.log"))) == 1


def test_launcher_refuses_when_gate_function_is_missing(tmp_path):
  box, calls, _ = _launcher_sandbox(tmp_path, b"comma tici\x00")
  (box / "launch_env.sh").write_text("#!/usr/bin/env bash\nexport AGNOS_VERSION=x\n")
  rc, _, _ = _run_launcher(box, timeout=10)
  assert rc == 1
  assert not calls.exists()
