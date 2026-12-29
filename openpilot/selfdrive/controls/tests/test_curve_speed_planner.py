"""Unit tests for the first-principles CurveSpeedPlanner (a_curve candidate in min())."""
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest
from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.modeld.constants import ModelConstants

from openpilot.common.realtime import DT_MDL

T = np.array(ModelConstants.T_IDXS)
DT = DT_MDL
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import ModelClock
from openpilot.selfdrive.controls.lib.curve_speed_planner import (
  A_MIN, A_START_FLAT, A_START_MAX, A_URGENT_MIN, DEFAULT_ACTION_DELAY, G_MPS2, GRADE_DECEL_GAIN,
  MAP_SPEED_FLOOR, TESLA_CSC_MAX_LAT_ACCEL, VISION_URGENT_CONFIRM_S,
  CurveSpeedPlanner, curve_speed_planner_for, pedal_curve_floor, tesla_csc_lateral_accel, vision_curve_points,
)


from openpilot.selfdrive.modeld.constants import ModelConstants as _MC
_T = np.array(_MC.T_IDXS)
DT = 0.05
LAT = TESLA_CSC_MAX_LAT_ACCEL

def path(v_ego, curvature_at, v_model=None):
  v = np.full(len(_T), v_ego if v_model is None else v_model, dtype=float)
  x = v * _T
  k = np.array([curvature_at(xi) for xi in x])
  return x, v, k * v, _T

def curve_ahead(start_m, k, length=1e9):
  return lambda x: k if start_m <= x < start_m + length else 0.0

def vision(v_ego, curvature_at, lat=LAT, **kw):
  return vision_curve_points(*path(v_ego, curvature_at, **kw), lat)


def _road_vision(d_start, d_end, k, v=20.0, n=33):
  xs = np.linspace(0.0, 200.0, n)
  vs = np.full(n, v)
  ts = np.linspace(0.0, 10.0, n)
  yaw = np.where((xs >= d_start) & (xs <= d_end), k * v, 0.0)
  return vision_curve_points(xs, vs, yaw, ts, TESLA_CSC_MAX_LAT_ACCEL)


def test_constants_and_lat_accel():
  assert TESLA_CSC_MAX_LAT_ACCEL == 2.0
  assert A_START_FLAT == 0.35
  assert A_MIN == -1.2
  assert A_URGENT_MIN == -2.5
  assert tesla_csc_lateral_accel(2.5) == 2.0
  assert tesla_csc_lateral_accel(1.6) == 1.6


def test_kinematic_law_and_engagement_threshold():
  p = CurveSpeedPlanner()
  v = 13.86          # 31 mph
  vc = 9.34          # 20.9 mph
  k = 2.0 / (vc * vc)
  # Far away (250 m): well below approach envelope -> not engaged (None)
  a_far = p.update(v, DT_MDL, 2.0, DEFAULT_ACTION_DELAY, map_points=[(250.0, k)], v_cruise=v)
  assert a_far is None and not p.engaged
  # Mid-approach (140 m): eases in smoothly via C^0 approach envelope (no step to -0.39 m/s^2)
  d_mid = 140.0
  a_mid = p.update(v, DT_MDL, 2.0, DEFAULT_ACTION_DELAY, map_points=[(d_mid, k)], v_cruise=v, a_ego=0.0)
  assert a_mid is not None and -C.A_COMF_APPROACH < a_mid < C.A_ENGAGE_CEIL and p.engaged
  # Close enough that kinematic a_req <= -A_COMF_APPROACH (e.g. 95 m): exact kinematic a_req
  d = 95.0
  a_on = p.update(v, DT_MDL, 2.0, DEFAULT_ACTION_DELAY, map_points=[(d, k)], v_cruise=v, a_ego=0.0)
  d_pred = d - v * DEFAULT_ACTION_DELAY
  expected = (vc * vc - v * v) / (2.0 * d_pred)
  assert expected <= -C.A_COMF_APPROACH
  assert a_on == pytest.approx(expected, rel=1e-6)
  assert p.engaged and p.limiting and p.v_limit == pytest.approx(vc, rel=1e-5)


def test_uphill_pitch_shifts_engagement_later():
  p = CurveSpeedPlanner()
  p.pitch = 0.0
  flat = p.engage_decel()
  assert flat == pytest.approx(A_START_FLAT)
  p.pitch = -0.05
  assert p.engage_decel() == pytest.approx(A_START_FLAT)   # downhill unchanged
  p.pitch = 0.05
  up = p.engage_decel()
  assert up == pytest.approx(A_START_FLAT + GRADE_DECEL_GAIN * G_MPS2 * math.sin(0.05))
  assert up > flat
  p.pitch = 0.20
  assert p.engage_decel() == pytest.approx(A_START_MAX)


