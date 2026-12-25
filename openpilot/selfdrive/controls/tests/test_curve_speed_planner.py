"""curve_speed_planner.py unit tests: envelope, braking stage, shaping, map point, exit release (no hold)."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.controls.lib.curve_speed_planner import (A_MIN, CURVE_LEAD_S, HOLD_LEAK, MIN_DISTANCE, ONSET_JERK,
                                                                  RELEASE_JERK, START_DECEL, TESLA_CSC_MAX_LAT_ACCEL,
                                                                  CurveSpeedPlanner, MapCurvePoint, curve_speed_planner_for,
                                                                  jerk_limited_distance, landing_decel, map_trigger_distance,
                                                                  tesla_csc_lateral_accel, vision_curve_points)
from openpilot.selfdrive.modeld.constants import ModelConstants

T = np.array(ModelConstants.T_IDXS)
DT = 0.05
LAT = TESLA_CSC_MAX_LAT_ACCEL


def path(v_ego, curvature_at, v_model=None):
  """Constant-speed model path: (x, v, yaw, t); curvature_at(x) -> 1/m along the path."""
  v = np.full(len(T), v_ego if v_model is None else v_model, dtype=float)
  x = v * T
  k = np.array([curvature_at(xi) for xi in x])
  return x, v, k * v, T


def curve_ahead(start_m, k, length=1e9):
  return lambda x: k if start_m <= x < start_m + length else 0.0


def vision(v_ego, curvature_at, lat=LAT, **kw):
  return vision_curve_points(*path(v_ego, curvature_at, **kw), lat)


def step(p, v, curvature_at, delay=0.35, lat=LAT, **kw):
  return p.update(v, DT, lat, delay, vision=vision(v, curvature_at, lat), **kw)


# --- one cornering limit, factory ---

def test_one_lateral_limit_lower_value_wins():
  assert tesla_csc_lateral_accel(2.3) == pytest.approx(TESLA_CSC_MAX_LAT_ACCEL)
  assert tesla_csc_lateral_accel(1.7) == pytest.approx(1.7)
  assert TESLA_CSC_MAX_LAT_ACCEL == 2.0 and CURVE_LEAD_S == 0.5 and MIN_DISTANCE == 5.0


def test_factory_same_platforms_as_before():
  def cp(fp, long):
    return SimpleNamespace(carFingerprint=fp, openpilotLongitudinalControl=long)
  assert isinstance(curve_speed_planner_for(cp("TESLA_AP1_MODELS", True)), CurveSpeedPlanner)
  for fp, long in (("TESLA_AP1_MODELS", False), ("TESLA_MODEL_3", True), ("HONDA_CIVIC", True), ("", True)):
    assert curve_speed_planner_for(cp(fp, long)) is None
  preap = SimpleNamespace(carFingerprint="TESLA_PREAP_MODELS", openpilotLongitudinalControl=True, pcmCruise=False)
  assert isinstance(curve_speed_planner_for(preap, pedal_ok=True), CurveSpeedPlanner)
  assert curve_speed_planner_for(preap, pedal_ok=False) is None


# --- envelope ---

def test_vision_points_curve_speed_and_cleanup():
  k = 0.02
  d, vc = vision(20.0, curve_ahead(100.0, k))
  assert len(d) and np.all(d >= 100.0 - 1e-9)
  assert vc.min() == pytest.approx((LAT / k) ** 0.5, rel=1e-6)
  # a one-node spike never limits (3-node median along the path)
  x, v, yaw, t = path(20.0, lambda s: 0.0)
  yaw = yaw.copy()
  yaw[10] = 0.5
  d, vc = vision_curve_points(x, v, yaw, t, LAT)
  assert len(d) == 0
  # the model planning a near stop is not a sharp curve
  x, v, _, t = path(13.4, lambda s: 0.0, v_model=3.0)
  assert len(vision_curve_points(x, v, np.full(len(t), 0.3), t, LAT)[0]) == 0
  # non-finite / short input: nothing
  assert len(vision_curve_points([], [], [], [], LAT)[0]) == 0
  x, v, yaw, t = path(20.0, curve_ahead(50.0, k))
  yaw = yaw.copy()
  yaw[5] = float("nan")
  assert np.all(np.isfinite(vision_curve_points(x, v, yaw, t, LAT)[1]))


def test_straight_and_gentle_roads_never_brake():
  for curv in (lambda s: 0.0, lambda s: 1 / 1500):
    p = CurveSpeedPlanner()
    out = [step(p, 29.0, curv) for _ in range(100)]
    assert max(abs(a) for a in out) == 0.0


def test_request_matches_kinematics_with_action_delay():
  v, start, k = 13.4, 60.0, 0.0161
  LIFT = C.curve_target_speed_scale()   # curve blend: the one lift at the end (Increase Curve Target Speed, shipped 10 %)
  v_curve = (LAT / k) ** 0.5 * LIFT   # vision-only curve: lifted by the end-of-blend lift (was the unlifted speed)
  for delay in (0.0, 0.35, 0.4, 0.6):
    p = CurveSpeedPlanner()
    p.update(v, DT, LAT, delay, vision=vision(v, curve_ahead(start, k)))
    x_entry = min(xi for xi in v * T if xi >= start)
    expected = -(v ** 2 - v_curve ** 2) / (2 * (x_entry - v * (CURVE_LEAD_S + delay)))
    assert p.raw == pytest.approx(expected, rel=1e-6)
    assert p.v_limit == pytest.approx(v_curve, rel=1e-6)


def test_longer_delay_brakes_earlier_and_lands_softer():
  v, start, k = 25.0, 180.0, 0.02
  raws, caps = [], []
  for delay in (0.2, 0.35, 0.4, 0.8):
    p = CurveSpeedPlanner()
    p.update(v, DT, LAT, delay, vision=vision(v, curve_ahead(start, k)))
    raws.append(p.raw)
    caps.append(landing_decel(3.0, delay))
  assert raws == sorted(raws, reverse=True)       # more delay: stronger request now
  assert caps == sorted(caps, reverse=True)       # more delay: lower landing cap


def test_landing_cap_math():
  assert landing_decel(0.0) == 0.0 and landing_decel(-1.0) == 0.0
  assert landing_decel(math.inf) == math.inf and landing_decel(math.nan) == 0.0
  for delay in (0.0, 0.35, 0.4):
    prev = 0.0
    for gap in np.linspace(0.05, 3.0, 30):
      a = landing_decel(gap, delay)
      assert a > prev
      assert a * delay + a * a / (2 * RELEASE_JERK) == pytest.approx(gap, rel=1e-9)
      prev = a


# --- shaping (Smooth Curve Braking behaviour) ---

def test_starts_without_debounce_and_ramps_at_onset_jerk():
  p = CurveSpeedPlanner()
  out = [step(p, 25.0, curve_ahead(120.0, 0.02)) for _ in range(30)]
  assert out[0] < 0.0                                  # first frame past START_DECEL already brakes (no 0.3 s wait)
  assert out[0] >= -ONSET_JERK * DT - 1e-9
  assert np.min(np.diff([0.0] + out)) >= -ONSET_JERK * DT - 1e-9
  assert min(out) >= A_MIN - 1e-9


def test_weak_request_ignored():
  p = CurveSpeedPlanner()
  # a mild curve far ahead: steady decel below START_DECEL
  out = [step(p, 20.0, curve_ahead(180.0, 1.4 / 19.5 ** 2)) for _ in range(10)]
  assert p.raw > -START_DECEL and max(abs(a) for a in out) == 0.0


def test_hold_leak_while_above_curve_speed():
  """Model wobble (the curve estimate softens for a moment) only eases the held request at HOLD_LEAK."""
  p = CurveSpeedPlanner()
  for _ in range(40):
    step(p, 22.0, curve_ahead(100.0, 0.02))
  held = p.a_curve
  assert held < -0.5
  # wobble: the far curve looks looser for 0.5 s, still slower than the car
  out = [step(p, 22.0, curve_ahead(100.0, 0.015)) for _ in range(10)]
  assert np.max(np.diff([held] + out)) <= HOLD_LEAK * DT + 1e-9


def test_released_at_curve_speed_and_never_below():
  k = 0.05
  v_curve = (LAT / k) ** 0.5
  p = CurveSpeedPlanner()
  for _ in range(40):
    step(p, v_curve + 3.0, curve_ahead(20.0, k))
  assert p.a_curve == pytest.approx(A_MIN)
  v = v_curve - 0.01
  out = [step(p, v, curve_ahead(3.0, k)) for _ in range(40)]
  assert p.landing_cap == 0.0 and out[-1] == 0.0
  assert np.max(np.diff([A_MIN] + out)) <= RELEASE_JERK * DT + 1e-9


def _closed_loop(curvature_of_s, v0, seconds, delay=0.35, lat=LAT, map_fn=None, lag_s=0.25, dead_steps=2):
  """Point mass with actuator dead time + first-order lag. Returns rows (s, v, a_req, v_limit)."""
  p = CurveSpeedPlanner()
  v, s, a = v0, 0.0, 0.0
  hist = [0.0] * (dead_steps + 1)
  rows = []
  for i in range(int(seconds / DT)):
    vis = vision_curve_points(*path(v, lambda x, s0=s: curvature_of_s(s0 + x)), lat)
    ms = map_fn(s) if map_fn else (0.0, 0.0)
    req = p.update(v, DT, lat, delay, vision=vis, map_speed=ms[0], map_speed_raw=ms[1], a_ego=a)
    hist.append(req)
    a += (1 - np.exp(-DT / lag_s)) * (hist[-1 - dead_steps] - a)
    v = max(0.0, v + a * DT)
    s += v * DT
    rows.append((s, v, req, p.v_limit, i * DT))
  return rows


@pytest.mark.parametrize("delay", [0.35, 0.4])
def test_closed_loop_approach_entry_exit(delay):
  k, x0, length = 0.02, 250.0, 120.0      # 10 m/s curve
  LIFT = C.curve_target_speed_scale()   # curve blend: the one lift at the end (Increase Curve Target Speed, shipped 10 %)
  v_curve = (LAT / k) ** 0.5 * LIFT   # lifted curve speed (about 11.0 m/s, was 10.0)
  rows = _closed_loop(lambda s: k if x0 <= s < x0 + length else 0.0, 25.0, 30.0, delay=delay)
  v_entry = next(v for s, v, *_ in rows if s >= x0)
  in_curve = [v for s, v, *_ in rows if x0 <= s < x0 + length]
  assert v_entry <= v_curve + 0.5
  assert min(in_curve) >= v_curve - 0.5
  assert min(r[2] for r in rows) >= A_MIN - 1e-9
  # exit: once the curve is behind, the request is 0 within the release ramp (no hold)
  t_exit = next(t for s, v, a, vl, t in rows if s >= x0 + length)
  assert all(a == 0.0 for s, v, a, vl, t in rows if t >= t_exit + abs(A_MIN) / RELEASE_JERK + DT)


def test_exit_release_has_no_two_second_hold():
  """At the curve speed with the curve ending: the request is fully released by |a|/RELEASE_JERK, far under 2 s."""
  k = 0.02
  v_curve = (LAT / k) ** 0.5
  p = CurveSpeedPlanner()
  for _ in range(60):
    step(p, v_curve + 2.0, curve_ahead(40.0, k))
  a0 = p.a_curve
  assert a0 < -0.3
  n = 0
  while p.a_curve < 0.0:
    step(p, v_curve, lambda s: 0.0)    # curve gone from the envelope
    n += 1
    assert n < 100
  assert n * DT <= abs(a0) / RELEASE_JERK + DT + 1e-9
  assert n * DT < 2.0
  assert p.cruise_ceiling == math.inf   # cruise free again the moment the envelope clears


def test_s_bend_keeps_limiting_through_the_straight_between():
  k1, k2 = 0.02, 0.03                      # 10 m/s then 8.2 m/s
  def road(s):
    if 200.0 <= s < 260.0:
      return k1
    if 290.0 <= s < 350.0:
      return -k2
    return 0.0
  rows = _closed_loop(road, 25.0, 30.0)
  v_between = [v for s, v, *_ in rows if 260.0 <= s < 290.0]
  LIFT = C.curve_target_speed_scale()   # curve blend: the one lift at the end (Increase Curve Target Speed, shipped 10 %)
  v2 = (LAT / k2) ** 0.5 * LIFT                      # lifted curve speed (about 9.0 m/s, was 8.2)
  assert max(v_between) <= (LAT / k1) ** 0.5 * LIFT + 0.5    # never speeds up between the bends
  assert next(v for s, v, *_ in rows if s >= 290.0) <= v2 + 0.5
  assert min(v for s, v, *_ in rows if 200.0 <= s < 350.0) >= v2 - 0.5


def test_cruise_ceiling():
  p = CurveSpeedPlanner()
  step(p, 20.0, lambda s: 0.0)
  assert p.cruise_ceiling == math.inf
  step(p, 20.0, curve_ahead(150.0, 0.02))          # a slower curve ahead: no positive cruise accel
  assert p.cruise_ceiling == 0.0
  step(p, 9.0, curve_ahead(60.0, 0.02))            # the car slower than the curve: accel allowed, bounded
  LIFT = C.curve_target_speed_scale()   # curve blend: the one lift at the end (Increase Curve Target Speed, shipped 10 %)
  v_curve = (LAT / 0.02) ** 0.5 * LIFT   # lifted curve speed
  x_entry = min(xi for xi in 9.0 * T if xi >= 60.0)
  # every curve node must stay reachable at constant accel: the farthest node binds
  x_far = max(xi for xi in 9.0 * T if xi >= 60.0)
  assert p.cruise_ceiling == pytest.approx((v_curve ** 2 - 81.0) / (2 * (x_far - 9.0 * (CURVE_LEAD_S + 0.35))), rel=1e-6)
  assert 0.0 < p.cruise_ceiling < (v_curve ** 2 - 81.0) / (2 * (x_entry - 9.0 * (CURVE_LEAD_S + 0.35)))


def test_inactive_releases_at_release_jerk_and_reset_drops():
  p = CurveSpeedPlanner()
  for _ in range(40):
    step(p, 20.0, curve_ahead(60.0, 0.03))
  a0 = p.a_curve
  assert a0 < -0.5
  a1 = p.update(20.0, DT, LAT, 0.35, active=False)
  assert a1 == pytest.approx(a0 + RELEASE_JERK * DT)
  assert p.cruise_ceiling == math.inf
  p.reset()
  assert p.a_curve == 0.0


def test_non_finite_inputs_fail_closed():
  p = CurveSpeedPlanner()
  assert p.update(float("nan"), DT, LAT, 0.35, vision=vision(20.0, curve_ahead(60.0, 0.03))) == 0.0
  assert p.update(20.0, float("nan"), LAT, float("inf"), vision=None) == 0.0


# --- map point (mapd v2 mapCurveSpeed) ---

def test_jerk_limited_distance_matches_closed_form():
  # from a0 = -a_max straight to constant decel: plain v^2 / 2a
  assert jerk_limited_distance(25.0, -1.2, 15.0) == pytest.approx((625 - 225) / 2.4, rel=1e-6)
  # from a0 = 0: 2 s jerk phase, then constant
  d = jerk_limited_distance(25.0, 0.0, 15.0)
  t1 = 1.2 / 0.6
  v1 = 25.0 - 0.5 * 0.6 * t1 ** 2
  d_expected = 25.0 * t1 - 0.6 * t1 ** 3 / 6 + (v1 ** 2 - 225) / 2.4
  assert d == pytest.approx(d_expected, rel=1e-6)
  # target reached inside the jerk phase
  d = jerk_limited_distance(10.0, 0.0, 9.9)
  assert 0.0 < d < 10.0
  assert jerk_limited_distance(10.0, 0.0, 12.0) == 0.0


def test_map_point_seeds_from_mapd_trigger_rule_and_counts_down():
  m = MapCurvePoint()
  d0 = m.update(15.0, 25.0, 0.0, DT)
  assert d0 == pytest.approx(map_trigger_distance(25.0, 0.0, 15.0) - 25.0 * C.MAP_SEED_MARGIN_S) and d0 > 150.0
  d1 = m.update(15.0, 25.0, 0.0, DT)
  assert d1 == pytest.approx(d0 - 25.0 * DT)
  assert m.update(15.05, 25.0, 0.0, DT) == pytest.approx(d1 - 25.0 * DT)   # same curve
  assert m.update(9.0, 25.0, 0.0, DT) == pytest.approx(map_trigger_distance(25.0, 0.0, 9.0) - 25.0 * C.MAP_SEED_MARGIN_S)  # new curve
  d2 = m.update(0.0, 25.0, 0.0, DT)                                   # mapd gap: kept and counted down
  assert d2 is not None and m.speed == 9.0
  for _ in range(int(C.MAP_GAP_S / DT) + 2):
    out = m.update(0.0, 25.0, 0.0, DT)
  assert out is None and m.speed == 0.0                               # gap longer than MAP_GAP_S: dropped


def test_map_only_curve_brakes_and_lands():
  """A curve only the map knows about (vision sees a straight road) brakes through the same stage."""
  x_curve, v_map = 400.0, 12.0
  seen = {}

  def map_fn(s):
    # mapd reports once inside its trigger distance and until the curve node is passed
    if s >= x_curve:
      return 0.0, 0.0
    if "s0" not in seen:
      if x_curve - s > 400.0:
        return 0.0, 0.0
      seen["s0"] = s
    return v_map, v_map
  rows = _closed_loop(lambda s: 0.0, 25.0, 40.0, map_fn=map_fn)
  assert min(r[2] for r in rows) < -0.3                         # it braked
  assert min(r[2] for r in rows) >= A_MIN - 1e-9
  v_at = next(v for s, v, *_ in rows if s >= x_curve - 5.0)
  v_map = v_map * C.curve_target_speed_scale()   # map-only: lifted once at the end (about 13.2 m/s, was 12.0 unlifted here)
  assert v_at <= v_map + 1.0
  assert min(v for s, v, *_ in rows) >= v_map - 0.6


def test_vision_only_and_map_only_agree_on_the_same_curve_speed():
  p_vis, p_map = CurveSpeedPlanner(), CurveSpeedPlanner()
  k = 0.02
  v_curve = (LAT / k) ** 0.5
  p_vis.update(20.0, DT, LAT, 0.35, vision=vision(20.0, curve_ahead(100.0, k)))
  p_map.update(20.0, DT, LAT, 0.35, vision=None, map_speed=v_curve, map_speed_raw=v_curve)
  assert p_vis.v_limit == pytest.approx(p_map.v_limit, rel=1e-6)
  assert p_map.raw < 0.0


def test_fused_envelope_takes_the_slower_source():
  # 10 m/s vision and 7 m/s map: blends moderately in curvature space while staying within +15 % of the lower source.
  p = CurveSpeedPlanner()
  p.update(20.0, DT, LAT, 0.35, vision=vision(20.0, curve_ahead(100.0, 0.02)), map_speed=7.0, map_speed_raw=7.0)
  assert 7.0 * C.curve_target_speed_scale() <= p.v_limit <= 7.0 * C.BLEND_MAX_OVERSHOOT + 1e-9


def test_module_reads_no_deceleration_profile():
  import inspect
  src = inspect.getsource(C)
  code = src.split('"""', 2)[2]
  assert "DecelerationProfile" not in code and "profile" not in code.lower()


