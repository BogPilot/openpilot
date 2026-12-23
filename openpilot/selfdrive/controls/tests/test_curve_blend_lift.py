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
from openpilot.system.bogpilot.osm.mapd_v2 import map_curve_cap

INF = math.inf


def test_switch_and_comfort_constant():
  assert C.CURVE_BLEND_LIFT is True
  assert C.TESLA_COMFORT_LAT_ACCEL == pytest.approx(2.5)


def test_sources_agree_about_ten_percent_above_and_within_physics_cap():
  v = 12.0
  t = blend_curve_target(v, v, True, 2.0, 1.10)
  assert t == pytest.approx(1.10 * v)
  assert t * t / (v * v) * 2.0 <= C.TESLA_COMFORT_LAT_ACCEL + 1e-9
  # close but not equal: leans to the higher one
  t = blend_curve_target(12.0, 12.5, True, 2.0, 1.10)
  # the blend itself leans to the higher speed, but vision (12.0) is the trusted source, so the comfort cap holds the
  # target at 12.0 x sqrt(2.5 / 2.0) = 13.42
  assert 1.10 * 12.0 <= t <= 12.0 * (2.5 / 2.0) ** 0.5 + 1e-9


def test_sources_disagree_strongly_close_to_the_lower_source():
  t = blend_curve_target(20.0, 10.0, True, 2.0, 1.10)
  assert t == pytest.approx(11.0, abs=0.01)  # smooth Gaussian agreement: within 0.01 m/s of lower source lifted once
  t = blend_curve_target(10.0, 20.0, False, 2.0, 1.10)
  assert t == pytest.approx(11.0, abs=0.01)


def test_one_source_only():
  assert blend_curve_target(12.0, 0.0, True, 2.0, 1.10) == pytest.approx(13.2)
  assert blend_curve_target(INF, 12.0, False, 2.0, 1.10) == pytest.approx(13.2)
  assert math.isnan(blend_curve_target(INF, 0.0, False, 2.0, 1.10))


def test_physics_cap_engages_when_the_lift_would_exceed_comfort():
  # 20 % lift on a 2.0 m/s^2 base would be 2.88 m/s^2: capped at sqrt(2.5 / 2.0) = 1.118 x
  t = blend_curve_target(12.0, 12.0, True, 2.0, 1.20)
  assert t == pytest.approx(12.0 * math.sqrt(2.5 / 2.0))
  assert 2.0 * (t / 12.0) ** 2 == pytest.approx(2.5)
  # a lower base lateral accel leaves more room for the comfort cap, but 15 % over the source still binds: 13.8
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
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(100.0, 0.02)))
  assert p.v_limit == pytest.approx(10.0 * 1.10, rel=1e-6)
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(230.0, 0.02)))   # bend only seen beyond 200 m
  assert p.v_limit == pytest.approx(10.0 * 1.10, rel=1e-6)


def test_planner_map_only_lifted_once():
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=None, map_speed=12.0, map_speed_raw=12.0)
  assert p.v_limit == pytest.approx(13.2)


def test_planner_later_tighter_bend_beyond_horizon_still_limits():
  # gentle bend near (k 0.005, 20 m/s), tighter bend far beyond 200 m (k 0.02, 10 m/s): the tighter one is not lifted away
  def road(x):
    if 60.0 <= x < 150.0:
      return 0.005
    return 0.02 if x >= 215.0 else 0.0
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, road))
  assert p.v_limit == pytest.approx(10.0, rel=1e-6)


def test_increase_setting_is_the_single_lift_not_stacked():
  for percent in (0, 10, 15):
    c = csc(20.0, percent)
    step(c)
    lat = c.csc.effective_lateral_acceleration()
    base = map_curve_cap(20.0, lat)
    s = min(1.0 + percent / 100.0, math.sqrt(C.TESLA_COMFORT_LAT_ACCEL / lat))
    assert c.map_cap == pytest.approx(base)                    # not raised before the blend
    assert c.planner.v_limit == pytest.approx(base * s)        # raised once, at the end


def test_blend_off_restores_the_old_envelope(monkeypatch):
  monkeypatch.setattr(C, "CURVE_BLEND_LIFT", False)
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=vision(25.0, curve_ahead(100.0, 0.02)), map_speed=7.0 * 1.1, map_speed_raw=7.0)
  assert p.v_limit == pytest.approx(7.7)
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
        a = p.update(22.0, DT, LAT, 0.35, vision=vision(22.0, curve_ahead(80.0, 0.02)), map_speed=10.0, map_speed_raw=10.0)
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
  from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data
  for map_on in (False, True):
    c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store(map_curve=map_on))
    c._map_tick = Tick(MapdV2Data(True, 25.0, 0, 0, 0.0))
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


def test_hard_accel_hold_does_not_drop_target():
  p = CurveSpeedPlanner()
  p.update(25.0, DT, LAT, 0.35, vision=None, map_speed=12.0, map_speed_raw=12.0, target_scale=1.10)
  v_before = p.v_limit
  p.map_point.hold = [12.0, 80.0]
  p.update(25.0, DT, LAT, 0.35, vision=None, map_speed=15.0, map_speed_raw=15.0, target_scale=1.10)
  assert p.v_limit == pytest.approx(v_before)


def test_tight_map_curve_floor_applied_after_increase():
  for pct in (0, 10, 15):
    p = CurveSpeedPlanner()
    cap = map_curve_cap(4.0, 1.0)
    p.update(15.0, DT, 1.0, 0.35, vision=None, map_speed=cap, map_speed_raw=4.0, target_scale=1.0 + pct / 100.0)
    assert p.v_limit == pytest.approx(C.MAP_SPEED_FLOOR)


def test_target_rate_limit_and_brief_source_dropout_hold():
  p = CurveSpeedPlanner()
  # Both sources present: 10.0 and 10.5
  p.update(20.0, DT, LAT, 0.35, vision=(np.array([80.0]), np.array([10.0])), map_speed=10.5, map_speed_raw=10.5, target_scale=1.10)
  v1 = p.v_limit
  # Map drops out for 1 tick while vision stays at 10.0: held briefly so target does not step down abruptly
  p.update(20.0, DT, LAT, 0.35, vision=(np.array([79.0]), np.array([10.0])), map_speed=0.0, map_speed_raw=0.0, target_scale=1.10)
  assert abs(p.v_limit - v1) < 0.05
  # Curve clears completely (vision gone and map gap expired): immediate clear, no exit hold
  p.map_point.reset()
  p.update(20.0, DT, LAT, 0.35, vision=None, map_speed=0.0, map_speed_raw=0.0, target_scale=1.10)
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
