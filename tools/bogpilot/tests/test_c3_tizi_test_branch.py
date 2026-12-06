"""Test branch only (bogpilot-tesla-c3-tizi-test): the comma 3X is accepted by the launcher and installer gates, the comma 3
behaves as before, and nothing else is widened. Host only: fake model file, fake git, no device."""
import ast
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASHES = [b for b in ("/bin/bash", "/opt/homebrew/bin/bash", "/usr/bin/bash") if os.path.exists(b)]
INSTALLER = ROOT / "openpilot/selfdrive/ui/installer"
CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("c3_launch_guard_helpers", Path(__file__).with_name("test_c3_launch_guard.py"))
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def _device(bash, model_bytes, tmp_path, env=None):
  model = tmp_path / "model"
  model.write_bytes(model_bytes)
  e = {"PATH": "/usr/bin:/bin", **(env or {})}
  p = subprocess.run([bash, "-c", 'source "$1"; c3_require_device "$2"', "x", str(ROOT / "launch_env.sh"), str(model)],
                     capture_output=True, text=True, timeout=20, env=e)
  return p.returncode, p.stderr


# ---- shell gate ----

@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("data", [b"comma tici\x00", b"comma tici", b"comma tizi\x00", b"comma tizi", b"  comma tizi \x00", b"\x00comma tizi\n"])
def test_tici_and_tizi_pass_the_device_gate(tmp_path, bash, data):
  rc, err = _device(bash, data, tmp_path)
  assert rc == 0 and err == ""


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("data", [b"comma mici\x00", b"", b"\x00", b"comma\x00", b"comma tizi2\x00", b"comma tizi-x\x00", b"xcomma tizi\x00",
                                 b"comma  tizi\x00", b"Comma Tizi\x00", b"comma\x00tizi\x00", b"tizi\x00", b"Dell Inc.\x00",
                                 b"comma tizicomma tici\x00", b"comma tici\x00comma tizi\x00", b"comma tizi" + b"\x00" * 300])
def test_everything_else_is_still_refused_with_the_flag_on(tmp_path, bash, data):
  rc, err = _device(bash, data, tmp_path)
  assert rc == 1 and "unsupported hardware" in err


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("flag", ["0", "", "2", "true"])
def test_flag_not_one_is_exactly_the_comma_3_gate(tmp_path, bash, flag):
  rc, err = _device(bash, b"comma tizi\x00", tmp_path, env={"C3_TIZI_TEST_BRANCH": flag})
  assert rc == 1 and "unsupported hardware" in err
  rc, err = _device(bash, b"comma tici\x00", tmp_path, env={"C3_TIZI_TEST_BRANCH": flag})
  assert rc == 0


@pytest.mark.parametrize("bash", BASHES)
def test_missing_or_unreadable_model_is_refused(tmp_path, bash):
  p = subprocess.run([bash, "-c", 'source "$1"; c3_require_device "$2" "$3"', "x", str(ROOT / "launch_env.sh"), str(tmp_path / "nope"), str(tmp_path / "log")],
                     capture_output=True, text=True, timeout=20)
  assert p.returncode == 1 and "unreadable or missing" in p.stderr


def test_strict_gate_function_is_untouched():
  src = (ROOT / "launch_env.sh").read_text()
  body = src[src.index("c3_require_tici() {"):src.index("# Test branch only")]
  assert "tizi" not in body and "74697a69" not in body


# ---- whole launcher ----

def test_launcher_on_a_comma_3x_gets_past_the_gate_to_the_manager(tmp_path):
  box, calls, _ = guard._launcher_sandbox(tmp_path, b"comma tizi\x00")
  rc, _, _ = guard._run_launcher(box, timeout=3)
  assert rc is None
  assert "manager_started" in calls.read_text()


@pytest.mark.parametrize("model", [b"comma mici\x00", b"Dell Inc.\x00", b"", None], ids=["mici", "pc", "empty", "missing"])
def test_launcher_still_refuses_everything_else_with_the_flag_on(tmp_path, model):
  box, calls, log_dir = guard._launcher_sandbox(tmp_path, model)
  rc, _, err = guard._run_launcher(box, timeout=10)
  assert rc == 1 and "unsupported hardware" in err
  assert not calls.exists(), calls.read_text()


def test_launcher_on_a_comma_3x_with_the_flag_off_refuses_before_any_step(tmp_path):
  box, calls, _ = guard._launcher_sandbox(tmp_path, b"comma tizi\x00")
  rc, _, err = guard._run_launcher(box, timeout=10, extra_env={"C3_TIZI_TEST_BRANCH": "0"})
  assert rc == 1 and "unsupported hardware" in err
  assert not calls.exists()


# ---- installer gate (compiled with INSTALLER_TEST and a fake git) ----