# --- map look-ahead: distance seed and map point ordering ---

def test_map_point_faster_value_is_taken_as_here():
  """Once the slower point has been counted down to the car (MIN_DISTANCE or less), a faster mapd value means the slower
  curve is behind; the curve mapd now reports was triggered while hidden, so its distance is unknown: it is taken as here
  (never a phantom point far ahead, never a late seed)."""
  m = MapCurvePoint()
  m.update(12.0, 25.0, 0.0, DT)
  m.distance = MIN_DISTANCE
  assert m.update(15.0, 12.0, 0.0, DT) == 0.0 and m.speed == 15.0
  assert m.update(15.0, 12.0, 0.0, DT) == 0.0
  assert m.update(11.0, 12.0, 0.0, DT) == pytest.approx(map_trigger_distance(12.0, 0.0, 11.0) - 12.0 * C.MAP_SEED_MARGIN_S)  # fresh trigger


def test_map_point_faster_value_while_still_ahead_is_not_slammed_to_zero():
  """A faster value while the slower point is still well ahead is not a curve the car passed: a different faster curve is
  seeded from mapd's trigger rule instead of being taken as here."""
  m = MapCurvePoint()
  m.update(12.0, 25.0, 0.0, DT)
  assert m.distance > 100.0
  d = m.update(15.0, 25.0, 0.0, DT)
  assert m.speed == 15.0 and d == pytest.approx(_seed(15.0, 25.0)) and d > MIN_DISTANCE


