"""The AGNOS updater wrapper picks the weston updater while weston runs, the magic updater when pyray imports, else
agnos.py --swap directly (with agnos_progress.py when PyQt5 imports), as bogpilot-tesla-alpha does (test branch).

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
  calls = tmp_path / "calls"
  for name in ("updater_weston", "updater_magic"):
    _exe(d / name, f'#!/bin/sh\necho "{name} $*" >> "{calls}"\nexit 7\n')
  (d / "agnos_progress.py").write_text("# stand-in, run through the fake python3\n")
  _exe(d / "agnos.py", f'#!/bin/sh\necho "agnos.py $* PYTHONUNBUFFERED=$PYTHONUNBUFFERED" >> "{calls}"\n'
                       f'exit $(cat "{tmp_path}/agnos.rc" 2>/dev/null || echo 0)\n')
  fakebin = tmp_path / "bin"
  fakebin.mkdir()
  for tool in ("dirname", "basename", "cat"):
    os.symlink(shutil.which(tool), fakebin / tool)
  # python3: "-c import pyray" / "-c import PyQt5.QtWidgets" exit with <module>.rc (default 1, not importable)
  _exe(fakebin / "python3", f'#!/bin/sh\necho "python3 $*" >> "{calls}"\n'
                            f'if [ "$1" = "-c" ]; then\n'
                            f'  case "$2" in\n'
                            f'    "import pyray") exit $(cat "{tmp_path}/pyray.rc" 2>/dev/null || echo 1) ;;\n'
                            f'    "import PyQt5.QtWidgets") exit $(cat "{tmp_path}/pyqt5.rc" 2>/dev/null || echo 1) ;;\n'
                            f'  esac\n  exit 1\nfi\nexit 0\n')
  for tool in ("sudo", "sleep"):
    _exe(fakebin / tool, f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 0\n')
  return tmp_path, d, fakebin


def _run(sandbox, args=None, systemctl_rc=None, pyray=False, pyqt5=False, agnos_rc=0, try_number=None):
  tmp, d, fakebin = sandbox
  if args is None:
    args = [str(d / "agnos.py"), "/x/agnos.json"]
  sc = fakebin / "systemctl"
  if sc.exists():
    sc.unlink()
  if systemctl_rc is not None:
    _exe(sc, f'#!/bin/sh\necho "$*" >> "{tmp}/systemctl"\nexit {systemctl_rc}\n')
  (tmp / "pyray.rc").write_text("0" if pyray else "1")
  (tmp / "pyqt5.rc").write_text("0" if pyqt5 else "1")
  (tmp / "agnos.rc").write_text(str(agnos_rc))
  for f in ("calls", "systemctl"):
    if (tmp / f).exists():
      (tmp / f).unlink()
  env = {"PATH": str(fakebin), "HOME": str(tmp), "C3_AGNOS_DIRECT_LOG": str(tmp / "agnos_update.log")}
  if try_number is not None:
    env["C3_AGNOS_TRY"] = str(try_number)
  r = subprocess.run([BASH, str(d / "updater"), *args], env=env, capture_output=True, text=True, timeout=20)
  calls = (tmp / "calls").read_text().splitlines() if (tmp / "calls").exists() else []
  sc_calls = (tmp / "systemctl").read_text().splitlines() if (tmp / "systemctl").exists() else []
  return r, [c for c in calls if not c.startswith("python3 -c")], sc_calls


def _ran(calls, name):
  return [c for c in calls if c.split()[0] == name]


def test_weston_ready_runs_the_weston_updater_with_the_same_args(sandbox):
  _tmp, d, _ = sandbox
  r, calls, sc = _run(sandbox, systemctl_rc=0, pyray=True)
  assert calls == [f"updater_weston {d / 'agnos.py'} /x/agnos.json"]
  assert sc == ["is-active --quiet weston-ready"]
  assert r.returncode == 7  # the updater's own exit code is passed back (exec)


def test_no_weston_and_pyray_runs_the_magic_updater(sandbox):
  _tmp, d, _ = sandbox
  for rc in (3, None):  # weston not active, or no systemctl at all
    r, calls, _ = _run(sandbox, systemctl_rc=rc, pyray=True)
    assert calls == [f"updater_magic {d / 'agnos.py'} /x/agnos.json"], rc
    assert r.returncode == 7


def test_old_agnos_without_pyray_or_weston_swaps_directly_and_reboots(sandbox):
  tmp, d, _ = sandbox
  r, calls, _ = _run(sandbox, systemctl_rc=3, pyray=False, pyqt5=False, agnos_rc=0)
  assert _ran(calls, "agnos.py") == ["agnos.py --swap /x/agnos.json PYTHONUNBUFFERED=1"]
  assert _ran(calls, "sudo") == ["sudo reboot"]
  assert not _ran(calls, "updater_weston") and not _ran(calls, "updater_magic")
  assert not [c for c in calls if "agnos_progress.py" in c]
  assert r.returncode == 0 and "no progress screen" in r.stderr


def test_direct_path_shows_the_progress_screen_when_pyqt5_imports(sandbox):
  tmp, d, _ = sandbox
  r, calls, _ = _run(sandbox, systemctl_rc=None, pyray=False, pyqt5=True, agnos_rc=0)
  assert f"python3 {d / 'agnos_progress.py'} /x/agnos.json {tmp / 'agnos_update.log'}" in calls
  assert _ran(calls, "agnos.py") and _ran(calls, "sudo") == ["sudo reboot"]
  assert "with the progress screen" in r.stderr


@pytest.mark.parametrize("agnos_rc", [1, 2])
def test_direct_path_never_reboots_unless_the_swap_was_confirmed(sandbox, agnos_rc):
  r, calls, _ = _run(sandbox, systemctl_rc=3, agnos_rc=agnos_rc)
  assert _ran(calls, "agnos.py") and not _ran(calls, "sudo")
  assert r.returncode == agnos_rc


def test_even_try_uses_the_direct_path_even_with_a_screen_updater(sandbox):
  for t in (2, 4):
    r, calls, _ = _run(sandbox, systemctl_rc=0, pyray=True, try_number=t)
    assert not _ran(calls, "updater_weston") and not _ran(calls, "updater_magic"), t
    assert _ran(calls, "agnos.py") == ["agnos.py --swap /x/agnos.json PYTHONUNBUFFERED=1"]
  for t in (1, 3, 5, "x", ""):
    r, calls, _ = _run(sandbox, systemctl_rc=0, pyray=True, try_number=t)
    assert _ran(calls, "updater_weston"), t


@pytest.mark.parametrize("args", [[], ["/x/agnos.py"], ["/x/agnos.py", "/x/agnos.json", "extra"]])
def test_bad_args_exit_1_and_run_nothing(sandbox, args):
  r, calls, sc = _run(sandbox, args, systemctl_rc=0, pyray=True)
  assert r.returncode == 1 and calls == [] and sc == []


def test_missing_or_non_executable_screen_updater_falls_through(sandbox):
  _tmp, d, _ = sandbox
  (d / "updater_weston").chmod(0o644)
  r, calls, _ = _run(sandbox, systemctl_rc=0, pyray=True)
  assert calls == [f"updater_magic {d / 'agnos.py'} /x/agnos.json"]
  (d / "updater_magic").unlink()
  r, calls, _ = _run(sandbox, systemctl_rc=0, pyray=True)
  assert _ran(calls, "agnos.py") and not _ran(calls, "updater_weston")


def test_wrapper_matches_the_alpha_screen_choice():
  src = WRAPPER.read_text()
  assert 'python3 -c "import pyray"' in src and 'python3 -c "import PyQt5.QtWidgets"' in src
  assert '"$AGNOS_PY" --swap "$MANIFEST"' in src and "weston-ready" in src


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not installed")
def test_shellcheck_clean():
  subprocess.run(["shellcheck", str(WRAPPER)], check=True)
