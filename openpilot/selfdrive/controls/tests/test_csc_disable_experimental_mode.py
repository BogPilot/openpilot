"""Disable in Experimental Mode (CSCDisableExperimentalMode, BogPilot file toggle, default OFF).

OFF (default): Curve Speed Control stays active in Experimental Mode, exactly as before. ON: while the planner's resolved
Experimental Mode is active, CSC is skipped like Curve Speed Control being off: the curve request releases at the release
jerk, the cruise accel cap is lifted and bogpilotPlan.cscActive goes False. Synthetic messages, no drive."""
import math

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib.curve_speed_planner import RELEASE_JERK
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import K, SM, drive, msgs, planner, road

KEY = A.EXP_DISABLE_TOGGLE
CURVE = road(300.0, K, 150.0)


@pytest.fixture
def prefs(tmp_path, monkeypatch):
  d = tmp_path / "prefs"
  d.mkdir()
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(d))
  return d


def set_toggle(prefs, on):
  (prefs / KEY).write_text("1" if on else "0")


def approach(p, experimental, n=60, e2e_accel=0.0, s0=220.0):
  for i in range(n):
    p.update(SM(msgs(20.0, 30.0, s0 + 20.0 * i * DT_MDL, CURVE, experimental=experimental, e2e_accel=e2e_accel)))
  return p


def snapshot(p):
  c = p.curve_speed
  return (p.output_a_target, p.a_cruise, c.a_curve, c.cruise_ceiling, c.valid, c.controlling, c.target, c.v_cruise_out)


def test_key_is_a_file_toggle_default_off_and_backed_up(prefs):
  from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
  from openpilot.common.bogpilot_toggles import FILE_TOGGLES
  from openpilot.system.bogpilot.settings_backup import FILE_KEYS
  assert KEY == "CSCDisableExperimentalMode"
  assert FILE_TOGGLES[KEY][0] is False
  assert KEY not in BOGPILOT_PARAMS          # file toggle: the committed params library is untouched
  assert KEY in FILE_KEYS


def test_missing_off_and_unknown_files_read_off(prefs):
  c = A.Ap1CurveSpeed.__new__(A.Ap1CurveSpeed)
  for text, want in ((None, False), ("", False), ("0", False), ("junk", False), ("1", True), ("true", True), ("on", True)):
    if text is None:
      (prefs / KEY).unlink(missing_ok=True)
    else:
      (prefs / KEY).write_text(text)
    c._exp_disable, c._exp_disable_next = False, -1.0
    assert c._exp_disable_on() is want, text


@pytest.mark.parametrize("toggle", [None, False])
def test_default_off_keeps_csc_active_in_experimental_mode(prefs, toggle):
  if toggle is not None:
    set_toggle(prefs, toggle)
  p = approach(planner(), True, e2e_accel=0.0)
  c = p.curve_speed
  assert c.valid and c.controlling and c.a_curve < 0.0


def test_default_off_is_bit_identical_to_before_in_experimental_mode(prefs):
  # Same drive with the file absent and with an explicit OFF: identical outputs, and CSC still caps cruise accel.
  outs = []
  for text in (None, "0"):
    (prefs / KEY).unlink(missing_ok=True)
    if text is not None:
      (prefs / KEY).write_text(text)
    p, log = planner(), []
    for i in range(150):
      p.update(SM(msgs(20.0, 30.0, 150.0 + 20.0 * i * DT_MDL, CURVE, experimental=True, e2e_accel=0.5)))
      log.append(snapshot(p))
    outs.append(log)
  assert outs[0] == outs[1]
  assert any(row[2] < 0.0 for row in outs[0])
  assert any(math.isfinite(row[3]) for row in outs[0])      # cruise accel ceiling was applied by CSC


def test_toggle_on_without_experimental_mode_csc_works_normally(prefs):
  set_toggle(prefs, True)
  a, b = planner(), planner()
  for i in range(80):
    m = SM(msgs(20.0, 30.0, 200.0 + 20.0 * i * DT_MDL, CURVE, experimental=False))
    a.update(m)
    b.curve_speed.update(m, 20.0, 30.0, False)   # direct call without the new argument: default experimental=False
  assert a.curve_speed.valid and a.curve_speed.a_curve < 0.0
  assert a.curve_speed.a_curve == b.curve_speed.a_curve


def test_toggle_on_in_experimental_mode_skips_csc(prefs):
  set_toggle(prefs, True)
  p = approach(planner(), True, n=80, e2e_accel=0.5)
  c = p.curve_speed
  assert c.a_curve == 0.0 and not c.valid and not c.controlling
  assert c.cruise_ceiling == math.inf
  import openpilot.cereal.messaging as messaging
  m = messaging.new_message('bogpilotPlan')
  c.fill(m.bogpilotPlan)
  assert m.bogpilotPlan.cscActive is False and m.bogpilotPlan.cscControllingSpeed is False
  assert c.v_cruise_out == pytest.approx(30.0)


def test_toggle_on_matches_csc_off_while_experimental(prefs):
  set_toggle(prefs, True)
  a = approach(planner(), True, n=100, e2e_accel=0.5)
  b = approach(planner(toggle=False), True, n=100, e2e_accel=0.5)
  assert snapshot(a)[0] == pytest.approx(snapshot(b)[0], abs=1e-9)
  assert a.curve_speed.a_curve == b.curve_speed.a_curve == 0.0