# --- a lower value for a bend the point already tracks (mapd measures it tighter as it comes into range) ---

def test_map_refined_value_keeps_the_counted_down_distance():
  """The 12.2 -> 10.0 m/s refinement seen only about 13 m from a bend: the point stays about 13 m ahead instead of being
  re-seeded a whole trigger distance back (which showed the planner a bend that was already almost here)."""
  m = MapCurvePoint()
  v = 11.0
  m.update(12.2, v, 0.0, DT)
  m.distance = 14.0
  d = m.update(10.0, v, 0.0, DT)
  assert d == pytest.approx(14.0 - v * DT) and m.speed == 10.0
  assert d < _seed(10.0, v) / 5.0
  assert m.update(10.0, v, 0.0, DT) == pytest.approx(14.0 - 2 * v * DT)      # and counts down from there


def test_map_refinement_never_moves_the_point_farther():
  m = MapCurvePoint()
  v = 14.0
  m.update(12.0, v, 0.0, DT)
  m.distance = 900.0                         # a countdown that is too far: the fresh trigger seed is the nearer one
  assert m.update(10.0, v, 0.0, DT) == pytest.approx(_seed(10.0, v))


def test_map_much_lower_value_is_another_curve_and_is_reseeded():
  m = MapCurvePoint()
  v = 14.0
  m.update(12.0, v, 0.0, DT)
  m.distance = 20.0
  low = 12.0 * C.MAP_REFINE_RATIO - 0.5
  assert m.update(low, v, 0.0, DT) == pytest.approx(_seed(low, v)) and m.speed == low
  m2 = MapCurvePoint()
  m2.update(12.0, v, 0.0, DT)
  m2.distance = 20.0
  assert m2.update(12.0 * C.MAP_REFINE_RATIO, v, 0.0, DT) == pytest.approx(20.0 - v * DT)   # at the ratio: a refinement


