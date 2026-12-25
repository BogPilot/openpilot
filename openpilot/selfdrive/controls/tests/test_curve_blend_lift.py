"""Curve blend and lift: vision and mapd v2 curve speeds are blended, then Increase Curve Target Speed is applied once at
the end, capped by the comfort lateral accel (TESLA_COMFORT_LAT_ACCEL) and by 15 % over the higher source. Synthetic.
"""
import math

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.controls.lib.curve_speed_planner import CurveSpeedPlanner, blend_curve_target, vision_curve_points
from openpilot.selfdrive.controls.tests.test_curve_speed_planner import DT, LAT, curve_ahead, vision
from openpilot.selfdrive.controls.tests.test_curve_target_speed_increase import csc, step

INF = math.inf


def test_switch_and_comfort_constant():
  assert C.CURVE_BLEND_LIFT is True
  assert C.TESLA_COMFORT_LAT_ACCEL == pytest.approx(2.65)


def test_sources_agree_about_ten_percent_above_and_within_physics_cap():
  v = 12.0
  t = blend_curve_target(v, v, True, 2.0, 1.10)
  assert t == pytest.approx(1.10 * v)
  assert t * t / (v * v) * 2.0 <= C.TESLA_COMFORT_LAT_ACCEL + 1e-9
  # close but not equal: leans to the higher one
  t = blend_curve_target(12.0, 12.5, True, 2.0, 1.10)
  # the blend itself leans to the higher speed, but vision (12.0) is the trusted source, so the comfort cap holds the
  # target at 12.0 x sqrt(2.5 / 2.0) = 13.42
  assert 1.10 * 12.0 <= t <= 12.0 * (C.TESLA_COMFORT_LAT_ACCEL / 2.0) ** 0.5 + 1e-9


def test_sources_disagree_strongly_close_to_the_lower_source():
  # Extreme straight-road vs blind-curve disagreement stays conservative and safe
  t = blend_curve_target(80.0, 10.0, 120.0, 2.0, 1.10)
  assert t == pytest.approx(11.0, abs=0.15)
  t = blend_curve_target(10.0, 80.0, 120.0, 2.0, 1.10)
  assert t == pytest.approx(11.0, abs=0.15)


def test_one_source_only():
  assert blend_curve_target(12.0, 0.0, True, 2.0, 1.10) == pytest.approx(13.2)
  assert blend_curve_target(INF, 12.0, False, 2.0, 1.10) == pytest.approx(13.2)
  assert math.isnan(blend_curve_target(INF, 0.0, False, 2.0, 1.10))


def test_physics_cap_engages_when_the_lift_would_exceed_comfort():
  # At default 2.0 m/s^2, the full 0..15 % slider is reachable (2.0 * 1.15^2 = 2.645 <= 2.65 m/s^2)
  assert blend_curve_target(12.0, 12.0, True, 2.0, 1.12) == pytest.approx(12.0 * 1.12)
  assert blend_curve_target(12.0, 12.0, True, 2.0, 1.15) == pytest.approx(12.0 * 1.15)
  assert blend_curve_target(12.0, 12.0, True, 2.0, 1.20) == pytest.approx(12.0 * 1.15)
  # Above default base lateral accel (e.g. 2.5 m/s^2), TESLA_COMFORT_LAT_ACCEL = 2.65 still caps lateral accel
  t = blend_curve_target(12.0, 12.0, True, 2.5, 1.15)
  assert t == pytest.approx(12.0 * math.sqrt(C.TESLA_COMFORT_LAT_ACCEL / 2.5))
  assert 2.5 * (t / 12.0) ** 2 == pytest.approx(C.TESLA_COMFORT_LAT_ACCEL)
  # A lower base lateral accel still binds at 15 % overshoot
  assert blend_curve_target(12.0, 12.0, True, 1.5, 1.20) == pytest.approx(12.0 * 1.15)


