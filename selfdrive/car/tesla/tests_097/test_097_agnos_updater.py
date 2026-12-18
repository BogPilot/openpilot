"""0.9.7 clean AGNOS downgrade updater wiring: pure-pyray BogPilot screen, no raygui/Qt trap on AGNOS 20.x,
3-strikes fast-crash breaker, headless agnos.py --swap fallback, and the BogPilot boot image backup."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
LAUNCHER = ROOT / "launch_chffrplus.sh"
STATUS = ROOT / "system/ui/bogpilot_status.py"
PROGRESS = ROOT / "system/hardware/tici/bogpilot_agnos_progress.py"
BOOT_LOGO = ROOT / "system/bogpilot/boot_logo.py"
RAYGUI_NAMES = ("GuiTextAlignment", "gui_button", "gui_set_style", "gui_set_font", "raygui")


def _launcher() -> str:
  return LAUNCHER.read_text()


def test_bash_syntax_of_launcher():
  r = subprocess.run(["bash", "-n", str(LAUNCHER)], capture_output=True, text=True)
  assert r.returncode == 0, r.stderr


def test_status_screen_is_pure_pyray_without_raygui():
  src = STATUS.read_text()
  tree = ast.parse(src)
  attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
  for name in RAYGUI_NAMES:
    assert name not in attrs, name
    assert name not in src.replace("raygui,", "").replace("never raygui", "") or name == "raygui"
  assert "import pyray" in src
  # the AGNOS 19.x updater subclass (which draws with AGNOS raygui widgets) is not used on this branch
  assert not (ROOT / "system/ui/bogpilot_agnos_updater.py").exists()
  assert "bogpilot_agnos_updater" not in _launcher()


def test_progress_helper_and_status_compile():
  for p in (STATUS, PROGRESS, BOOT_LOGO, ROOT / "system/hardware/tici/agnos.py"):
    compile(p.read_text(), str(p), "exec")


def test_launcher_wiring_screen_then_swap_then_fallbacks():
  s = _launcher()
  assert 'python3 -c "import pyray"' in s  # screen only where pyray exists (not AGNOS 10.x)
  assert "bogpilot_agnos_progress.py\" --swap" in s
  assert "BP_MAX_STRIKES=3" in s
  assert "BP_FAST_CRASH_S=10" in s
  assert 'strike $strikes/$BP_MAX_STRIKES' in s
  # headless fallback is the stock agnos.py --swap followed by a reboot that never falls through
  headless = s[s.index("function bp_headless_agnos"):s.index("function bp_agnos_change")]
  assert '"$AGNOS_PY" --swap "$MANIFEST"' in headless
  assert "bp_reboot" in headless
  # AGNOS 20.x never reaches the stock 0.9.7 Qt updater
  change = s[s.index("function bp_agnos_change"):s.index("function agnos_init")]
  assert change.count('"$major" -ge 20') >= 2
  assert "bp_headless_agnos" in change
  init = s[s.index("function agnos_init"):s.index("function launch")]
  assert init.index("bp_agnos_change") < init.index('$DIR/system/hardware/tici/updater $AGNOS_PY $MANIFEST')
  assert "/data/params_bogpilot/DisableStatusScreen" in s


def test_boot_image_backup_on_startup_and_no_splash_flash():
  m = (ROOT / "system/manager/manager.py").read_text()
  assert "install_boot_bg_png" in m and "install_boot_logo" in m
  b = BOOT_LOGO.read_text()
  assert 'BG_PNG_TARGET = Path("/usr/comma/bg.png")' in b
  for asset, sha in (("selfdrive/assets/images/bogpilot_bg.png", "BOOT_BG_PNG_SHA256"),
                     ("selfdrive/assets/images/bogpilot_boot_logo.png", "BOOT_LOGO_SHA256")):
    want = re.search(sha + r'\s*=\s*"([0-9a-f]{64})"', b).group(1)
    assert hashlib.sha256((ROOT / asset).read_bytes()).hexdigest() == want
  assert (ROOT / "selfdrive/assets/bogpilot/button_home.png").exists()


def test_manifest_is_agnos_10_1_layout():
  parts = json.loads((ROOT / "system/hardware/tici/agnos.json").read_text())
  assert [p["name"] for p in parts] == ["boot", "abl", "xbl", "xbl_config", "devcfg", "aop", "system"]
  assert 'AGNOS_VERSION="10.1"' in (ROOT / "launch_env.sh").read_text()


# ---- mock-mode launcher runs (Linux only; uses stubs for sudo/abctl/agnos.py/screen) ----

HARNESS = r"""
set -u
R="$1"; SC="$2"; M=$(mktemp -d)
mkdir -p "$M/bin"
LOG="$M/log"; : > "$LOG"
cat > "$M/bin/sudo" <<EOF
#!/bin/bash
echo "sudo \$*" >> "$LOG"
[ "\$1" = reboot ] && echo REBOOT >> "$LOG"
exit 0
EOF
printf '#!/bin/bash\necho "abctl \$*" >> "%s"\n' "$LOG" > "$M/bin/abctl"
cat > "$R/system/hardware/tici/agnos.py" <<EOF
#!/usr/bin/env python3
import os, sys, time
open("$LOG", "a").write("agnos.py " + " ".join(sys.argv[1:]) + "\n")
if sys.argv[1] == "--verify":
    sys.exit(1)