def test_map_refinement_needs_the_point_still_ahead():
  """Within MIN_DISTANCE of the old point the bend is here: a lower value after that is a new curve, seeded as before."""
  m = MapCurvePoint()
  v = 10.0
  m.update(12.0, v, 0.0, DT)
  m.distance = MIN_DISTANCE + v * DT - 0.01  # the counted-down distance would be just under MIN_DISTANCE
  assert m.update(11.0, v, 0.0, DT) == pytest.approx(_seed(11.0, v))


def test_map_refinement_after_a_gap_keeps_the_countdown():
  m = MapCurvePoint()
  v = 11.0
  m.update(12.2, v, 0.0, DT)
  m.distance = 30.0
  m.update(0.0, v, 0.0, DT)                  # mapd loses the curve for a tick
  d = m.update(10.0, v, 0.0, DT)
  assert d == pytest.approx(30.0 - 2 * v * DT, abs=1e-6)


def _drive(p, v, n, map_raw, **kw):
  a = 0.0
  for _ in range(n):
    a = p.update(v, DT, LAT, 0.35, vision=None, map_speed=max(map_raw, 5.0), map_speed_raw=map_raw, **kw)
  return a


def test_late_lower_map_value_brakes_at_once_and_only_lowers_speed():
  """The real defect: mapd holds 12.2 m/s (above the car, so no braking) until the bend is about 13 m away, then reports
  10.0. The planner must start braking within a second (it used to see a bend 100 m away and ask for almost nothing), keep
  the curve limit at mapd's 10.0 (never above it) and never ask for acceleration."""
  # car at 12.0 m/s (was 11.0): with the end lift the late 10.0 m/s map value becomes 11.0, so at 11.0 the car is already
  # at the lifted curve speed and has nothing to brake for. The late-value behavior itself is unchanged.
  v = 12.0
  p = CurveSpeedPlanner()
  p.map_point.update(12.2, v, 0.0, DT)
  p.map_point.distance = 14.0
  p.map_point.speed = 12.2
  LIFT = C.curve_target_speed_scale()   # curve blend: the one lift at the end (Increase Curve Target Speed, shipped 10 %)
  assert _drive(p, v, 5, 12.2) == 0.0        # 12.2 is above the car: nothing to brake for
  assert p.v_limit == pytest.approx(12.2 * LIFT)   # lifted once at the end (13.42, was 12.2)
  p.map_point.distance = 14.0
  a = 0.0
  prev_lim = p.v_limit
  for _ in range(int(1.0 / DT)):
    a = p.update(v, DT, LAT, 0.35, vision=None, map_speed=10.0, map_speed_raw=10.0)
    assert a <= 0.0 and p.v_limit <= prev_lim + 1e-9 and p.v_limit >= 10.0 * LIFT - 1e-9
    prev_lim = p.v_limit
  assert p.v_limit == pytest.approx(10.0 * LIFT)   # rate-limited smoothly down to 10.0 x the lift
  assert a < -0.5 and a >= A_MIN - 1e-9
  assert p.map_distance < 14.0

  old = CurveSpeedPlanner()                   # what re-seeding does: the point jumps back to a full trigger distance
  old.map_point.update(12.2, v, 0.0, DT)
  old.map_point.distance = 14.0
  old.map_point.speed = 12.2
  old.map_point.update = lambda raw, ve, ae, dt, cap=0.0, _m=old.map_point: (setattr(_m, 'speed', raw), setattr(_m, 'distance', _seed(raw, ve)), _m.distance)[-1]
  a_old = 0.0
  for _ in range(int(1.0 / DT)):
    a_old = old.update(v, DT, LAT, 0.35, vision=None, map_speed=10.0, map_speed_raw=10.0)
  assert a < a_old


