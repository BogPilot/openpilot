"""comma 3 branch: the build defines only this branch's installers, a DRM one and an optional Wayland (weston) one.

The SConscript is read as Python source (no scons run, no ARM build). The variant name is checked with a host
INSTALLER_TEST build."""
import ast
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCONSCRIPT = REPO / "openpilot/selfdrive/ui/SConscript"
INSTALLER = REPO / "openpilot/selfdrive/ui/installer"
CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")


def _assign(name):
  for node in ast.walk(ast.parse(SCONSCRIPT.read_text())):
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
      return node.value
  raise AssertionError(f"{name} not assigned in SConscript")


def _list_tail(node):
  # "common + [...]": the literal part
  assert isinstance(node, ast.BinOp) and isinstance(node.right, ast.List)
  return [ast.literal_eval(e) for e in node.right.elts]


def test_only_this_branch_installer_is_built():
  assert ast.literal_eval(_assign("installers")) == [("bogpilot_c3", "bogpilot-tesla-c3")]


def test_drm_variant_libraries_unchanged():
  assert _list_tail(_assign("raylib_libs")) == ["raylib_comma", "GLESv2", "EGL", "gbm", "drm"]


def test_weston_variant_links_wayland_not_drm():
  libs = _list_tail(_assign("weston_libs"))
  assert libs == ["raylib", "GLESv2", "wayland-client", "wayland-egl", "EGL"]
  assert not {"drm", "gbm", "raylib_comma"} & set(libs)
  defines = ast.literal_eval(_assign("weston_defines"))
  assert defines == {"BRANCH": "'\"bogpilot-tesla-c3\"'"}  # its source is installer_c3_weston.cc


def test_weston_variant_is_opt_in():
  src = SCONSCRIPT.read_text()
  assert 'weston_raylib = os.environ.get("C3_WESTON_RAYLIB_DIR")' in src
  assert "  if weston_raylib:\n" in src


@pytest.mark.skipif(CXX is None, reason="no C++ compiler")
@pytest.mark.parametrize("define,variant", [(None, "drm"), ("-DINSTALLER_WESTON=1", "weston")])
def test_variant_is_logged(tmp_path, define, variant):
  exe = tmp_path / "inst"
  cmd = [CXX, "-std=c++17", "-DINSTALLER_TEST", "-DBRANCH=\"bogpilot-tesla-c3\"", str(INSTALLER / "installer.cc"), "-o", str(exe)]
  if define:
    cmd.insert(1, define)
  subprocess.run(cmd, check=True, capture_output=True, timeout=600)
  root = tmp_path / "root"
  (root / "data").mkdir(parents=True)
  dt = root / "sys/firmware/devicetree/base"
  dt.mkdir(parents=True)
  (dt / "model").write_bytes(b"comma tici\x00")
  fakebin = tmp_path / "bin"
  fakebin.mkdir()
  (fakebin / "git").write_text("#!/bin/sh\nexit 128\n")
  (fakebin / "git").chmod(0o755)
  env = {"PATH": f"{fakebin}:/usr/bin:/bin", "INSTALLER_TEST_ROOT": str(root), "INSTALLER_TEST_NO_SLEEP": "1", "HOME": str(tmp_path)}
  subprocess.run([str(exe)], env=env, cwd=tmp_path, capture_output=True, timeout=120)
  log = (root / "data/bogpilot_installer.log").read_text()
  assert f"device=tici variant={variant}" in log