def test_no_entry_gap_and_immediate_release_after_curve():
  p = CurveSpeedPlanner()
  vc = 10.0
  k = 2.0 / (vc * vc)
  v_set = 15.0
  # Engage approaching
  a1 = p.update(13.0, DT_MDL, 2.0, 0.35, map_points=[(60.0, k)], v_cruise=v_set)
  assert a1 is not None and a1 < -0.35 and p.engaged
  # At 3 m before entry, right at curve speed: stays engaged as <= 0.0 ceiling (no cruise surge!)
  a_near = p.update(vc, DT_MDL, 2.0, 0.35, map_points=[(3.0, k), (10.0, k)], v_cruise=v_set)
  assert a_near is not None and a_near <= 0.0 and p.engaged
  # Inside curve: holds vc
  a_in = p.update(vc, DT_MDL, 2.0, 0.35, map_points=[(1.0, k), (6.0, k)], v_cruise=v_set)
  assert a_in is not None and a_in == pytest.approx(0.0, abs=1e-6) and p.engaged
  # Curve passed (no limiting points): immediate release (None), zero exit hold, zero no-raise latch
  a_out = p.update(vc, DT_MDL, 2.0, 0.35, map_points=[], v_cruise=v_set)
  assert a_out is None and not p.engaged and p.v_limit == math.inf


def test_s_bend_stays_engaged_through_second_curve_then_releases():
  p = CurveSpeedPlanner()
  k1 = 2.0 / (11.0 ** 2)
  k2 = -2.0 / (9.5 ** 2)
  v_set = 17.0
  a1 = p.update(15.0, DT_MDL, 2.0, 0.35, map_points=[(50.0, k1), (110.0, k2)], v_cruise=v_set)
  assert a1 is not None and a1 < -0.35
  # After first curve clears, second curve still ahead keeps it engaged
  a2 = p.update(11.0, DT_MDL, 2.0, 0.35, map_points=[(20.0, k2)], v_cruise=v_set)
  assert a2 is not None and a2 < 0.0 and p.engaged and p.v_limit == pytest.approx(9.5, rel=1e-5)
  # After second curve passes: immediate release
  a3 = p.update(9.5, DT_MDL, 2.0, 0.35, map_points=[], v_cruise=v_set)
  assert a3 is None and not p.engaged


def test_urgent_braking_ap1_confirmed_vs_vision_noise_vs_preap():
  vc = 11.0
  k = 2.0 / (vc * vc)
  v = 24.5  # 55 mph late curve at 50 m -> a_req ~ -5.8 m/s^2

  # 1. AP1 map-backed curve: confirmed immediately -> urgent cap -2.5 m/s^2
  p_map = CurveSpeedPlanner()
  a_map = p_map.update(v, DT_MDL, 2.0, 0.35, map_points=[(50.0, k)], v_cruise=v, urgent_ok=True)
  assert a_map == pytest.approx(A_URGENT_MIN) and p_map.urgent

  # 2. AP1 vision-only noise (1-2 frames): capped at normal CurveMaxDecel (-1.2), NOT -2.5
  p_vis = CurveSpeedPlanner()
  vis = _road_vision(40.0, 80.0, k, v=v)
  for _ in range(2):
    a_v = p_vis.update(v, DT_MDL, 2.0, 0.35, vision=vis, v_cruise=v, urgent_ok=True)
    assert a_v == pytest.approx(A_MIN) and not p_vis.urgent
  # After >= VISION_URGENT_CONFIRM_S (4 frames total): vision confirmed -> unlocks -2.5
  for _ in range(3):
    a_v = p_vis.update(v, DT_MDL, 2.0, 0.35, vision=vis, v_cruise=v, urgent_ok=True)
  assert a_v == pytest.approx(A_URGENT_MIN) and p_vis.urgent

  # 3. Pre-AP (urgent_ok=False, pedal floor): never exceeds pedal floor
  p_pre = CurveSpeedPlanner()
  pre_fl = pedal_curve_floor(-1.2)
  a_pre = p_pre.update(v, DT_MDL, 2.0, 0.40, map_points=[(50.0, k)], v_cruise=v, floor=pre_fl, urgent_ok=False)
  assert a_pre == pytest.approx(pre_fl) and not p_pre.urgent