def test_refined_map_value_cannot_command_above_the_curve_limit_or_accelerate():
  rng = np.random.default_rng(3)
  p = CurveSpeedPlanner()
  v, raw = 12.0, 12.0
  for i in range(2000):
    if i % 40 == 0:
      raw = float(max(rng.uniform(0.7, 1.1) * raw, 6.0)) if rng.random() < 0.7 else float(rng.uniform(8.0, 16.0))
    a = p.update(v, DT, LAT, 0.35, vision=None, map_speed=raw, map_speed_raw=raw)
    assert a <= 0.0 and a >= A_MIN - 1e-9
    if math.isfinite(p.v_limit) and (i % 40) >= 25:
      # Once rate-limited downward slew settles (< 1.25 s at 8 m/s^2), never above map speed x the lift
      assert p.v_limit <= max(raw, 5.0) * C.curve_target_speed_scale() + 1e-9
    v = max(v + min(a, 0.0) * DT + (0.2 * DT if a == 0.0 and v < 12.0 else 0.0), 5.0)


def test_map_seed_never_beyond_the_loaded_map():
  assert map_trigger_distance(40.0, 0.0, 5.0) == pytest.approx(C.MAP_HORIZON_M)
  assert map_trigger_distance(25.0, 0.0, 24.0) < C.MAP_HORIZON_M


