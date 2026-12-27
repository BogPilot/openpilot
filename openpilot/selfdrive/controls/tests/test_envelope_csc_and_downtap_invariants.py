"""Invariants for continuous approach-speed envelope CSC and down-tap / e2e anti-windup fixes."""
import math
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.curve_speed_planner import CurveSpeedPlanner
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs, planner, road
from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick, live

MPH = 0.44704


def _attach_map(p, points):
  cs = p.curve_speed
  cs.store = Store()
  tick = Tick(live(), points)
  cs._map_tick = tick
  return tick


def test_no_premature_dash_drop_on_distant_sharp_curve():
  """A distant sharp turn (e.g. 14 mph at 350 m) must NEVER drop bogpilotPlan.vCruise (0x389) while below the envelope."""
  p = planner()
  lat = p.curve_speed.csc.effective_lateral_acceleration()
  k_14mph = lat / ((14.0 * MPH) ** 2)
  _attach_map(p, [(350.0, k_14mph)])
  pm = type("PM", (), {"sent": {}, "send": lambda self, s, m: self.sent.__setitem__(s, m)})()
  for i in range(40):
    v = (14.5 + 0.05 * i) * MPH
    p.update(SM(msgs(v, 30.0 * MPH, float(i) * v * DT_MDL, road(), a_ego=0.3)))
    p.publish_bogpilot_plan(pm)
    bp = pm.sent["bogpilotPlan"].bogpilotPlan
    assert not bp.cscControllingSpeed
    assert bp.vCruise == pytest.approx(30.0 * MPH, abs=1e-3)
    assert p.output_a_target > 0.0


def test_no_dash_target_drop_without_active_slowing():
  """IC / HUD target (bogpilotPlan.vCruise) must never drop below set speed while planner accel is non-negative."""
  p = planner()
  lat = p.curve_speed.csc.effective_lateral_acceleration()
  k_18mph = lat / ((18.0 * MPH) ** 2)
  tick = _attach_map(p, [(240.0, k_18mph)])
  pm = type("PM", (), {"sent": {}, "send": lambda self, s, m: self.sent.__setitem__(s, m)})()
  # At 28 mph, 240 m out, approach envelope is well above 28 mph -> must NOT drop
  for i in range(30):
    p.update(SM(msgs(28.0 * MPH, 35.0 * MPH, i * 0.5, road(), a_ego=0.0)))
    p.publish_bogpilot_plan(pm)
    bp = pm.sent["bogpilotPlan"].bogpilotPlan
    if p.output_a_target >= -0.05:
      assert not bp.cscControllingSpeed
      assert bp.vCruise == pytest.approx(35.0 * MPH, abs=1e-3)
  # Now close in to 60 m at 28 mph: envelope is below 28 mph, planner brakes, and dash shows active envelope target
  tick.reader.set([(60.0, k_18mph)])
  saw_active = False
  for i in range(40):
    p.update(SM(msgs(28.0 * MPH, 35.0 * MPH, 100.0 + i * 0.5, road(), a_ego=-0.2)))
    p.publish_bogpilot_plan(pm)
    bp = pm.sent["bogpilotPlan"].bogpilotPlan
    if bp.cscControllingSpeed:
      saw_active = True
      assert p.output_a_target < -0.05 or -0.2 < -0.15
      assert bp.vCruise < 35.0 * MPH - 0.1
      assert bp.vCruise >= p.curve_speed.planner.v_limit - 1e-3
  assert saw_active


def test_zero_exit_hold_and_zero_no_raise_latch():
  """Clearing or loosening a curve releases v_target immediately on the next tick."""
  p = CurveSpeedPlanner()
  lat = 2.0
  for _ in range(60):
    p.update(22.0, DT_MDL, lat, 0.35, vision=None, map_points=[(60.0, lat / (11.0 ** 2))])
  v_tight = p.v_target
  assert v_tight < 16.0
  # Loosening raises immediately (zero no-raise latch)
  p.update(22.0, DT_MDL, lat, 0.35, vision=None, map_points=[(60.0, lat / (18.0 ** 2))])
  assert p.v_target > v_tight + 3.0
  # Clearing releases to inf immediately (zero exit hold)
  p.update(22.0, DT_MDL, lat, 0.35, vision=None, map_points=[])
  assert p.v_target == math.inf and p.v_envelope == math.inf


