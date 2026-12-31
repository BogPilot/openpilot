"""Step 1 CSC a_curve invariants, undropped bogpilotPlan.vCruise, down-tap / e2e anti-windup,
continuous kinematic-to-hold transition, bounded blinker hold, and vision-noise urgent-braking immunity."""
import math

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.curve_speed_planner import (
  A_MIN, A_START_FLAT, A_URGENT_MIN, BLINKER_HOLD_MAX_S, T_HOLD, CurveSpeedPlanner,
)
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs, planner, road
from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick, live

MPH = 0.44704


def _attach_map(p, points):
  cs = p.curve_speed
  cs.store = Store()
  tick = Tick(live(), points)
  cs._map_tick = tick
  return tick


def test_no_premature_activation_or_dash_drop_on_distant_sharp_curve():
  """A distant sharp turn (14 mph at 350 m) must NEVER engage CSC or drop bogpilotPlan.vCruise."""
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


def test_v_cruise_never_dropped_during_active_curve_braking():
  """Even while CSC is actively braking for a curve, bogpilotPlan.vCruise stays at the undropped set speed
  and cscControllingSpeed / cscSpeed drive the comma HUD indicator."""
  p = planner()
  lat = p.curve_speed.csc.effective_lateral_acceleration()
  k_18mph = lat / ((18.0 * MPH) ** 2)
  tick = _attach_map(p, [(240.0, k_18mph)])
  pm = type("PM", (), {"sent": {}, "send": lambda self, s, m: self.sent.__setitem__(s, m)})()
  for i in range(20):
    p.update(SM(msgs(28.0 * MPH, 35.0 * MPH, i * 0.5, road(), a_ego=0.0)))
    p.publish_bogpilot_plan(pm)
    bp = pm.sent["bogpilotPlan"].bogpilotPlan
    assert not bp.cscControllingSpeed
    assert bp.vCruise == pytest.approx(35.0 * MPH, abs=1e-3)
  tick.reader.set([(60.0, k_18mph)])
  saw_active = False
  min_a = 0.0
  for i in range(20):
    p.update(SM(msgs(28.0 * MPH, 35.0 * MPH, 100.0 + i * 0.5, road(), a_ego=-0.2)))
    p.publish_bogpilot_plan(pm)
    bp = pm.sent["bogpilotPlan"].bogpilotPlan
    if bp.cscControllingSpeed:
      saw_active = True
      min_a = min(min_a, float(p.output_a_target))
      assert p.output_a_target < 0.0
      assert bp.vCruise == pytest.approx(35.0 * MPH, abs=1e-3)
      assert bp.cscSpeed == pytest.approx(18.0 * MPH, abs=0.2)
  assert saw_active and min_a < -0.35


def test_immediate_release_when_curve_clears_or_loosens():
  p = CurveSpeedPlanner()
  k_tight = 2.0 / (10.0 ** 2)
  for _ in range(5):
    a1 = p.update(18.0, DT_MDL, 2.0, 0.35, map_points=[(80.0, k_tight)], v_cruise=20.0)
  assert a1 is not None and a1 <= -A_START_FLAT and p.engaged
  k_loose = 2.0 / (22.0 ** 2)
  for _ in range(15):
    a_loose = p.update(18.0, DT_MDL, 2.0, 0.35, map_points=[(80.0, k_loose)], v_cruise=20.0)
  assert a_loose is None and not p.engaged
  a1b = p.update(18.0, DT_MDL, 2.0, 0.35, map_points=[(80.0, k_tight)], v_cruise=20.0)
  assert a1b is not None and p.engaged
  for _ in range(15):
    a2 = p.update(18.0, DT_MDL, 2.0, 0.35, map_points=[], v_cruise=20.0)
  assert a2 is None and not p.engaged and p.v_limit == math.inf


def test_e2e_anti_windup_down_tap_drops_immediately():
  """When e2e wins min() in Experimental Mode, a_cruise must not wind up above output_a_target."""
  p = planner()
  for _ in range(40):
    p.update(SM(msgs(23.5 * MPH, 30.0 * MPH, 0.0, road(), experimental=True, e2e_accel=0.20)))
  assert p.a_cruise <= 0.25
  a_seq = []
  for _ in range(10):
    p.update(SM(msgs(23.5 * MPH, 20.0 * MPH, 0.0, road(), experimental=True, e2e_accel=0.20)))
    a_seq.append(float(p.output_a_target))
  assert any(a < 0.0 for a in a_seq[:4]), a_seq
  assert a_seq[-1] < -0.5, a_seq


def test_crisp_regular_mode_down_tap_above_set():
  """Regular-mode down-tap on AP1 lifts off at >= 2.0 m/s^3 and brakes with full cruise gain/jerk."""
  assert lp.ABOVE_SET_LIFTOFF_JERK == 2.0
  p = planner()
  for _ in range(30):
    p.update(SM(msgs(23.0 * MPH, 30.0 * MPH, 0.0, road(), experimental=False)))
  assert p.output_a_target > 0.3
  a_seq = []
  for _ in range(25):
    p.update(SM(msgs(23.0 * MPH, 20.0 * MPH, 0.0, road(), experimental=False)))
    a_seq.append(float(p.output_a_target))
  assert any(a <= 0.0 for a in a_seq[:8]), a_seq
  assert min(a_seq) < -0.8, a_seq