# --- map point through a mapd gap (the curve value drops to 0 and comes back) ---

def _seed(v_map, v_ego, a_ego=0.0):
  return map_trigger_distance(v_ego, a_ego, v_map) - v_ego * C.MAP_SEED_MARGIN_S


def test_map_gap_same_curve_keeps_the_countdown():
  """mapd loses the curve for about 1 s (for example while it switches to the next way): the point keeps counting down
  and is not re-seeded at the full trigger distance when the same value returns."""
  m = MapCurvePoint()
  d0 = m.update(10.0, 14.0, 0.0, DT)
  n_on, n_gap = 50, 20                         # 2.5 s reported, 1.0 s gap
  for _ in range(n_on - 1):
    m.update(10.0, 14.0, 0.0, DT)
  for _ in range(n_gap):
    assert m.update(0.0, 14.0, 0.0, DT) is not None
  back = m.update(10.0, 14.0, 0.0, DT)
  assert back == pytest.approx(d0 - 14.0 * DT * (n_on + n_gap), abs=1e-6)
  assert back < _seed(10.0, 14.0)


def test_map_gap_return_takes_the_nearer_of_countdown_and_fresh_seed():
  m = MapCurvePoint()
  m.update(10.0, 14.0, 0.0, DT)
  m.distance = 400.0                           # a countdown that is too far (for example a seed made at a lower speed)
  m.update(0.0, 14.0, 0.0, DT)
  assert m.update(10.0, 14.0, 0.0, DT) == pytest.approx(_seed(10.0, 14.0))