def test_never_more_than_fifteen_percent_above_conservative_and_never_below_lower():
  for vv in np.linspace(6.0, 30.0, 13):
    for vm in list(np.linspace(6.0, 30.0, 13)) + [0.0]:
      for d_vis in (40.0, 120.0, 200.0):
        for lift in (1.0, 1.1, 1.15, 1.2):
          for a in (1.0, 1.5, 2.0):
            t = blend_curve_target(float(vv), float(vm), d_vis, a, lift)
            lo = min(vv, vm) if vm > 0 else vv
            assert t <= lo * 1.15 + 1e-9
            assert a * (t / lo) ** 2 <= C.TESLA_COMFORT_LAT_ACCEL + 1e-9
            assert t >= lo - 1e-9


def test_zero_increase_matches_old_conservative_speed_exactly():
  for vv, vm in ((12.0, 12.3), (15.03, 13.75), (5.0, 4.0), (20.0, 10.0), (12.0, 0.0)):
    for d_vis in (40.0, 120.0, 200.0):
      want = min(vv, vm if vm > 0 else vv)
      assert blend_curve_target(vv, vm, d_vis, 2.0, 1.0) == pytest.approx(want, abs=1e-12)


def test_planner_vision_only_lifted_once_and_far_continuation_does_not_undo_it():
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(100.0, 0.02)), target_scale=1.10)
  assert p.v_limit == pytest.approx(10.0 * 1.10, rel=1e-6)
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(230.0, 0.02)), target_scale=1.10)   # bend only seen beyond 200 m
  assert p.v_limit == pytest.approx(10.0 * 1.10, rel=1e-6)


def test_planner_map_only_lifted_once():
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / (12.0) ** 2)])
  assert p.v_limit == pytest.approx(12.0)
  p2 = CurveSpeedPlanner()
  p2.update(25.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / (12.0) ** 2)], target_scale=1.10)
  assert p2.v_limit == pytest.approx(13.2)


def test_planner_later_tighter_bend_beyond_horizon_still_limits():
  # gentle bend near (k 0.005, 20 m/s), tighter bend far beyond 200 m (k 0.02, 10 m/s): the tighter bend still limits
  # and passes cleanly through _blend() (lifted once, rate-limited) rather than bypassing _blend() raw
  def road(x):
    if 60.0 <= x < 150.0:
      return 0.005
    return 0.02 if x >= 215.0 else 0.0
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, road), target_scale=1.10)
  assert p.v_limit == pytest.approx(10.0 * 1.10, rel=1e-6)


def test_increase_setting_is_the_single_lift_not_stacked():
  for percent in (0, 10, 15):
    c = csc(20.0, percent)
    step(c)
    lat = c.csc.effective_lateral_acceleration()
    k = 2.0 / 20.0 ** 2
    base = math.sqrt(lat / k)
    s = 1.0 + percent / 100.0
    want = max(base, min(base * s, math.sqrt(C.TESLA_COMFORT_LAT_ACCEL / k), base * C.BLEND_MAX_OVERSHOOT))
    assert c.map_cap == pytest.approx(c.planner.v_limit)       # logged map target is the lifted target
    assert c.planner.v_limit == pytest.approx(want)            # raised once, at the end


def test_blend_off_restores_the_old_envelope(monkeypatch):
  monkeypatch.setattr(C, "CURVE_BLEND_LIFT", False)
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(100.0, 0.02)), map_points=[(100.0, LAT / (7.0) ** 2)])
  assert p.v_limit == pytest.approx(7.0)   # blend off: conservative map speed, no lift
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(100.0, 0.02)))
  assert p.v_limit == pytest.approx(10.0)


def test_lifted_target_only_makes_braking_gentler_and_never_positive():
  reqs = {}
  for blend in (False, True):
    C.CURVE_BLEND_LIFT = blend
    try:
      p = CurveSpeedPlanner()
      lo = 0.0
      for _ in range(80):
        a = p.update(22.0, DT, LAT, 0.35, vision=vision(22.0, curve_ahead(80.0, 0.02)), map_points=[(100.0, LAT / (10.0) ** 2)])
        assert a <= 0.0
        lo = min(lo, a)
      reqs[blend] = lo
    finally:
      C.CURVE_BLEND_LIFT = True
  assert reqs[False] <= reqs[True] <= 0.0
  assert A is not None and vision_curve_points is not None


