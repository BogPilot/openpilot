"""comma 3 installer for stock AGNOS 12.8 (weston): installer_c3_weston.cc, the v0.10.0 installer screen with the
BogPilot download/install logic.

Host-only: compiled with INSTALLER_TEST (no raylib, paths under a temp root) and run with a fake git, so nothing is
cloned and no real /data path is touched. The ARM binary is not built here."""
import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INSTALLER = REPO / "openpilot/selfdrive/ui/installer"
SOURCE = INSTALLER / "installer_c3_weston.cc"
SCONSCRIPT = REPO / "openpilot/selfdrive/ui/SConscript"
CXX = shutil.which("clang++") or shutil.which("c++") or shutil.which("g++")
# Every raylib call the v0.10.0 comma 3 installer made; the Wayland raylib it linked has at least these.
V0_10_RAYLIB_CALLS = {"InitWindow", "LoadFontFromMemory", "SetTextureFilter", "BeginDrawing", "ClearBackground",
                      "DrawTextEx", "MeasureText", "DrawRectangleRec", "EndDrawing", "CloseWindow", "UnloadFont",
                      "GetScreenWidth", "GetScreenHeight"}

needs_cxx = pytest.mark.skipif(CXX is None, reason="no C++ compiler")

FAIL_GIT = '#!/bin/sh\necho "$*" >> "{log}"\necho "fatal: offline test" >&2\nexit 128\n'
# clone: create the destination (last argument); every other git call succeeds.
OK_GIT = ('#!/bin/sh\necho "$*" >> "{log}"\nfor a; do last="$a"; done\n'
          'case " $* " in *" clone "*) mkdir -p "$last/.git"; echo "Receiving objects: 100% (1/1), 1 KiB | done.";; esac\nexit 0\n')
# remote setup succeeds, every download (clone or fetch) fails
NET_DOWN_GIT = ('#!/bin/sh\necho "$*" >> "{log}"\ncase " $* " in *" clone "*|*" fetch "*) echo "fatal: offline" >&2; exit 128;; esac\n'
                'exit 0\n')


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
  out = tmp_path_factory.mktemp("weston_installer") / "installer_weston_test"
  subprocess.run([CXX, "-std=c++17", "-Wall", "-Werror", "-DINSTALLER_TEST", "-DC3_TIZI_TEST_BRANCH=0", "-DBRANCH=\"bogpilot-tesla-c3\"",
                  f"-I{INSTALLER}", str(SOURCE), "-o", str(out)], check=True, capture_output=True, text=True, timeout=600)
  return out