def test_map_gap_planner_keeps_braking_through_the_gap():
  p = CurveSpeedPlanner()
  for _ in range(40):
    p.update(14.0, DT, LAT, 0.35, vision=None, map_speed=10.0, map_speed_raw=10.0)
  a_before = p.a_curve
  assert a_before < 0.0
  for _ in range(20):
    p.update(14.0, DT, LAT, 0.35, vision=None, map_speed=0.0, map_speed_raw=0.0)
    assert p.v_limit == pytest.approx(10.0 * C.curve_target_speed_scale()) and p.map_distance is not None   # 11.0, was 10.0
  assert p.a_curve <= a_before + 1e-9 or p.a_curve < 0.0


def test_map_gap_ends_when_the_countdown_reaches_the_curve():
  m = MapCurvePoint()
  m.update(10.0, 14.0, 0.0, DT)
  m.distance = 0.5                             # less than one tick of travel
  assert m.update(0.0, 14.0, 0.0, DT) is None and m.speed == 0.0
  assert m.update(10.0, 14.0, 0.0, DT) == pytest.approx(_seed(10.0, 14.0))   # a later report is a new curve


def test_map_gap_explained_by_mapd_skip_rule_is_kept_past_map_gap_s():
  """mapd skips curves faster than vEgo + CURVE_CALC_OFFSET; while the car is that much slower the 0 is expected and the
  point is kept (counted down) until the car is back in range or the curve is behind."""
  m = MapCurvePoint()
  v_map = 14.0
  m.update(v_map, 20.0, 0.0, DT)
  m.distance = 300.0
  v_slow = v_map - C.MAPD_CURVE_CALC_OFFSET - 1.0
  for _ in range(int(3 * C.MAP_GAP_S / DT)):
    assert m.update(0.0, v_slow, 0.0, DT) is not None
  assert m.distance == pytest.approx(300.0 - v_slow * DT * int(3 * C.MAP_GAP_S / DT), abs=1e-6)
  for _ in range(int(C.MAP_GAP_S / DT) + 2):   # car back in mapd's range and still no value: dropped after MAP_GAP_S
    out = m.update(0.0, v_map - 2.0, 0.0, DT)
  assert out is None


def test_map_gap_different_value_is_a_different_curve():
  m = MapCurvePoint()
  m.update(10.0, 14.0, 0.0, DT)
  m.update(0.0, 14.0, 0.0, DT)
  assert m.update(8.0, 14.0, 0.0, DT) == pytest.approx(_seed(8.0, 14.0))    # slower: new trigger
  m.update(0.0, 14.0, 0.0, DT)
  m.distance = MIN_DISTANCE
  assert m.update(12.0, 14.0, 0.0, DT) == 0.0                               # faster, slower point reached: taken as here


def test_map_gap_not_active_drops_the_point():
  p = CurveSpeedPlanner()
  p.update(14.0, DT, LAT, 0.35, vision=None, map_speed=10.0, map_speed_raw=10.0)
  p.update(14.0, DT, LAT, 0.35, vision=None, map_speed=0.0, map_speed_raw=0.0, active=False)
  assert p.map_point.speed == 0.0 and p.map_distance is None


def test_map_gap_closed_loop_lands_on_the_curve_speed():
  """Closed loop, map only: the value drops out for 1 s while braking. The car still lands on the curve speed."""
  x_curve, v_map = 300.0, 10.0
  seen = {}

  def map_fn(s):
    if s >= x_curve:
      return 0.0, 0.0
    if "s0" not in seen:
      if x_curve - s > 150.0:
        return 0.0, 0.0
      seen["s0"] = s
    if seen["s0"] + 30.0 <= s < seen["s0"] + 44.0:   # about 1 s gap at 14 m/s
      return 0.0, 0.0
    return v_map, v_map
  rows = _closed_loop(lambda s: 0.0, 14.0, 40.0, map_fn=map_fn)
  v_at = next(v for s, v, *_ in rows if s >= x_curve - 5.0)
  assert v_at <= v_map * C.curve_target_speed_scale() + 0.45   # lifted map speed (about 11.0, was 10.0)
  assert min(r[2] for r in rows) >= A_MIN - 1e-9