def test_map_curve_speed_off_leaves_camera_curves_unlifted():
  from openpilot.common.realtime import DT_MDL
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs, road
  from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick
  from openpilot.selfdrive.controls.tests.test_csc_map_curvature import live
  for map_on in (False, True):
    c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store(map_curve=map_on))
    c._map_tick = Tick(live())
    c.map_scale = 1.10
    c.update(SM(msgs(25.0, 30.0, 0.0, road(100.0, 0.02, 150.0))), 25.0, 30.0, False)
    want = 10.0 * (1.10 if map_on else 1.0)
    assert c.planner.v_limit == pytest.approx(want, rel=1e-6)


def test_continuous_agreement_no_cliff():
  prev = None
  for vm in np.linspace(10.0, 15.0, 501):
    t = blend_curve_target(10.0, float(vm), 100.0, 2.0, 1.10)
    if prev is not None:
      assert abs(t - prev) < 0.02
    prev = t


def test_continuous_distance_no_120m_jump():
  for vv, vm in ((35.0, 30.0), (30.0, 35.0), (12.0, 12.5)):
    prev = None
    for d in np.linspace(40.0, 200.0, 161):
      t = blend_curve_target(vv, vm, float(d), 2.0, 1.15)
      if prev is not None:
        assert abs(t - prev) < 0.02
      prev = t


def test_far_point_noise_margin_prevents_200m_chatter():
  p = CurveSpeedPlanner()
  vals = []
  for i in range(6):
    v_bey = 34.40 if i % 2 == 0 else 34.45
    p.update(35.0, DT, 1.5, 0.35, vision=(np.array([150.0, 210.0]), np.array([34.44, v_bey])), target_scale=1.15)
    vals.append(p.v_limit)
  for a, b in zip(vals, vals[1:]):
    assert abs(b - a) < 0.1


def test_faster_map_point_is_followed_without_no_raise_latch():
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / 12.0 ** 2)], target_scale=1.10)
  v_before = p.v_limit
  for _ in range(20):
    p.update(25.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / 15.0 ** 2)], target_scale=1.10)
  assert p.v_limit > v_before          # the target may rise: no no-raise latch


def test_tight_map_curve_floor_applied_after_increase():
  for pct in (0, 10, 15):
    p = CurveSpeedPlanner()
    p.update(15.0, DT, 1.0, 0.35, vision=None, map_points=[(100.0, LAT / (4.0) ** 2)], target_scale=1.0 + pct / 100.0)
    assert p.v_limit == pytest.approx(C.MAP_SPEED_FLOOR)


def test_target_rate_limit_and_brief_source_dropout_hold():
  p = CurveSpeedPlanner()
  # Both sources present: 10.0 and 10.5
  p.update(20.0, DT, LAT, 0.35, vision=(np.array([80.0]), np.array([10.0])), map_points=[(100.0, LAT / (10.5) ** 2)], target_scale=1.10)
  v1 = p.v_limit
  # Map drops out for 1 tick while vision stays at 10.0: held briefly so target does not step down abruptly
  p.update(20.0, DT, LAT, 0.35, vision=(np.array([79.0]), np.array([10.0])), map_points=None, target_scale=1.10)
  assert abs(p.v_limit - v1) < 0.05
  # Curve clears completely (vision gone and map gap expired): immediate clear, no exit hold
  p.update(20.0, DT, LAT, 0.35, vision=None, map_points=None, target_scale=1.10)
  assert p.v_limit == math.inf


def test_stored_value_above_15_clamped_without_overwriting_disk(tmp_path, monkeypatch):
  from opendbc.car.tesla_ap1 import tesla_tuning as tt
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  f = tmp_path / tt.file_key("CurveTargetSpeedIncrease")
  f.write_text("20\n")
  try:
    tt.reload()
    assert tt.get("CurveTargetSpeedIncrease", 10.0) == pytest.approx(15.0)
    assert f.read_text().strip() == "20"
  finally:
    tt._cache = None