@pytest.fixture(scope="module")
def installer_exe(tmp_path_factory):
  if CXX is None:
    pytest.skip("no C++ compiler")
  out = tmp_path_factory.mktemp("tizi_installer")
  exe = out / "installer_test"
  subprocess.run([CXX, "-std=c++17", "-DINSTALLER_TEST", '-DBRANCH="bogpilot-tesla-c3-tizi-test"', str(INSTALLER / "installer.cc"), "-o", str(exe)],
                 check=True, capture_output=True, text=True, timeout=600)
  return exe


def _load(name):
  spec = importlib.util.spec_from_file_location(f"tizi_{name}", Path(__file__).with_name(name + ".py"))
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


refusal = _load("test_c3_installer_refusal")
weston = _load("test_c3_installer_weston")


@pytest.fixture(scope="module")
def weston_exe(tmp_path_factory):
  if CXX is None:
    pytest.skip("no C++ compiler")
  exe = tmp_path_factory.mktemp("tizi_weston") / "installer_weston_test"
  subprocess.run([CXX, "-std=c++17", "-Wall", "-Werror", "-DINSTALLER_TEST", '-DBRANCH="bogpilot-tesla-c3-tizi-test"', f"-I{INSTALLER}",
                  str(INSTALLER / "installer_c3_weston.cc"), "-o", str(exe)], check=True, capture_output=True, text=True, timeout=600)
  return exe


@pytest.fixture(scope="module")
def weston_exe_flag_off(tmp_path_factory):
  if CXX is None:
    pytest.skip("no C++ compiler")
  exe = tmp_path_factory.mktemp("tizi_weston_off") / "installer_weston_test"
  subprocess.run([CXX, "-std=c++17", "-Wall", "-Werror", "-DINSTALLER_TEST", "-DC3_TIZI_TEST_BRANCH=0", '-DBRANCH="bogpilot-tesla-c3"', f"-I{INSTALLER}",
                  str(INSTALLER / "installer_c3_weston.cc"), "-o", str(exe)], check=True, capture_output=True, text=True, timeout=600)
  return exe


def test_drm_installer_goes_on_to_download_on_a_comma_3x(installer_exe, tmp_path):
  r, git_calls, log, root = refusal._run((installer_exe, None), tmp_path, b"comma tizi\x00")
  assert "refused" not in log and "device=tizi" in log
  assert "clone" in git_calls and "bogpilot-tesla-c3-tizi-test" in git_calls
  assert r.returncode == 1 and "Download failed" in r.stdout  # the fake git fails; nothing is installed
  assert not (root / "data/continue.sh").exists()


@pytest.mark.parametrize("model", [b"comma mici\x00", b"comma tizi2\x00", b"Comma Tizi\x00", b"comma  tizi\x00", b"\x00", None])
def test_drm_installer_still_refuses_everything_else(installer_exe, tmp_path, model):
  r, git_calls, log, root = refusal._run((installer_exe, None), tmp_path, model)
  assert r.returncode == 1 and git_calls == ""
  assert "refused: device=" in log and "Wrong device" in r.stdout
  assert not (root / "data/continue.sh").exists()


def test_weston_installer_goes_on_to_download_on_a_comma_3x(weston_exe, tmp_path):
  r, calls, log, root = weston.run(weston_exe, tmp_path, b"comma tizi\x00")
  assert "refused" not in log and "device=tizi" in log
  assert [c for c in calls.splitlines() if " clone " in f" {c} "], calls
  assert not (root / "data/continue.sh").exists()


@pytest.mark.parametrize("model", [b"comma mici\x00", b"comma tizi2\x00", b"\x00", None])
def test_weston_installer_still_refuses_everything_else(weston_exe, tmp_path, model):
  r, calls, log, root = weston.run(weston_exe, tmp_path, model)
  assert r.returncode == 1 and calls == ""
  assert "is for the comma 3 only" in log and "Wrong device" in r.stdout


def test_weston_installer_with_the_flag_off_refuses_a_comma_3x(weston_exe_flag_off, tmp_path):
  r, calls, log, root = weston.run(weston_exe_flag_off, tmp_path, b"comma tizi\x00")
  assert r.returncode == 1 and calls == "" and "Wrong device" in r.stdout


def test_weston_installer_comma_3_is_unchanged(weston_exe, tmp_path):
  r, calls, log, root = weston.run(weston_exe, tmp_path, b"comma tici\x00")
  assert "device=tici variant=weston-0.10" in log
  assert len([c for c in calls.splitlines() if " clone " in f" {c} "]) == 3


def test_installer_logic_unit_test_passes(tmp_path):
  if CXX is None:
    pytest.skip("no C++ compiler")
  exe = tmp_path / "logic"
  subprocess.run([CXX, "-std=c++17", f"-I{INSTALLER}", str(INSTALLER / "tests/test_installer_logic.cc"), "-o", str(exe)],
                 check=True, capture_output=True, text=True, timeout=600)
  assert subprocess.run([str(exe)], capture_output=True, text=True, timeout=60).returncode == 0


