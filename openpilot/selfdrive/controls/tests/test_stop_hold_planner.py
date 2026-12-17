"""Stop hold through the real LongitudinalPlanner (synthetic messages; needs the native msgq/MPC, so it runs on AGNOS)."""
import os
import tempfile
import pytest
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.lib.stop_hold import STOP_HOLD_S, StopHold
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
  with tempfile.TemporaryDirectory() as d:
    monkeypatch.setenv("BOGPILOT_PARAMS_DIR", os.path.join(d, "bp"))
    yield d
  from openpilot.common.params import Params
  for k in ("StopHold", "LongitudinalTune"):   # leave the shared params as found for later tests
    Params().remove(k)


def launch(hold_s, lead_go=(8.0, 6.0), v_cruise=20.0):
  p = LongitudinalPlanner(ap1_cp(), init_v=0.0)
  s = p.long_accel.store      # the hold only runs with the Stop Hold toggle (StopHold, default off) and Longitudinal Tuning on
  s.put_bool("LongitudinalTune", True, block=True)
  s.put_bool("StopHold", True, block=True)
  s.invalidate()
  p.stop_hold = StopHold(p.dt, hold_s)
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)
  stops, acc = [], []
  for k in range(140):
    lead = (5.5, 0.0) if k < 50 else lead_go             # stopped behind a stopped car, then it moves off
    p.update(SM(msgs(0.0, v_cruise, lead=lead, a_ego=0.0)))
    stops.append(bool(p.output_should_stop)); acc.append(float(p.output_a_target))
  return stops, acc


def test_launch_waits_the_hold_time_after_the_stock_release_and_changes_nothing_else():
  s0, a0 = launch(0.0)
  s1, a1 = launch(STOP_HOLD_S)
  assert all(s0[:50]) and all(s1[:50])                    # stopped behind the stopped car either way
  r0, r1 = s0.index(False, 50), s1.index(False, 50)
  assert r0 < 140 and r1 - r0 >= round(STOP_HOLD_S / 0.05)                      # the release is later by the hold, never earlier
  assert a0 == a1                                         # the planned acceleration itself is untouched