def test_e2e_anti_windup_down_tap_drops_immediately():
  """When e2e wins min() in Experimental Mode, a_cruise must not wind up above output_a_target."""
  p = planner()
  # Run 40 ticks in Experimental Mode where e2e holds +0.20 m/s^2 while set speed is 30 mph and v_ego is 23.5 mph
  for _ in range(40):
    p.update(SM(msgs(23.5 * MPH, 30.0 * MPH, 0.0, road(), experimental=True, e2e_accel=0.20)))
  assert p.a_cruise <= 0.25   # anti-windup kept a_cruise near actual output (+0.20), not wound up
  # Now down-tap set speed to 20 mph while still in Experimental Mode (e2e still +0.20)
  a_seq = []
  for _ in range(10):
    p.update(SM(msgs(23.5 * MPH, 20.0 * MPH, 0.0, road(), experimental=True, e2e_accel=0.20)))
    a_seq.append(float(p.output_a_target))
  # Must cross below 0 within 4 ticks (0.20 s), not stay positive for 1.0 s
  assert any(a < 0.0 for a in a_seq[:4]), a_seq
  assert a_seq[-1] < -0.5, a_seq


def test_crisp_regular_mode_down_tap_above_set():
  """Regular-mode down-tap on AP1 lifts off at >= 2.0 m/s^3 and brakes with full cruise gain/jerk (not 0.30/0.40)."""
  assert lp.ABOVE_SET_LIFTOFF_JERK == 2.0
  p = planner()
  # Build up positive accel at 23 mph toward 30 mph set
  for _ in range(30):
    p.update(SM(msgs(23.0 * MPH, 30.0 * MPH, 0.0, road(), experimental=False)))
  assert p.output_a_target > 0.3
  # Down-tap to 20 mph
  a_seq = []
  for _ in range(25):
    p.update(SM(msgs(23.0 * MPH, 20.0 * MPH, 0.0, road(), experimental=False)))
    a_seq.append(float(p.output_a_target))
  # Reaches <= 0 quickly and reaches strong regen (< -0.8 m/s^2) within 1.25 s
  assert any(a <= 0.0 for a in a_seq[:8]), a_seq
  assert min(a_seq) < -0.8, a_seq


def test_straight_road_then_curve_target_starts_at_or_below_car_speed():
  """Straight-road ticks leave v_target at a far, high envelope value (well above 130 m/s). On the first tick a curve
  puts the envelope below the car speed, v_target must already be at or below the car speed (no roll-down from that
  high value, which delayed curve onset by many seconds)."""
  from openpilot.selfdrive.controls.lib.curve_speed_planner import ENVELOPE_RATE_DOWN
  p = CurveSpeedPlanner()
  lat = 2.0
  v = 20.0
  for _ in range(40):
    p.update(v, DT_MDL, lat, 0.35, vision=None, map_points=[(250.0, 1.1e-4)])
  assert p.v_envelope > 130.0
  assert p.v_target > 130.0
  k_curve = lat / (12.0 ** 2)
  p.update(v, DT_MDL, lat, 0.35, vision=None, map_points=[(40.0, k_curve)])
  assert p.v_envelope < v - 0.1
  assert p.v_target <= v
  assert p.v_target >= v - ENVELOPE_RATE_DOWN * DT_MDL - 1e-9   # still rolls in, no step below v_ego - rate * dt
  # and it keeps following the envelope down on the next ticks
  prev = p.v_target
  for _ in range(10):
    p.update(v, DT_MDL, lat, 0.35, vision=None, map_points=[(40.0, k_curve)])
    assert p.v_target <= prev + 1e-9
    prev = p.v_target
  assert p.v_target < v - 0.5


def test_curve_entry_from_positive_accel_lifts_off_at_liftoff_jerk():
  """Entering a curve while carrying positive accel lifts off at >= ABOVE_SET_LIFTOFF_JERK (2.0 m/s^3), like a down-tap."""
  from types import SimpleNamespace as NS
  CP = NS(steerRatio=15.0, wheelbase=2.96)
  dt = 0.05
  a_prev = 0.8
  a = lp.get_cruise_accel(False, 15.0, 20.0, a_prev, 0.0, CP, dt, -0.4, True, (-0.875, 1.5), None,
                          ap1_shape=True, above_set=False, curve_tracking=True)
  assert a_prev - a == pytest.approx(lp.ABOVE_SET_LIFTOFF_JERK * dt, abs=1e-9)
  # once at or below zero the normal curve tracking jerk shapes the regen ramp
  a2 = lp.get_cruise_accel(False, 10.0, 20.0, -0.1, 0.0, CP, dt, -0.4, True, (-0.875, 1.5), None,
                           ap1_shape=True, above_set=False, curve_tracking=True)
  assert -0.1 - a2 == pytest.approx(lp.CURVE_TRACKING_JERK * dt, abs=1e-9)