# --- snap-back after a transient slower map value while the curve is still far ahead ---

MPH = 0.44704


def _approach(m, v_map, v, seconds):
  for _ in range(int(round(seconds / DT))):
    m.update(v_map, v, 0.0, DT)


def test_snap_back_from_transient_slower_value_restores_counted_down_distance():
  """The map hop: 22.3 mph curve tracked far ahead, a transient 16.2 mph value for about 1.1 s, then 22.3 mph again while
  the curve is still about 100 m ahead. The 22.3 mph point comes back with its counted-down distance, not 0 m."""
  m = MapCurvePoint()
  v = 12.5
  m.update(22.3 * MPH, v, 0.0, DT)
  _approach(m, 22.3 * MPH, v, 1.0)
  before = m.distance
  assert before > 90.0
  m.update(16.2 * MPH, v, 0.0, DT)
  assert m.speed == pytest.approx(16.2 * MPH)
  _approach(m, 16.2 * MPH, v, 1.1)
  d = m.update(22.3 * MPH, v, 0.0, DT)
  expected = before - v * DT * (1 + int(round(1.1 / DT)) + 1)
  assert m.speed == pytest.approx(22.3 * MPH)
  assert d == pytest.approx(expected, abs=1e-6) and d > 80.0
  assert m.update(22.3 * MPH, v, 0.0, DT) == pytest.approx(d - v * DT)   # keeps counting down from there


def test_snap_back_planner_does_not_dive():
  """Same sequence through the planner: the snap-back must not turn the request into full curve braking."""
  def run(snap_fix):
    p = CurveSpeedPlanner()
    v = 12.5
    out = []
    seq = [(22.3 * MPH, 40), (16.2 * MPH, 22), (22.3 * MPH, 30)]
    for raw, n in seq:
      for _ in range(n):
        if not snap_fix:
          p.map_point.prior = []
        out.append(p.update(v, DT, LAT, 0.35, vision=None, map_speed=raw * 0.96, map_speed_raw=raw))
    return p, out
  p, out = run(True)
  assert p.map_point.distance > 60.0
  assert min(out[-30:]) > A_MIN + 0.5            # gentle approach braking only, no -1.2 dive


def test_repeated_transient_slower_values_restore_each_time():
  m = MapCurvePoint()
  v = 12.5
  m.update(22.3 * MPH, v, 0.0, DT)
  for _ in range(3):
    ref = m.distance
    m.update(16.2 * MPH, v, 0.0, DT)
    _approach(m, 16.2 * MPH, v, 0.5)
    d = m.update(22.3 * MPH, v, 0.0, DT)
    assert d == pytest.approx(ref - v * DT * (2 + int(round(0.5 / DT))), abs=1e-6)
    _approach(m, 22.3 * MPH, v, 0.5)


def test_faster_different_curve_after_close_apex_still_taken_as_here():
  """Curve after curve: the tight curve has been reached (counted down to the car), then mapd reports the wider next
  curve. Unchanged: taken as here."""
  m = MapCurvePoint()
  v = 10.0
  m.update(14.0, v, 0.0, DT)
  m.update(9.0, v, 0.0, DT)            # tighter curve, seeded
  m.distance = 3.0
  assert m.update(13.0, v, 0.0, DT) == 0.0 and m.speed == 13.0


def test_curve_clearing_releases_without_exit_hold():
  p = CurveSpeedPlanner()
  v = 12.5
  for _ in range(60):
    p.update(v, DT, LAT, 0.35, vision=None, map_speed=9.0, map_speed_raw=9.0)
  assert p.a_curve < -0.2
  for _ in range(int(C.MAP_GAP_S / DT) + 2):
    p.update(v, DT, LAT, 0.35, vision=None, map_speed=0.0, map_speed_raw=0.0)
  assert p.map_distance is None
  a = p.a_curve
  for _ in range(int(math.ceil(abs(A_MIN) / RELEASE_JERK / DT)) + 2):
    a = p.update(v, DT, LAT, 0.35, vision=None, map_speed=0.0, map_speed_raw=0.0)
  assert a == 0.0 and p.cruise_ceiling == math.inf


def test_latched_faster_value_keeps_latch_distance():
  m = MapCurvePoint()
  m.update(12.0, 25.0, 0.0, DT)
  d = m.update(15.0, 25.0, 0.0, DT, latch_bound=300.0)
  assert d == pytest.approx(300.0 - 25.0 * C.MAP_SEED_MARGIN_S) and m.latched