def test_blinker_keeps_map_active_and_holds_vision_slowdown():
  vc = 12.0
  k = 2.0 / (vc * vc)
  v = 20.0

  # Map curve stays active through blinker
  p = CurveSpeedPlanner()
  a_map = p.update(v, DT_MDL, 2.0, 0.35, map_points=[(80.0, k)], v_cruise=25.0, blinker=True)
  assert a_map is not None and a_map < -0.35 and p.engaged

  # Vision-only slowdown already underway: blinker holds slowdown instead of releasing
  pv = CurveSpeedPlanner()
  vis = _road_vision(40.0, 90.0, k, v=v)
  a1 = pv.update(v, DT_MDL, 2.0, 0.35, vision=vis, v_cruise=25.0, blinker=False)
  assert a1 is not None and a1 < -0.35 and pv.engaged
  a_hold = pv.update(v, DT_MDL, 2.0, 0.35, vision=vis, v_cruise=25.0, blinker=True)
  assert a_hold is not None and a_hold <= 0.0 and pv.engaged and pv.blinker_hold

  # Not engaged + blinker + no map: vision paused, stays None (no false slowdown on lane change)
  p0 = CurveSpeedPlanner()
  a0 = p0.update(v, DT_MDL, 2.0, 0.35, vision=vis, v_cruise=25.0, blinker=True)
  assert a0 is None and not p0.engaged


def test_model_clock_monotonic_and_bounded():
  clk = ModelClock(DT_MDL)
  sm = NS(logMonoTime={"modelV2": 1_000_000_000})
  assert clk.step(sm) == pytest.approx(DT_MDL)
  sm.logMonoTime["modelV2"] = 1_050_000_000
  assert clk.step(sm) == pytest.approx(0.05)
  sm.logMonoTime["modelV2"] = 2_000_000_000
  assert clk.step(sm) == pytest.approx(0.2)
  sm.logMonoTime["modelV2"] = 1_500_000_000
  assert clk.step(sm) == pytest.approx(DT_MDL)


def test_curve_speed_planner_for_platform_gating():
  cp_ap1 = NS(carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True)
  cp_other = NS(carFingerprint="TOYOTA_COROLLA", openpilotLongitudinalControl=True)
  assert curve_speed_planner_for(cp_ap1) is not None
  assert curve_speed_planner_for(cp_other) is None


def test_non_finite_inputs_fail_closed():
  p = C.CurveSpeedPlanner()
  k = 0.03
  v = np.full(len(T), 20.0)
  x = v * T
  yaw = np.where(x >= 60.0, k * v, 0.0)
  vis = C.vision_curve_points(x, v, yaw, T, LAT)
  assert p.update(float("nan"), DT, LAT, 0.35, vision=vis) is None
  assert not p.engaged
  assert p.update(20.0, float("nan"), LAT, float("inf"), vision=None) is None
  assert not p.engaged


def test_straight_and_gentle_roads_never_brake():
  for k in (0.0, 1.0 / 1500.0):
    p = C.CurveSpeedPlanner()
    v = np.full(len(T), 29.0)
    x = v * T
    yaw = np.full(len(T), k * 29.0)
    vis = C.vision_curve_points(x, v, yaw, T, LAT)
    for _ in range(100):
      assert p.update(29.0, DT, LAT, 0.35, vision=vis, v_cruise=30.0) is None


def test_vision_points_curve_speed_and_cleanup():
  k = 0.02
  v = np.full(len(T), 20.0)
  x = v * T
  yaw = np.where(x >= 100.0, k * v, 0.0)
  d, vc = C.vision_curve_points(x, v, yaw, T, LAT)
  assert len(d) and np.all(d >= 100.0 - 1e-9)
  assert vc.min() == pytest.approx((LAT / k) ** 0.5, rel=1e-6)
  # a one-node spike never limits (3-node median along the path)
  yaw_spike = np.zeros(len(T))
  yaw_spike[10] = 0.5
  assert len(C.vision_curve_points(x, v, yaw_spike, T, LAT)[0]) == 0
  # the model planning a near stop is not a sharp curve
  v_slow = np.full(len(T), 3.0)
  assert len(C.vision_curve_points(v_slow * T, v_slow, np.full(len(T), 0.3), T, LAT)[0]) == 0
  # non-finite / short input: nothing
  assert len(C.vision_curve_points([], [], [], [], LAT)[0]) == 0
  yaw_nan = yaw.copy()
  yaw_nan[5] = float("nan")
  assert np.all(np.isfinite(C.vision_curve_points(x, v, yaw_nan, T, LAT)[1]))


