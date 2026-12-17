"""Stop Hold toggle (StopHold, default off) through the real planner: off (the default) passes the stock should_stop straight
through with no hold, on runs the 0.35 s (7 cycle) hold, and switching it while running takes effect. Needs the native planner
(runs on AGNOS)."""
import os
import tempfile
import pytest

try:
  from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  from openpilot.selfdrive.controls.lib.stop_hold import STOP_HOLD_S
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs
except ImportError as e:   # dlopen of the native MPC / msgq libraries fails off-device
  pytest.skip(f"native planner unavailable: {e}", allow_module_level=True)

FRAMES = round(STOP_HOLD_S / 0.05)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
  with tempfile.TemporaryDirectory() as d:
    monkeypatch.setenv("BOGPILOT_PARAMS_DIR", os.path.join(d, "bp"))
    yield d
  from openpilot.common.params import Params
  for k in ("StopHold", "LongitudinalTune"):   # leave the shared params as found for later tests
    Params().remove(k)


def _planner(stop_hold=None, tuning=True):
  p = LongitudinalPlanner(ap1_cp(), init_v=0.0)
  s = p.long_accel.store
  for k in ("StopHold", "LongitudinalTune"):
    s.remove(k)
  s.put_bool("LongitudinalTune", bool(tuning), block=True)
  if stop_hold is not None:
    s.put_bool("StopHold", stop_hold, block=True)
  s.invalidate()
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)   # as test_stop_hold_planner: no speed-control hold-over around the launch
  return p, s


def _launch(p, steps=140):
  """Stopped behind a stopped car for 50 cycles, then it moves off. Returns the output_should_stop per cycle."""
  out = []
  for k in range(steps):
    lead = (5.5, 0.0) if k < 50 else (8.0, 6.0)
    p.update(SM(msgs(0.0, 20.0, lead=lead, a_ego=0.0)))
    out.append(bool(p.output_should_stop))
  return out


def test_key_is_a_bool_off_by_default_at_standard_level():
  assert BOGPILOT_PARAMS["StopHold"][:5] == ("PERSISTENT", "BOOL", "0", 2, "0")


def test_default_off_passes_the_stock_should_stop_through_with_no_hold():
  p, _ = _planner()
  assert p._stop_hold_toggle() is False
  seen = []
  orig = p.stop_hold.update
  p.stop_hold.update = lambda *a: seen.append(a) or orig(*a)
  off = _launch(p)
  assert seen == []                                   # the hold is never consulted
  assert all(off[:50]) and not off[-1]


def _run(stop_hold):
  """One planner at a time: both planners share the same params store, so two in one loop would see each other's toggle."""
  p, _ = _planner(stop_hold=stop_hold)
  rel, acc = [], []
  for k in range(140):
    lead = (5.5, 0.0) if k < 50 else (8.0, 6.0)
    p.update(SM(msgs(0.0, 20.0, lead=lead, a_ego=0.0)))
    rel.append(bool(p.output_should_stop)); acc.append(float(p.output_a_target))
  return p, rel, acc


def test_on_releases_the_stop_later_by_the_hold_and_changes_nothing_else():
  _, s0, a0 = _run(None)
  p1, s1, a1 = _run(True)
  assert p1._stop_hold_toggle() is True
  assert all(s0[:50]) and all(s1[:50])
  r0, r1 = s0.index(False, 50), s1.index(False, 50)
  assert r1 - r0 >= FRAMES                            # released later by the hold, never earlier
  assert a0 == a1                                     # the planned acceleration is untouched


def test_switching_it_while_running_takes_effect_and_resets_the_hold():
  p, s = _planner(stop_hold=True)
  _launch(p, 40)                                      # stopped behind a stopped car
  assert p.stop_hold.stopping is True                 # a stop is in force
  s.put_bool("StopHold", False, block=True)
  s.invalidate()
  _launch(p, 5)
  assert p._stop_hold_toggle() is False and p.stop_hold.stopping is False and p.stop_hold.n == 0


def test_longitudinal_tuning_off_also_turns_it_off():
  p, _ = _planner(stop_hold=True, tuning=False)
  assert p._stop_hold_toggle() is False
