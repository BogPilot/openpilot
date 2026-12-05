"""comma 3 branch: the AGNOS updater wrapper picks the weston updater while weston runs, else the magic updater.

Host-only: a fake systemctl and fake updaters in a temp dir; the real binaries are only hashed, never run."""
import hashlib
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
COMMA = REPO / "openpilot/common/hardware/comma"
WRAPPER = COMMA / "updater"

# comma release-tici 0.10.0 system/hardware/tici/updater (git blob 5773489e), the stock comma 3 Wayland updater
WESTON_SHA256 = "eba5f44e6a763e1f74d1c718993218adcc72cba4caafe99b595fa701151a4c54"
WESTON_SIZE = 10448792
# the updater zipapp bogpilot-tesla-fix shipped as openpilot/common/hardware/comma/updater, unchanged
MAGIC_SHA256 = "f92c0a9b41613e063b6a1cd086729f5555d9df6482249e171ed1e276272cad7d"
BASH = shutil.which("bash")


def _sha(p: Path) -> str:
  h = hashlib.sha256()
  with open(p, "rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
      h.update(chunk)
  return h.hexdigest()


def _exe(p: Path, text: str) -> None:
  p.write_text(text)
  p.chmod(0o755)


def test_pinned_updater_binaries():
  weston = COMMA / "updater_weston"
  magic = COMMA / "updater_magic"
  assert weston.stat().st_size == WESTON_SIZE
  assert _sha(weston) == WESTON_SHA256
  assert _sha(magic) == MAGIC_SHA256
  head = weston.read_bytes()[:20]
  assert head[:4] == b"\x7fELF" and head[4] == 2 and int.from_bytes(head[18:20], "little") == 0xB7  # ELF64 aarch64
  assert magic.read_bytes()[:22] == b"#!/usr/bin/env python3"
  for p in (WRAPPER, weston, magic):
    assert p.stat().st_mode & stat.S_IXUSR, p


def test_launch_script_still_calls_the_same_path():
  launch = (REPO / "launch_chffrplus.sh").read_text()
  # the bounded loop lives in c3_agnos_update.sh and is handed the wrapper path, which it runs as "$UPDATER"
  assert '"$DIR/openpilot/common/hardware/comma/c3_agnos_update.sh" "$AGNOS_PY" "$MANIFEST"' in launch
  assert '"$DIR/openpilot/common/hardware/comma/updater"' in launch


@pytest.fixture
def sandbox(tmp_path):
  d = tmp_path / "comma"
  d.mkdir()
  shutil.copy2(WRAPPER, d / "updater")
  for name in ("updater_weston", "updater_magic"):
    _exe(d / name, f'#!/bin/sh\necho "{name} $*" >> "{tmp_path}/calls"\nexit 7\n')
  fakebin = tmp_path / "bin"
  fakebin.mkdir()
  for tool in ("dirname", "basename"):
    os.symlink(shutil.which(tool), fakebin / tool)
  return tmp_path, d, fakebin


def _run(sandbox, args, systemctl_rc=None):
  tmp, d, fakebin = sandbox
  sc = fakebin / "systemctl"
  if sc.exists():
    sc.unlink()
  if systemctl_rc is not None:
    _exe(sc, f'#!/bin/sh\necho "$*" >> "{tmp}/systemctl"\nexit {systemctl_rc}\n')
  env = {"PATH": str(fakebin), "HOME": str(tmp)}
  r = subprocess.run([BASH, str(d / "updater"), *args], env=env, capture_output=True, text=True, timeout=20)
  calls = (tmp / "calls").read_text().splitlines() if (tmp / "calls").exists() else []
  sc_calls = (tmp / "systemctl").read_text().splitlines() if (tmp / "systemctl").exists() else []
  return r, calls, sc_calls


def test_weston_ready_runs_the_weston_updater_with_the_same_args(sandbox):
  r, calls, sc = _run(sandbox, ["/x/agnos.py", "/x/agnos.json"], systemctl_rc=0)
  assert calls == ["updater_weston /x/agnos.py /x/agnos.json"]
  assert sc == ["is-active --quiet weston-ready"]
  assert r.returncode == 7  # the updater's own exit code is passed back (exec)


def test_weston_not_active_runs_the_magic_updater(sandbox):
  r, calls, _ = _run(sandbox, ["/x/agnos.py", "/x/agnos.json"], systemctl_rc=3)
  assert calls == ["updater_magic /x/agnos.py /x/agnos.json"]
  assert r.returncode == 7


def test_no_systemctl_runs_the_magic_updater(sandbox):
  r, calls, _ = _run(sandbox, ["/x/agnos.py", "/x/agnos.json"], systemctl_rc=None)
  assert calls == ["updater_magic /x/agnos.py /x/agnos.json"]


@pytest.mark.parametrize("args", [[], ["/x/agnos.py"], ["/x/agnos.py", "/x/agnos.json", "extra"]])
def test_bad_args_exit_1_and_run_nothing(sandbox, args):
  r, calls, sc = _run(sandbox, args, systemctl_rc=0)
  assert r.returncode == 1 and calls == [] and sc == []


@pytest.mark.parametrize("rc,name", [(0, "updater_weston"), (3, "updater_magic")])
def test_missing_or_non_executable_updater_exits_1(sandbox, rc, name):
  _tmp, d, _ = sandbox
  (d / name).chmod(0o644)
  r, calls, _ = _run(sandbox, ["/x/agnos.py", "/x/agnos.json"], systemctl_rc=rc)
  assert r.returncode == 1 and calls == []
  (d / name).unlink()
  r, calls, _ = _run(sandbox, ["/x/agnos.py", "/x/agnos.json"], systemctl_rc=rc)
  assert r.returncode == 1 and calls == []


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_shellcheck_clean():
  subprocess.run(["shellcheck", str(WRAPPER)], check=True)