def run(exe, tmp_path, model=b"comma tici\x00", git=FAIL_GIT, setup=None):
  root = tmp_path / "root"
  (root / "data").mkdir(parents=True, exist_ok=True)
  if model is not None:
    dt = root / "sys/firmware/devicetree/base"
    dt.mkdir(parents=True)
    dt.joinpath("model").write_bytes(model)
  if setup:
    setup(root)
  fakebin = tmp_path / "bin"
  fakebin.mkdir()
  calls = tmp_path / "git_calls"
  (fakebin / "git").write_text(git.format(log=calls))
  (fakebin / "git").chmod(0o755)
  env = {"PATH": f"{fakebin}:/usr/bin:/bin", "INSTALLER_TEST_ROOT": str(root), "INSTALLER_TEST_NO_SLEEP": "1",
         "HOME": str(tmp_path)}
  r = subprocess.run([str(exe)], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
  log_file = root / "data/bogpilot_installer.log"
  return (r, calls.read_text() if calls.exists() else "", log_file.read_text() if log_file.exists() else "", root)


@needs_cxx
@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma mici\x00", b"\x00", None])
def test_non_tici_refused_before_download(exe, tmp_path, model):
  r, calls, log, root = run(exe, tmp_path, model)
  assert r.returncode == 1 and calls == ""
  assert "is for the comma 3 only" in log and "Wrong device" in r.stdout
  assert not (root / "data/continue.sh").exists() and not (root / "data/tmppilot").exists()


@needs_cxx
def test_tici_waits_for_time_then_retries_the_clone_and_fails_cleanly(exe, tmp_path):
  r, calls, log, root = run(exe, tmp_path)
  assert "device=tici variant=weston-0.10" in log
  assert "https://github.com/BogPilot/openpilot.git bogpilot-tesla-c3" in log
  assert "waiting for network time" in r.stdout
  clones = [c for c in calls.splitlines() if " clone " in f" {c} "]
  assert len(clones) == 3 and all("--single-branch --depth=1" in c and "-b bogpilot-tesla-c3" in c for c in clones)
  assert all("http.lowSpeedLimit=1024" in c for c in clones)
  assert r.returncode == 1 and "Download failed" in r.stdout and "/data/bogpilot_installer.log" in r.stdout
  assert not (root / "data/continue.sh").exists() and not (root / "data/tmppilot").exists()


@needs_cxx
def test_successful_install_moves_into_place_and_writes_continue(exe, tmp_path):
  r, calls, log, root = run(exe, tmp_path, git=OK_GIT)
  assert r.returncode == 0, r.stdout
  assert "install done" in log and "[ui] 100%" in r.stdout and "finishing setup" in r.stdout
  assert (root / "data/openpilot/.git").is_dir() and not (root / "data/tmppilot").exists()
  cont = root / "data/continue.sh"
  assert cont.is_file() and cont.stat().st_mode & 0o111 and "launch_openpilot.sh" in cont.read_text()
  assert "checkout -B bogpilot-tesla-c3 origin/bogpilot-tesla-c3" in calls


@needs_cxx
def test_factory_cache_fetches_only_our_branch_then_falls_back_to_a_clone(exe, tmp_path):
  def cache(root):
    (root / "data/openpilot").mkdir(parents=True)
    (root / "data/.openpilot_cache").write_text("")
  r, calls, log, root = run(exe, tmp_path, git=NET_DOWN_GIT, setup=cache)
  assert "cached path: fetching only bogpilot-tesla-c3" in log
  fetches = [c for c in calls.splitlines() if " fetch " in f" {c} "]
  assert len(fetches) == 2 and all("+refs/heads/bogpilot-tesla-c3:refs/remotes/origin/bogpilot-tesla-c3" in c for c in fetches)
  assert "remote set-branches origin bogpilot-tesla-c3" in calls
  assert "cached path failed, falling back to a clean clone" in log
  assert (root / "data/openpilot").is_dir()  # the old install stays until a download succeeds


@needs_cxx
def test_existing_install_only_shows_finishing(exe, tmp_path):
  r, calls, log, _ = run(exe, tmp_path, setup=lambda root: (root / "data/continue.sh").write_text("#!/bin/sh\n"))
  assert r.returncode == 0 and calls == "" and "finishing setup" in r.stdout


def _raylib_part(src):
  # the code built without INSTALLER_TEST: drop the INSTALLER_TEST branches of each #ifdef/#ifndef block
  out, stack = [], []
  for line in src.splitlines():
    s = line.strip()
    if s.startswith("#ifdef INSTALLER_TEST"):
      stack.append("test")
    elif s.startswith("#ifndef INSTALLER_TEST"):
      stack.append("ui")
    elif s.startswith("#if"):
      stack.append("other")
    elif s.startswith("#else") and stack and stack[-1] in ("test", "ui"):
      stack[-1] = "ui" if stack[-1] == "test" else "test"
    elif s.startswith("#endif"):
      stack.pop()
    elif "test" not in stack:
      out.append(line)
  return "\n".join(out)


def test_uses_only_the_v0_10_raylib_calls():
  code = re.sub(r"//.*", "", _raylib_part(SOURCE.read_text()))
  calls = set(re.findall(r"\b([A-Z][a-z][A-Za-z0-9]*)\s*\(", code))
  assert calls and calls <= V0_10_RAYLIB_CALLS, calls - V0_10_RAYLIB_CALLS
  assert {"InitWindow", "DrawTextEx", "LoadFontFromMemory"} <= calls


def test_one_embedded_font_and_comma_credit():
  src = SOURCE.read_text()
  assert "inter_ttf" in src and "Inter_Bold" not in src and "Inter_Light" not in src
  assert "v0.10.0" in src and "MIT License" in src and "Comma.ai" in src
  assert "InitWindow(2160, 1080" in src
  assert "commaci2" not in src and "GithubSshKeys" not in src  # comma-internal block not carried over


def test_sconscript_weston_target_builds_this_source():
  src = SCONSCRIPT.read_text()
  assert '["installer/installer_c3_weston.cc"]' in src
  assert '"installer/installers/installer_bogpilot_c3_weston", [obj, cont, inter], LIBS=weston_libs' in src
  tree = ast.parse(src)
  assert any(isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "weston_defines" for n in ast.walk(tree))