def test_longer_delay_brakes_earlier_and_matches_kinematics():
  v, d0, vc = 25.0, 180.0, 10.0
  k = LAT / (vc * vc)
  raws = []
  for delay in (0.0, 0.2, 0.35, 0.4, 0.8):
    p = C.CurveSpeedPlanner()
    p.update(v, DT, LAT, delay, map_points=[(d0, k)], v_cruise=30.0)
    d_pred = d0 - v * delay
    expected = (vc * vc - v * v) / (2.0 * d_pred)
    assert p.raw == pytest.approx(expected, rel=1e-6)
    raws.append(p.raw)
  assert raws == sorted(raws, reverse=True)   # more delay: stronger/earlier braking request


@pytest.mark.parametrize("delay", [0.35, 0.40])
def test_closed_loop_approach_entry_exit(delay):
  k, x0, length = 0.02, 250.0, 120.0
  v_curve = (LAT / k) ** 0.5
  p = C.CurveSpeedPlanner()
  v, s, a_act = 25.0, 0.0, 0.0
  n_delay = max(1, int(round(delay / DT)))
  cmd_q = [0.0] * n_delay
  rows = []
  for i in range(int(35.0 / DT)):
    pts = [(d_m, k) for d_m in np.arange(max(x0 - s, 1.0), x0 + length - s, 10.0) if d_m > 0.0] if s < x0 + length else []
    a_cmd = p.update(v, DT, LAT, delay, map_points=pts, v_cruise=25.0, a_ego=a_act, urgent_ok=True)
    # Simple cruise controller when curve not active
    a_cruise = float(np.clip((25.0 - v) * 0.5, -1.0, 0.8))
    a_want = a_cruise if a_cmd is None else min(a_cruise, a_cmd)
    cmd_q.append(a_want)
    a_act = cmd_q.pop(0)
    rows.append((s, v, a_cmd, i * DT))
    v = max(v + a_act * DT, 0.0)
    s += v * DT
  v_entry = next(v_ for s_, v_, _, _ in rows if s_ >= x0)
  in_curve = [v_ for s_, v_, _, _ in rows if x0 <= s_ < x0 + length]
  assert v_entry <= v_curve + 0.6
  assert min(in_curve) >= v_curve - 0.6
  assert min(a_ for _, _, a_, _ in rows if a_ is not None) >= C.A_MIN - 1e-9
  # Immediate release after curve: zero exit hold
  after = [a_ for s_, _, a_, _ in rows if s_ >= x0 + length + 1.0]
  assert after and all(a_ is None for a_ in after)


def test_module_reads_no_deceleration_profile():
  import inspect
  src = inspect.getsource(C)
  code = src.split('"""', 2)[2]
  assert "DecelerationProfile" not in code and "profile" not in code.lower()


def test_target_rise_is_not_latched():
  p = C.CurveSpeedPlanner()
  for _ in range(40):
    p.update(22.0, DT, LAT, 0.35, map_points=[(70.0, LAT / 11.0 ** 2)], v_cruise=25.0)
  low = p.v_limit
  for _ in range(40):
    p.update(22.0, DT, LAT, 0.35, map_points=[(70.0, LAT / 18.0 ** 2)], v_cruise=25.0)
  assert p.v_limit > low + 1.0


def test_mild_map_curve_does_not_confirm_noisy_vision_urgent_braking():
  # A nearby map point demanding only -0.4 m/s^2 (between -0.35 and normal_floor -1.2)
  # must NOT confirm a noisy vision spike to unlock urgent -2.5 braking.
  p = C.CurveSpeedPlanner()
  v = 24.0
  # Map point at 90 m with vc = 22.3 m/s -> a_map ~= (22.3^2 - 24^2)/(2*(90-8.4)) ~= -0.48 m/s^2 (mild)
  k_mild = LAT / (22.3 * 22.3)
  # Single noisy vision point at 50 m with vc = 10.0 m/s -> a_vis < -1.2 (urgent)
  vis_noisy = (np.array([50.0]), np.array([10.0]))
  a = p.update(v, DT, LAT, 0.35, vision=vis_noisy, map_points=[(90.0, k_mild)], v_cruise=25.0, urgent_ok=True)
  assert a == pytest.approx(C.A_MIN) and not p.urgent

  # By contrast, when the nearby map point itself demands <= normal_floor (-1.2), urgent braking IS unlocked.
  k_sharp = LAT / (16.0 * 16.0)   # at 90 m -> (256 - 576)/(2*81.6) ~= -1.96 <= -1.2
  a2 = p.update(v, DT, LAT, 0.35, vision=vis_noisy, map_points=[(90.0, k_sharp)], v_cruise=25.0, urgent_ok=True)
  assert a2 < C.A_MIN and p.urgent