def test_installer_source_has_one_gate_and_it_is_the_flagged_one():
  logic = (INSTALLER / "installer_logic.h").read_text()
  assert "#define C3_TIZI_TEST_BRANCH 1" in logic
  assert "inline constexpr bool TIZI_TEST_BRANCH = C3_TIZI_TEST_BRANCH != 0;" in logic
  assert 'return type == "tici" || (tizi_test && type == "tizi");' in logic
  for name in ("installer.cc", "installer_c3_weston.cc"):
    src = (INSTALLER / name).read_text()
    assert "installer::device_supported(DEVICE_TYPE)" in src
    assert '"tizi"' not in src.replace('DEVICE_TYPE == "tici" || DEVICE_TYPE == "tizi"', "")


# ---- the test-branch flags agree, and only the intended code reads them ----

COMMA = ROOT / "openpilot/common/hardware/comma"


def test_every_flag_is_on_and_documented():
  assert re.search(r"^TIZI_TEST_BRANCH = True$", (COMMA / "device_id.py").read_text(), re.M)
  assert re.search(r"^TIZI_TEST_BRANCH = True$", (COMMA / "c3_preflight.py").read_text(), re.M)
  assert 'C3_TIZI_TEST_BRANCH="${C3_TIZI_TEST_BRANCH-1}"' in (ROOT / "launch_env.sh").read_text()
  note = (ROOT / "TEST_BRANCH.md").read_text()
  assert "never merged into `bogpilot-tesla-c3`" in note
  for name in ("device_id.py", "c3_preflight.py", "launch_env.sh", "installer_logic.h"):
    assert name in note


def test_panda_dfu_guard_still_uses_the_strict_check():
  src = (ROOT / "panda_tici/python/dfu.py").read_text()
  assert "import is_tici" in src and "tizi" not in src and "is_supported" not in src


def test_only_the_manager_gate_uses_the_wide_check():
  users = []
  for path in ROOT.glob("openpilot/**/*.py"):
    if "/tests/" in str(path) or "/test/" in str(path):
      continue
    try:
      text = path.read_text()
    except UnicodeDecodeError:
      continue
    if "require_supported" in text or "model_is_supported" in text:
      users.append(str(path.relative_to(ROOT)))
  assert sorted(users) == ["openpilot/common/hardware/comma/agnos.py", "openpilot/common/hardware/comma/c3_preflight.py",
                           "openpilot/common/hardware/comma/device_id.py", "openpilot/system/manager/manager.py"]


# ---- pandad leaves a comma 3X panda alone ----

PANDAD_PY = ROOT / "openpilot/selfdrive/pandad/pandad.py"


def _fn(tree, name):
  return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_pandad_main_returns_before_touching_the_panda_on_a_comma_3x():
  tree = ast.parse(PANDAD_PY.read_text())
  main = _fn(tree, "main")
  first = main.body[0]
  assert isinstance(first, ast.If) and ast.unparse(first.test) == "is_tizi_test()"
  assert [ast.unparse(s) for s in first.body] == ["idle_on_tizi_test()", "return"]
  # the idle function never names the panda, DFU, flash, reset or recover calls
  idle_code = ast.unparse(ast.Module(body=[s for s in _fn(tree, "idle_on_tizi_test").body[1:]], type_ignores=[]))
  for word in ("Panda", "DFU", "flash", "reset_internal_panda", "recover_internal_panda", "HARDWARE", "Popen"):
    assert word not in idle_code, word


def test_pandad_idle_exits_on_sigint():
  import signal
  import sys
  import textwrap
  code = textwrap.dedent(f"""
    import ast, signal, sys, time, os
    src = open({str(PANDAD_PY)!r}).read()
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "idle_on_tizi_test")
    class L:
      def warning(self, *a): pass
    ns = {{"signal": signal, "time": time, "cloudlog": L()}}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "pandad", "exec"), ns)
    signal.signal(signal.SIGALRM, lambda *a: os.kill(os.getpid(), signal.SIGINT))
    signal.alarm(1)
    ns["idle_on_tizi_test"]()
    print("returned")
  """)
  p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
  assert p.returncode == 0 and "returned" in p.stdout, p.stderr


def test_pandad_usb_access_probe_never_runs_on_a_comma_3x():
  """The comma 3 panda USB probe (and its one-node chmod fallback) comes after the comma 3X idle return in main()."""
  src = (ROOT / "openpilot/selfdrive/pandad/pandad.py").read_text()
  main = src[src.index("def main() -> None:"):]
  idle, probe = main.index("if is_tizi_test():"), main.index("usb_check()")
  assert idle < main.index("return", idle) < probe
  assert main.count("usb_check()") == 1
