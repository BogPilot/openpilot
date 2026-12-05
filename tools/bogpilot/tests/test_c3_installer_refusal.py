"""comma 3 branch: the installer refuses every device but the comma 3 before downloading anything.

Host-only: installer.cc is compiled with INSTALLER_TEST (no raylib, paths under a temp root) and run with a fake
git, so nothing is cloned and no real /data path is touched."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INSTALLER = REPO / "openpilot/selfdrive/ui/installer"
CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")

pytestmark = pytest.mark.skipif(CXX is None, reason="no C++ compiler")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
  out = tmp_path_factory.mktemp("installer_build")
  exe = out / "installer_test"
  subprocess.run([CXX, "-std=c++17", "-DINSTALLER_TEST", "-DC3_TIZI_TEST_BRANCH=0", "-DBRANCH=\"bogpilot-tesla-c3\"", str(INSTALLER / "installer.cc"),
                  "-o", str(exe)], check=True, capture_output=True, text=True, timeout=600)
  logic = out / "test_installer_logic"
  subprocess.run([CXX, "-std=c++17", f"-I{INSTALLER}", str(INSTALLER / "tests/test_installer_logic.cc"), "-o", str(logic)],
                 check=True, capture_output=True, text=True, timeout=600)
  return exe, logic


def _run(built, tmp_path, model):
  exe, _ = built
  root = tmp_path / "root"
  (root / "data").mkdir(parents=True, exist_ok=True)
  if model is not None:
    dt = root / "sys/firmware/devicetree/base"
    dt.mkdir(parents=True)
    (dt / "model").write_bytes(model)
  fakebin = tmp_path / "bin"
  fakebin.mkdir()
  git = fakebin / "git"
  git.write_text(f'#!/bin/sh\necho "$*" >> "{tmp_path}/git_calls"\necho "fatal: offline test" >&2\nexit 128\n')
  git.chmod(0o755)
  env = {"PATH": f"{fakebin}:/usr/bin:/bin", "INSTALLER_TEST_ROOT": str(root), "INSTALLER_TEST_NO_SLEEP": "1",
         "HOME": str(tmp_path)}
  r = subprocess.run([str(exe)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
  git_calls = (tmp_path / "git_calls").read_text() if (tmp_path / "git_calls").exists() else ""
  log = (root / "data/bogpilot_installer.log").read_text() if (root / "data/bogpilot_installer.log").exists() else ""
  return r, git_calls, log, root


def test_logic_unit_tests_pass(built):
  _, logic = built
  r = subprocess.run([str(logic)], capture_output=True, text=True, timeout=60)
  assert r.returncode == 0, r.stdout
  assert "OK: installer logic tests passed" in r.stdout


@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma mici\x00", b"comma tici-x\x00", b"\x00", None])
def test_non_tici_is_refused_before_any_download(built, tmp_path, model):
  r, git_calls, log, root = _run(built, tmp_path, model)
  assert r.returncode == 1
  assert git_calls == ""
  assert "refused: device=" in log and "is for the comma 3 only" in log
  assert "Wrong device" in r.stdout and "Nothing was downloaded or installed" in r.stdout
  assert not (root / "data/continue.sh").exists() and not (root / "data/openpilot").exists()
  assert not (root / "data/tmppilot").exists()


def test_refused_even_when_an_install_already_exists(built, tmp_path):
  root = tmp_path / "root"
  (root / "data").mkdir(parents=True, exist_ok=True)
  (root / "data/continue.sh").write_text("#!/bin/sh\n")
  r, git_calls, log, _ = _run(built, tmp_path, b"comma tizi\x00")
  assert r.returncode == 1 and "finishing setup" not in r.stdout and "refused" in log


def test_tici_goes_on_to_download(built, tmp_path):
  r, git_calls, log, root = _run(built, tmp_path, b"comma tici\x00")
  assert "refused" not in log
  assert "clone" in git_calls and "bogpilot-tesla-c3" in git_calls
  assert "https://github.com/BogPilot/openpilot.git" in git_calls
  # the fake git fails, so the installer reports a download failure and nothing is installed
  assert r.returncode == 1 and "Download failed" in r.stdout
  assert not (root / "data/continue.sh").exists()