def test_gentler_curve_max_decel_disables_urgent_braking(monkeypatch):
  monkeypatch.setattr(C, "A_MIN", -0.9)
  p = C.CurveSpeedPlanner()
  k_sharp = LAT / (10.0 * 10.0)
  a = p.update(24.0, DT, LAT, 0.35, map_points=[(45.0, k_sharp)], v_cruise=25.0, urgent_ok=True)
  assert a == pytest.approx(-0.9) and not p.urgent


def test_smooth_c0_approach_and_distant_curve_release():
  # Approaching a 15 m/s curve from 24 m/s: a_curve must ease smoothly from positive to negative
  # with exact C^0 continuity at v_pred == v_allow(d), and must stay disengaged far away.
  p = C.CurveSpeedPlanner()
  vc = 15.0
  k = LAT / (vc * vc)
  v = 24.0
  # 600 m out (v_allow > v + 4.3 m/s): completely unconstrained (None)
  assert p.update(v, DT, LAT, 0.35, map_points=[(600.0, k)], v_cruise=28.0) is None
  assert not p.engaged
  # Sweep distance inward from 350 m down to 120 m: transition across 0 and -A_COMF_APPROACH is continuous
  prev_a = None
  saw_pos = False
  saw_neg = False
  for d in np.linspace(550.0, 120.0, 431):
    a = p.update(v, DT, LAT, 0.35, map_points=[(float(d), k)], v_cruise=28.0)
    if a is not None:
      if a > 0.0:
        saw_pos = True
      if a < -C.A_COMF_APPROACH:
        saw_neg = True
      if prev_a is not None:
        assert abs(a - prev_a) < 0.08, f"step jump at d={d}: {prev_a} -> {a}"
      prev_a = a
  assert saw_pos and saw_neg


def test_distant_next_curve_does_not_pin_exit_acceleration():
  # After exiting a curve at 14 m/s with v_cruise = 25 m/s and another 15 m/s curve 250 m ahead:
  # the car has plenty of room to accelerate normally before braking -> must release (None).
  p = C.CurveSpeedPlanner()
  k_next = LAT / (15.0 * 15.0)
  # First engage on a close curve
  a1 = p.update(14.0, DT, LAT, 0.35, map_points=[(5.0, LAT / (13.0 ** 2))], v_cruise=25.0)
  assert a1 is not None and p.engaged
  # Curve passes; only a distant curve 250 m ahead remains -> immediate release, no positive pin
  a2 = p.update(14.0, DT, LAT, 0.35, map_points=[(250.0, k_next)], v_cruise=25.0)
  assert a2 is None and not p.engaged


def test_in_hold_continuity_and_shallow_floor_clamp():
  # C^0 continuity across both the t_eff == T_HOLD boundary and the a_kin == -a_comf boundary.
  p = C.CurveSpeedPlanner()
  vc = 12.0
  k = LAT / (vc * vc)
  v = 12.2   # slightly above vc so a_kin = (12 - 12.2)/0.6 = -0.333 > -A_COMF_APPROACH at T_HOLD
  prev = None
  for d in np.linspace(30.0, 2.0, 281):
    a = p.update(v, DT, LAT, 0.0, map_points=[(float(d), k)], v_cruise=25.0)
    assert a is not None
    if prev is not None:
      assert abs(a - prev) < 0.02, f"discontinuity at d={d}: {prev} -> {a}"
    prev = a

  # Shallow braking floor (e.g. floor=-0.4, or CurveMaxDecel=-0.8 uphill): a_comf must never exceed |normal_floor|.
  p_shallow = C.CurveSpeedPlanner()
  v2, vc2 = 20.0, 12.0
  k2 = LAT / (vc2 * vc2)
  # Kinematic braking at -0.4 m/s^2 needs d = (20^2 - 12^2) / (2 * 0.4) = 320 m.
  # At d = 300 m, a_kin = -0.427 < -0.40 -> with a_comf clamped to 0.40, planner must already demand full -0.40 floor.
  a_sh = p_shallow.update(v2, DT, LAT, 0.0, map_points=[(300.0, k2)], v_cruise=25.0, floor=-0.4, pitch=0.1)
  assert a_sh == pytest.approx(-0.4, abs=1e-6)