mode = "$SC"
if "fastfail" in mode: sys.exit(1)
if "slowfail" in mode: time.sleep(11); sys.exit(1)
print("Installing system: 100", flush=True); sys.exit(0)
EOF
printf '#!/bin/bash\necho "STOCK_QT_UPDATER" >> "%s"\n' "$LOG" > "$R/system/hardware/tici/updater"
chmod +x "$M/bin/sudo" "$M/bin/abctl" "$R/system/hardware/tici/agnos.py" "$R/system/hardware/tici/updater"
if [[ "$SC" == screen_* ]]; then
  cat > "$R/system/ui/bogpilot_status.py" <<'EOF'
#!/usr/bin/env python3
import json, os, time
f = os.environ.get("BOGPILOT_STATUS_FILE", "/tmp/bogpilot_status.json")
time.sleep(0.2)
open(f + ".ready", "w").write("1")
while True:
    time.sleep(0.2)
    try:
        if json.load(open(f)).get("stage") == "done":
            break
    except Exception:
        pass
EOF
fi
export PATH="$M/bin:$PATH" BASEDIR="$R"
cd "$R"
( timeout 90 bash ./launch_chffrplus.sh > "$M/out" 2>&1 ) &
LP=$!
for i in $(seq 1 80); do
  grep -q -e REBOOT -e STOCK_QT_UPDATER "$LOG" && { sleep 1; break; }
  kill -0 $LP 2>/dev/null || break
  sleep 1
done
kill $LP 2>/dev/null; pkill -P $LP 2>/dev/null
sleep 0.5
pkill -f "$R/system/ui/bogpilot_status.py" 2>/dev/null
echo "LOG:"; cat "$LOG"; echo "OUT:"; cat "$M/out"
rm -rf "$M"
"""


def _mock_run(tmp_path: Path, version: str, scenario: str, pyray: bool) -> str:
  repo = tmp_path / "repo"
  for rel in ("launch_chffrplus.sh", "launch_env.sh", "system/hardware/tici/bogpilot_agnos_progress.py"):
    dst = repo / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / rel, dst)
  (repo / "system/ui").mkdir(parents=True, exist_ok=True)
  if pyray:  # agnos:10.1 has no pyray; the screen guard only checks that it imports
    (repo / "pyray.py").write_text("# test stand-in for AGNOS pyray\n")
  if pyray:
    shutil.copy2(STATUS, repo / "system/ui/bogpilot_status.py")
  # fake /VERSION is not possible without root; point the launcher at a test copy instead
  launcher = (repo / "launch_chffrplus.sh").read_text()
  ver = tmp_path / "VERSION"
  ver.write_text(version + "\n")
  launcher = launcher.replace("/VERSION", str(ver)).replace("[ -f /AGNOS ]", "[ -f " + str(ver) + " ]")
  launcher = launcher.replace("if [ -f /AGNOS ]; then", "if true; then")
  launcher = launcher.replace("/data/params_bogpilot/DisableStatusScreen", str(tmp_path / "DisableStatusScreen"))
  launcher = launcher.replace('BP_STATUS_FILE="/tmp/bogpilot_status.json"', f'BP_STATUS_FILE="{tmp_path}/status.json"')
  launcher = launcher.replace("/tmp/launch_log", str(tmp_path / "launch_log"))
  launcher = launcher.replace("ln -sfn $(pwd) /data/pythonpath", "true")
  (repo / "launch_chffrplus.sh").write_text(launcher)
  env = dict(os.environ, BOGPILOT_STATUS_FILE=str(tmp_path / "status.json"))
  r = subprocess.run(["bash", "-c", HARNESS, "_", str(repo), scenario], capture_output=True, text=True, env=env, timeout=150)
  return r.stdout + r.stderr


linux_only = pytest.mark.skipif(os.uname().sysname != "Linux" or os.geteuid() == 0 and False, reason="Linux only")


@linux_only
@pytest.mark.parametrize("version", ["20.8", "19.9"])
def test_mock_screen_success_reboots_once(tmp_path, version):
  out = _mock_run(tmp_path, version, "screen_ok", pyray=True)
  assert out.count("agnos.py --swap") == 1, out
  assert out.count("REBOOT") == 1, out
  assert "STOCK_QT_UPDATER" not in out, out


@linux_only
def test_mock_20x_without_screen_goes_headless_never_qt(tmp_path):
  out = _mock_run(tmp_path, "20.8", "noscreen", pyray=False)
  assert "without a screen" in out, out
  assert "agnos.py --swap" in out, out
  assert "STOCK_QT_UPDATER" not in out, out


@linux_only
def test_mock_199_without_screen_keeps_stock_qt_updater(tmp_path):
  out = _mock_run(tmp_path, "19.9", "noscreen", pyray=False)
  assert "STOCK_QT_UPDATER" in out, out


@linux_only
def test_mock_fast_failures_trip_three_strikes_then_headless(tmp_path):
  out = _mock_run(tmp_path, "19.9", "screen_fastfail", pyray=True)
  assert "strike 3/3" in out, out
  assert "without a screen" in out, out
  assert "STOCK_QT_UPDATER" not in out, out


@linux_only
def test_mock_slow_failure_on_20x_goes_headless_not_qt(tmp_path):
  out = _mock_run(tmp_path, "20.8", "screen_slowfail", pyray=True)
  assert "without a screen" in out, out
  assert "STOCK_QT_UPDATER" not in out, out
