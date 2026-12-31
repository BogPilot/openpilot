"""Increase Curve Target Speed (Tesla Tuning CurveTargetSpeedIncrease, 0..15 %, shipped 0 %).

Map (mapd v2) curve points are raised by this percentage AFTER the one lateral limit (min(learned, Curve Speed Lateral Cap)),
so the cap cannot silently undo it. Vision points, mapd's own value (its trigger distance), the curve braking limits and the
jerks are untouched, and the curve request can still only add braking. Synthetic, no mapd.
"""
import math

import numpy as np
import pytest

from openpilot.common.realtime import DT_MDL
from opendbc.car.tesla_ap1 import tesla_tuning as tt
from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib import curve_speed_planner as P
from openpilot.selfdrive.controls.lib.bogpilot_csc import CRUISING_SPEED
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs
from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick
from openpilot.selfdrive.controls.tests.test_csc_map_curvature import live

G = 9.80665


def csc(raw, percent):
  c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store())
  c._map_tick = Tick(live(), [(100.0, 2.0 / raw ** 2)])
  c.map_scale = P.curve_target_speed_scale(percent)
  return c


def step(c, v_ego=25.0, v_cruise=30.0):
  return c.update(SM(msgs(v_ego, v_cruise)), v_ego, v_cruise, False)


def test_tesla_tuning_row():
  r = tt.BY_KEY["CurveTargetSpeedIncrease"]
  assert (r.shipped, r.lo, r.hi, r.step, r.decimals, r.unit) == (0.0, 0.0, 15.0, 1.0, 0, "%")
  assert r.group == tt.GROUP_CURVE and set(r.cars) == set(tt.ALL)
  keys = [k.key for k in tt.ROWS]
  assert keys.index("CurveTargetSpeedIncrease") == keys.index("CurveMaxLatAccel") + 1   # right below the lateral cap
  assert r.what.isascii()


def test_shipped_constant_is_zero_percent():
  assert P.CURVE_TARGET_SPEED_INCREASE == pytest.approx(0.0)
  assert P.curve_target_speed_scale() == pytest.approx(1.0)


@pytest.mark.parametrize("percent,scale", [(0, 1.0), (10, 1.10), (15, 1.15), (20, 1.15), (-5, 1.0), (35, 1.15), (12.5, 1.125)])
def test_scale_0_10_15_and_clamp(percent, scale):
  assert P.curve_target_speed_scale(percent) == pytest.approx(scale)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), None, "x"])
def test_scale_bad_input_is_no_increase(bad):
  assert P.curve_target_speed_scale(bad) == 1.0


@pytest.mark.parametrize("percent", [0, 10, 15])
def test_map_point_raised_after_the_lateral_limit(percent):
  c = csc(20.0, percent)
  step(c)
  lat = c.csc.effective_lateral_acceleration()
  s = 1.0 + percent / 100.0
  # curve blend on: the map point enters unraised; the increase is the one lift at the end of the blend
  k = 2.0 / 20.0 ** 2
  base = math.sqrt(lat / k)   # curvature converted once with the one lateral limit
  want = max(base, min(base * s, math.sqrt(P.TESLA_COMFORT_LAT_ACCEL / k), base * P.BLEND_MAX_OVERSHOOT))
  assert c.planner.v_limit == pytest.approx(want)
  assert c.planner.map_speed == pytest.approx(c.planner.v_limit)   # logged map target is the lifted target


@pytest.mark.parametrize("lat", [2.0, 3.37, 1.5, 1.0])
def test_lateral_cap_and_learned_limit_do_not_clamp_the_increase_away(lat):
  # The map path curvature is converted once with a_lat = min(learned, CurveMaxLatAccel); the increase is applied on top.
  for percent in (0, 10, 15):
    p = P.CurveSpeedPlanner()
    k = 2.0 / 20.0 ** 2
    p.update(25.0, DT_MDL, lat, 0.35, vision=None, map_points=[(100.0, k)], target_scale=P.curve_target_speed_scale(percent))
    base = math.sqrt(lat / k)
    lift = P.curve_target_speed_scale(percent)
    want = max(base, min(base * lift, math.sqrt(P.TESLA_COMFORT_LAT_ACCEL / k), base * P.BLEND_MAX_OVERSHOOT))
    assert p.v_limit == pytest.approx(want, rel=1e-6)


