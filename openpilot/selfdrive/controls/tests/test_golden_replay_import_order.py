"""Import order guard for the golden replay harness (control-layering spec, step 0, revised).

long_smooth (and other consumers) read their TeslaTuning rows once, when they are imported, so a row saved on the machine that runs
the tests would silently change every golden. The harness imports the whole stack first and then asserts that nothing was read from
the user's tuning store; this test runs fresh interpreters to show the guard works in both directions:

  clean store, empty $BOGPILOT_PARAMS_DIR            -> the harness starts and the long_smooth constants are the shipped ones
  a saved row (TeslaTuningAP1RiseJerk) in that dir    -> hermetic() refuses to start ("TeslaTuning rows were read at import")
  a saved row but Tuning Level below Advanced         -> the row is ignored by the app, so the harness starts on shipped values

Subprocesses, because the module-level constants and the tuning cache are frozen per interpreter.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from openpilot.selfdrive.controls.tests import golden_replay_harness as H

CODE = """
import sys
from openpilot.selfdrive.controls.tests import golden_replay_harness as H
from opendbc.car.tesla_ap1 import tesla_tuning
from opendbc.car.tesla_ap1 import long_smooth
with H.hermetic():
  pass
shipped = tesla_tuning.BY_KEY["AP1RiseJerk"].shipped
print("OK", dict(tesla_tuning._cache or {}), "shipped" if long_smooth.AP1_RISE_JERK == shipped else "NOT_SHIPPED")
"""


def run(params_dir, params_root):
  env = dict(os.environ, BOGPILOT_PARAMS_DIR=str(params_dir), PARAMS_ROOT=str(params_root))
  return subprocess.run([sys.executable, "-c", CODE], cwd=H.REPO_ROOT, env=env, capture_output=True, text=True, timeout=300)


def test_harness_starts_on_a_clean_tuning_store():
  with tempfile.TemporaryDirectory() as tmp:
    bp, root = Path(tmp, "bp"), Path(tmp, "params")
    bp.mkdir()
    r = run(bp, root)
  assert r.returncode == 0, r.stderr[-2000:]
  assert "OK {} shipped" in r.stdout, r.stdout


def test_harness_refuses_to_start_when_a_tuning_row_is_saved():
  with tempfile.TemporaryDirectory() as tmp:
    bp, root = Path(tmp, "bp"), Path(tmp, "params")
    bp.mkdir()
    (bp / "TeslaTuningAP1RiseJerk").write_text("3.0")
    r = run(bp, root)
  assert r.returncode != 0 and "TeslaTuning rows were read at import" in r.stderr, (r.returncode, r.stderr[-2000:])


def test_a_saved_row_below_advanced_tuning_level_is_ignored():
  with tempfile.TemporaryDirectory() as tmp:
    bp, root = Path(tmp, "bp"), Path(tmp, "params")
    (root / "d").mkdir(parents=True)
    bp.mkdir()
    (bp / "TeslaTuningAP1RiseJerk").write_text("3.0")
    (root / "d" / "TuningLevelConfirmed").write_text("1")
    (root / "d" / "TuningLevel").write_text("1")
    r = run(bp, root)
  assert r.returncode == 0, r.stderr[-2000:]
  assert "OK {} shipped" in r.stdout, r.stdout