def test_late_curve_engages_immediately_without_rolldown_lag():
  p = CurveSpeedPlanner()
  v = 20.0
  for _ in range(10):
    assert p.update(v, DT_MDL, 2.0, 0.35, map_points=[], v_cruise=25.0) is None
  k = 2.0 / (12.0 ** 2)
  a0 = p.update(v, DT_MDL, 2.0, 0.35, map_points=[(60.0, k)], v_cruise=25.0)
  assert a0 is not None and a0 < 0.0 and p.engaged
  for _ in range(12):
    a = p.update(v, DT_MDL, 2.0, 0.35, map_points=[(60.0, k)], v_cruise=25.0)
  assert a is not None and a < -1.0 and p.engaged


def test_continuous_transition_between_kinematic_and_inside_curve_hold():
  """Sweep distance across the kinematic-to-hold boundary (2*d_pred/(v_c+v_pred) == T_HOLD):
  a_curve must be C^0 continuous with zero jump."""
  p = CurveSpeedPlanner()
  vc, v_ego, delay = 10.0, 10.5, 0.35
  k = 2.0 / (vc * vc)
  p.update(15.0, DT_MDL, 2.0, delay, map_points=[(60.0, k)], v_cruise=20.0)
  assert p.engaged
  d_vals = [30.0 - 0.05 * i for i in range(590)]
  a_vals = [p.update(v_ego, DT_MDL, 2.0, delay, map_points=[(d, k)], v_cruise=20.0) for d in d_vals]
  assert all(a is not None for a in a_vals)
  max_step = max(abs(b - a) for a, b in zip(a_vals, a_vals[1:], strict=False))
  assert max_step < 0.02, f"discontinuity in a_curve across kinematic->hold transition: max_step={max_step}"


def test_blinker_hold_without_map_is_bounded():
  """Without map data, an in-progress vision slowdown is held during blinker, then cleanly expires at BLINKER_HOLD_MAX_S."""
  p = CurveSpeedPlanner()
  a0 = p.update(18.0, DT_MDL, 2.0, 0.35, vision=([50.0, 60.0, 70.0], [10.0, 10.0, 10.0]), v_cruise=20.0, blinker=False)
  assert a0 is not None and p.engaged
  held_ticks = 0
  for _ in range(int(BLINKER_HOLD_MAX_S / DT_MDL) + 10):
    a = p.update(14.0, DT_MDL, 2.0, 0.35, vision=None, map_points=[], v_cruise=20.0, blinker=True)
    if a is not None:
      assert p.blinker_hold
      held_ticks += 1
    else:
      assert p.inactive_reason == "blinker_hold_expired"
      break
  assert held_ticks == int(round(BLINKER_HOLD_MAX_S / DT_MDL))
  assert not p.engaged


def test_single_noisy_vision_node_cannot_trigger_urgent_braking():
  """A single noisy vision node demanding < CurveMaxDecel alongside gentle vision nodes or a distant mild map curve
  must NEVER trigger AP1 urgent braking past CurveMaxDecel."""
  p = CurveSpeedPlanner()
  d_vis = [20.0, 80.0, 90.0, 100.0, 110.0]
  v_vis = [8.0, 16.0, 16.0, 16.0, 16.0]
  k_mild = 2.0 / (16.5 ** 2)
  for _ in range(15):
    a = p.update(18.0, DT_MDL, 2.0, 0.35, vision=(d_vis, v_vis), map_points=[(90.0, k_mild)],
                 v_cruise=20.0, urgent_ok=True)
    assert a >= A_MIN - 1e-9
    assert not p.urgent
  assert a == pytest.approx(A_MIN)
  d_real = [25.0, 30.0, 35.0]
  v_real = [8.0, 8.0, 8.0]
  for _ in range(5):
    a = p.update(18.0, DT_MDL, 2.0, 0.35, vision=(d_real, v_real), map_points=[], v_cruise=20.0, urgent_ok=True)
  assert p.urgent and a < A_MIN and a >= A_URGENT_MIN


def test_inside_curve_far_below_curve_speed_does_not_engage():
  """Going far below a curve's speed (e.g. 10 mph in a 30 mph curve) must NOT engage CSC or light up the HUD."""
  p = CurveSpeedPlanner()
  vc = 13.4   # ~30 mph
  k = 2.0 / (vc * vc)
  # Inside the curve (points from 1 m to 50 m ahead) at 4.5 m/s (~10 mph), set speed 20 m/s
  pts = [(float(d), k) for d in range(1, 51, 5)]
  a = p.update(4.5, DT_MDL, 2.0, 0.35, map_points=pts, v_cruise=20.0)
  assert a is None and not p.engaged