def test_mid_curve_transitions_are_smooth(prefs):
  set_toggle(prefs, True)
  p = planner()
  trace = []
  # Regular mode into the curve: CSC brakes.
  for i in range(60):
    p.update(SM(msgs(20.0, 30.0, 220.0 + 20.0 * i * DT_MDL, CURVE, experimental=False)))
    trace.append((p.curve_speed.a_curve, p.output_a_target))
  assert p.curve_speed.a_curve < -0.3 and p.curve_speed.valid
  enter = p.curve_speed.a_curve
  # Experimental Mode turns on mid-curve: the curve request releases at the release jerk, never steps to 0.
  released_at = None
  for i in range(80):
    p.update(SM(msgs(20.0, 30.0, 220.0 + 20.0 * (60 + i) * DT_MDL, CURVE, experimental=True, e2e_accel=-0.2)))
    trace.append((p.curve_speed.a_curve, p.output_a_target))
    if p.curve_speed.a_curve == 0.0 and released_at is None:
      released_at = i
  assert not p.curve_speed.valid
  first_after = trace[60][0]
  assert first_after < 0.0 and first_after >= enter - 1e-9          # no jump to 0 on the first skipped tick
  assert released_at is not None and released_at >= 2
  # Experimental Mode turns off again: CSC braking comes back in gradually.
  back_start = len(trace)
  for i in range(80):
    p.update(SM(msgs(20.0, 30.0, 220.0 + 20.0 * (140 + i) * DT_MDL, CURVE, experimental=False)))
    trace.append((p.curve_speed.a_curve, p.output_a_target))
  assert p.curve_speed.valid and p.curve_speed.a_curve < -0.3
  assert trace[back_start][0] > enter + 0.05                         # not straight back to full curve braking
  dt = DT_MDL * 2.0   # generous bound: model clock step is about DT_MDL
  for (a0, o0), (a1, o1) in zip(trace[58:], trace[59:], strict=False):
    assert abs(a1 - a0) <= RELEASE_JERK * dt + 0.2, (a0, a1)
    assert abs(o1 - o0) <= 0.3, (o0, o1)      # plan output never steps at either Experimental Mode edge
  # Leaving Experimental Mode resumes from the plan output, not from the uncapped cruise accel.
  assert trace[back_start][1] <= trace[back_start - 1][1] + 0.3


def test_conditional_experimental_path_uses_resolved_flag(prefs):
  # self.experimental is the resolved flag (manual Experimental Mode or conditional); the planner passes it through.
  set_toggle(prefs, True)
  p = planner()
  p.long_accel = None   # force the fallback path: resolved = manual flag
  approach(p, True, n=80)
  assert p.experimental is True and not p.curve_speed.valid
  p2 = planner()

  class Conditional:
    def __init__(self, inner):
      self.inner = inner

    def __getattr__(self, name):
      return getattr(self.inner, name)

    def update(self, *a, **k):
      if self.inner is not None:
        self.inner.update(*a, **k)
      return True   # Conditional Experimental Mode active
  if p2.long_accel is not None:
    p2.long_accel = Conditional(p2.long_accel)
    approach(p2, False, n=80)
    assert p2.experimental is True and not p2.curve_speed.valid and p2.curve_speed.a_curve == 0.0


@pytest.mark.parametrize("e2e_accel", [-1.5, -0.2, 0.3, 0.8])
def test_csc_off_saved_on_matches_saved_off_through_experimental_mode(prefs, e2e_accel):
  # Curve Speed Control off: the Gas / Brake row shows Disable in Experimental Mode OFF and disabled, but keeps a saved
  # ON. Driving must follow what the switch shows, so a saved ON behaves exactly like a saved OFF (and like before the
  # toggle existed), including leaving Experimental Mode mid-curve.
  def run(saved):
    (prefs / KEY).unlink(missing_ok=True)
    if saved is not None:
      set_toggle(prefs, saved)
    p, log = planner(toggle=False), []
    phases = [(True, 60), (False, 40), (True, 15), (False, 15), (True, 15), (False, 40)]
    i = 0
    for experimental, n in phases:
      for _ in range(n):
        p.update(SM(msgs(20.0, 30.0, 220.0 + 20.0 * i * DT_MDL, CURVE, experimental=experimental, e2e_accel=e2e_accel)))
        comfort = None if p.arbiter is None else (p.arbiter.comfort, p.arbiter.initialized)
        log.append((snapshot(p), p.curve_speed.skipped_experimental, comfort))
        i += 1
    return log
  off, on, absent = run(False), run(True), run(None)
  assert all(not row[1] for row in on)      # never skipped by the saved ON while Curve Speed Control is off
  assert on == off == absent


def test_disable_experimental_mode_still_observes_map_memory(prefs):
  # Issue #6: skipping CSC in Experimental Mode must still advance map_memory latch/ghost distance countdowns
  from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data
  from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Tick
  set_toggle(prefs, True)
  p = planner(toggle=True)
  p.curve_speed._map_tick = Tick(MapdV2Data(True, 10.0, 0, 0, 0.0))
  # Seed a ghost entry in map_memory, then drive in Experimental Mode with CSC disabled
  p.curve_speed.planner.map_memory.add_ghost(10.0)
  p.curve_speed.planner.map_memory.ghost_left = 100.0
  assert p.curve_speed.planner.map_memory.is_ghost(10.0)
  # Drive 150 m at 20 m/s in Experimental Mode (7.5 s = 150 ticks at 20 Hz)
  for i in range(150):
    p.update(SM(msgs(20.0, 30.0, 20.0 * i * DT_MDL, CURVE, experimental=True)))
    assert p.curve_speed.skipped_experimental is True
  # Ghost distance (100 m) must have counted down to 0 while driving in Experimental Mode
  assert not p.curve_speed.planner.map_memory.is_ghost(10.0)