def test_lateral_accel_grows_with_the_square_of_the_increase():
  k = 2.0 / 20.0 ** 2                      # a curve mapd reports at 20 m/s with its 2.0 m/s^2
  for percent, ratio in ((0, 1.0), (10, 1.21), (15, 1.3225)):
    v = 20.0 * P.curve_target_speed_scale(percent)
    assert v * v * k == pytest.approx(2.0 * ratio)
    assert v * v * k / G == pytest.approx(2.0 * ratio / G)   # 0.20 g, 0.25 g, 0.27 g


def test_cruising_speed_floor_still_applies():
  for pct in (0, 10, 15):
    c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store())
    c.map_scale = P.curve_target_speed_scale(pct)
    c._map_tick = Tick(live(), [(60.0, 2.0 / 4.0 ** 2)])
    step(c)
    assert c.planner.v_limit == pytest.approx(CRUISING_SPEED)
    assert c.map_cap >= CRUISING_SPEED


def test_vision_points_are_not_raised():
  n = 33
  t = np.linspace(0.0, 10.0, n)
  x, v, yaw = 25.0 * t, np.full(n, 25.0), np.full(n, 0.12)
  d0, vc0 = P.vision_curve_points(x, v, yaw, t, 2.0)
  a = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store())
  for percent in (0, 10, 15):
    a.map_scale = P.curve_target_speed_scale(percent)
    d, vc = P.vision_curve_points(x, v, yaw, t, 2.0)
    assert np.array_equal(d, d0) and np.array_equal(vc, vc0)


def test_higher_map_target_never_brakes_harder_and_braking_limits_are_unchanged():
  # Non-urgent approach: stays within normal CurveMaxDecel (-1.2) and never triggers urgent braking
  reqs_normal = {}
  for percent in (0, 10, 15):
    c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store())
    c._map_tick = Tick(live(), [(250.0, 2.0 / 15.0 ** 2)])
    c.map_scale = P.curve_target_speed_scale(percent)
    lo = 0.0
    for _ in range(40):
      step(c, v_ego=25.0, v_cruise=30.0)
      if c.a_curve is not None:
        lo = min(lo, c.a_curve)
        assert c.a_curve >= P.A_MIN - 1e-9
        assert not c.planner.urgent
    reqs_normal[percent] = lo
  assert reqs_normal[0] <= reqs_normal[10] <= reqs_normal[15] <= 0.0

  # Urgent late-curve approach: respects A_URGENT_MIN (-2.5) and higher curve target still never brakes harder
  reqs_urgent = {}
  for percent in (0, 10, 15):
    c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store())
    c._map_tick = Tick(live(), [(50.0, 2.0 / 12.0 ** 2), (55.0, 2.0 / 12.0 ** 2)])
    c.map_scale = P.curve_target_speed_scale(percent)
    lo = 0.0
    for _ in range(40):
      step(c, v_ego=25.0, v_cruise=30.0)
      if c.a_curve is not None:
        lo = min(lo, c.a_curve)
        assert c.a_curve >= P.A_FRICTION_CAP - 1e-9
    reqs_urgent[percent] = lo
  assert reqs_urgent[0] <= reqs_urgent[10] <= reqs_urgent[15] <= 0.0
  assert reqs_urgent[0] < P.A_MIN
  assert P.A_MIN == pytest.approx(-1.2) and P.A_START_FLAT == pytest.approx(0.35)

def test_curve_off_or_map_off_unchanged_by_the_increase():
  for vals in ({"map_curve": False}, {"csc": False}):   # a saved MapdV2 = 0 no longer turns map curves off
    for percent in (0, 15):
      c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store(**vals))
      c.map_scale = P.curve_target_speed_scale(percent)
      c._map_tick = Tick(live(), [(100.0, 2.0 / 12.0 ** 2)])
      assert step(c) == pytest.approx(30.0) and c.map_cap == 0.0


def test_help_entry_plain_ascii():
  from openpilot.selfdrive.ui.bogpilot.tesla_start_values import tuning_help
  title, what, when, note, default, rng = tuning_help("CurveTargetSpeedIncrease")
  assert title == "Increase Curve Target Speed" and default == "0 %" and rng == "0 % to 15 %"
  for s in (title, what, when, note):
    assert s.isascii() and "?" not in s
  assert "21 %" in note and "15 %" in note and "Map Curve Speed" in note   # 20 % can be capped, so 44 % is no longer promised