def test_jitter_spike_and_map_step_rate_limited_no_sawtooth():
  # Issue #1: a 1-tick vision jitter dip must not punch through BLEND_RATE_DOWN, and pure-map steps must also slew
  p = CurveSpeedPlanner()
  p.update(15.0, DT, LAT, 0.35, vision=(np.array([60.0]), np.array([14.0])), map_points=[(100.0, LAT / (13.5) ** 2)], target_scale=1.10)
  v0 = p.v_limit
  # Single-tick vision jitter dip to 10.0 m/s
  p.update(15.0, DT, LAT, 0.35, vision=(np.array([60.0]), np.array([10.0])), map_points=[(100.0, LAT / (13.5) ** 2)], target_scale=1.10)
  v1 = p.v_limit
  assert v0 - v1 <= C.BLEND_RATE_DOWN * DT + 1e-6
  # Next tick vision recovers: no sawtooth ratchet downward
  p.update(15.0, DT, LAT, 0.35, vision=(np.array([60.0]), np.array([14.0])), map_points=[(100.0, LAT / (13.5) ** 2)], target_scale=1.10)
  assert p.v_limit >= v1

  # Pure-map downward step is also rate-limited rather than jumping instantaneously in 1 tick
  pm = CurveSpeedPlanner()
  pm.update(18.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / (15.0) ** 2)], target_scale=1.10)
  m0 = pm.v_limit
  pm.update(18.0, DT, LAT, 0.35, vision=None, map_points=[(100.0, LAT / (8.0) ** 2)], target_scale=1.10)
  m1 = pm.v_limit
  assert m0 - m1 <= C.BLEND_RATE_DOWN * DT + 1e-6


def test_d_vis_uses_tightest_curve_node_not_bumper():
  # Issue #2: a gentle bumper node at 0.2 m must not pin d_vis=0.2 m when the actual tight curve is at 170 m
  p_near = CurveSpeedPlanner()
  p_far = CurveSpeedPlanner()
  # Both have a gentle bumper node (v=40 m/s at 0.2 m) and a real curve (v=13 m/s), differing only in curve distance
  p_near.update(20.0, DT, LAT, 0.35, vision=(np.array([0.2, 40.0]), np.array([40.0, 13.0])),
                map_points=[(100.0, LAT / (11.0) ** 2)], target_scale=1.10)
  p_far.update(20.0, DT, LAT, 0.35, vision=(np.array([0.2, 170.0]), np.array([40.0, 13.0])),
               map_points=[(100.0, LAT / (11.0) ** 2)], target_scale=1.10)
  # Near vision (40 m -> w_vis=1.0) trusts vision more than far vision (170 m -> w_vis~0.41)
  assert p_near.v_limit > p_far.v_limit + 0.05


def test_moderate_disagreement_blends_while_blind_curve_stays_safe():
  # Issue #4: moderate 25 % OSM-vs-vision disagreement blends toward vision instead of collapsing to map
  t_mod = blend_curve_target(15.0, 12.0, 50.0, 2.0, 1.10)
  assert t_mod > 12.0 * 1.10 + 0.3
  # Extreme straight-road vs blind-curve disagreement stays conservative
  t_blind = blend_curve_target(80.0, 8.0, 120.0, 2.0, 1.10)
  assert t_blind <= 8.0 * 1.12


def test_beyond_200m_highway_vision_node_rate_limited_and_blended():
  # Issue #5: at highway speed, a tighter vision node past 200 m must not bypass _blend() and jump raw in 1 tick
  p = CurveSpeedPlanner()
  p.update(30.0, DT, LAT, 0.35, vision=(np.array([100.0, 230.0]), np.array([28.0, 28.0])), target_scale=1.10)
  v0 = p.v_limit
  p.update(30.0, DT, LAT, 0.35, vision=(np.array([100.0, 230.0]), np.array([28.0, 18.0])), target_scale=1.10)
  assert v0 - p.v_limit <= C.BLEND_RATE_DOWN * DT + 1e-6
