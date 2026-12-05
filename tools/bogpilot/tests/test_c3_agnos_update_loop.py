"""comma 3 branch: launch_chffrplus.sh runs the AGNOS updater a bounded number of times, logs each exit, and never
goes on to start openpilot after the last failure.

Host-only: the function is cut out of the script and run with a fake updater; /VERSION, sudo and abctl are not used."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LAUNCH = REPO / "launch_chffrplus.sh"
BASH = shutil.which("bash")


def _function(name: str) -> str:
  m = re.search(rf"^function {name} {{\n.*?^}}\n", LAUNCH.read_text(), re.MULTILINE | re.DOTALL)
  assert m, name
  return m.group(0)


def _run(tmp_path: Path, updater_rc: int, max_tries=None):
  upd = tmp_path / "updater"
  upd.write_text(f'#!/bin/sh\necho "$*" >> "{tmp_path}/calls"\nexit {updater_rc}\n')
  upd.chmod(0o755)
  env_set = f'AGNOS_UPDATE_RETRY_DELAY=0 AGNOS_UPDATE_LOG_DIR="{tmp_path}/log" '
  if max_tries is not None:
    env_set += f"AGNOS_UPDATE_MAX_TRIES={max_tries} "
  script = _function("agnos_update_bounded") + f'{env_set} agnos_update_bounded "{upd}" /x/agnos.py /x/agnos.json\n'
  r = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
  calls = (tmp_path / "calls").read_text().splitlines()
  logs = list((tmp_path / "log").glob("agnos_c3_updater_*.log"))
  return r, calls, logs


@pytest.mark.parametrize("rc", [1, 0, 137])
def test_bounded_tries_each_logged_then_failure(tmp_path, rc):
  r, calls, logs = _run(tmp_path, rc, max_tries=3)
  assert r.returncode == 1
  assert calls == ["/x/agnos.py /x/agnos.json"] * 3
  assert len(logs) == 1
  lines = logs[0].read_text().splitlines()
  assert len(lines) == 4
  for i, line in enumerate(lines[:3], start=1):
    assert line.endswith(f"AGNOS updater exited with {rc} (try {i} of 3)")
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ ", line)
  assert "AGNOS update failed 3 times, openpilot not started" in lines[3]


def test_default_is_ten_tries(tmp_path):
  r, calls, _ = _run(tmp_path, 1)
  assert r.returncode == 1 and len(calls) == 10


def test_agnos_init_halts_after_the_last_failure_and_never_loops_forever_on_the_updater():
  init = _function("agnos_init")
  assert "while true; do\n" not in init.split("agnos_update_bounded")[0].split("--verify")[-1]
  call = 'if ! agnos_update_bounded "$DIR/openpilot/common/hardware/comma/updater" "$AGNOS_PY" "$MANIFEST"; then\n'
  assert call in init
  after = init.split(call, 1)[1]
  # the failure branch ends in a sleep loop: agnos_init never returns to launch() and the manager is never started
  assert after.lstrip().startswith("# never go on to start openpilot")
  assert "while true; do sleep 60; done" in after.split("fi", 1)[0]


def test_launch_script_syntax():
  subprocess.run([BASH, "-n", str(LAUNCH)], check=True)
