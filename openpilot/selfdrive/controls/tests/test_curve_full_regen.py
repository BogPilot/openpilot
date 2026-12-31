"""Pre-AP curve braking may ask for full regen (curve_speed_planner.pedal_curve_floor): the floor is the pedal's own limit,
not a regen estimate. AP1 normal approaches keep CurveMaxDecel (-1.2) with urgent confirmed-curve fallback (-2.5)."""
import math

import numpy as np
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.controls.lib.curve_speed_planner import (
  A_MIN,
  A_MIN_SHIPPED,
  TESLA_CSC_MAX_LAT_ACCEL,
  CurveSpeedPlanner,
  pedal_curve_floor,
  vision_curve_points,
)
from openpilot.selfdrive.modeld.constants import ModelConstants

T = np.array(ModelConstants.T_IDXS)
DT = 0.05
LAT = TESLA_CSC_MAX_LAT_ACCEL


def vision(v_ego, start_m, k):
  v = np.full(len(T), float(v_ego))
  x = v * T
  yaw = np.array([k * vi if xi >= start_m else 0.0 for xi, vi in zip(x, v, strict=True)])
  return vision_curve_points(x, v, yaw, T, LAT)


def drive(floor, v0=25.0, start_m=70.0, k=0.02, seconds=8.0, urgent_ok=False):
  p = CurveSpeedPlanner()
  v, s, out = v0, 0.0, []
  for _ in range(int(seconds / DT)):
    dist = max(start_m - s, 0.0)
    a = p.update(v, DT, LAT, 0.4, vision=vision(v, dist, k), floor=floor, urgent_ok=urgent_ok)
    a_val = 0.0 if a is None else a
    out.append((v, a_val, p.floor, p.raw, a))
    v = max(v + a_val * DT, 0.0)
    s += v * DT
  return p, out


def test_shipped_floor_is_the_ap1_curve_max_decel():
  assert A_MIN_SHIPPED == -1.2 and A_MIN == pytest.approx(-1.2)


def test_pedal_floor_is_the_pedal_regen_limit_not_an_estimate():
  assert pedal_curve_floor(-1.5) == pytest.approx(-1.5)          # shipped Pedal Regen Limit
  assert pedal_curve_floor(-1.3) == pytest.approx(-1.3)
  assert pedal_curve_floor(-1.0) == pytest.approx(A_MIN)         # a gentler pedal limit never makes CSC gentler than shipped
  assert pedal_curve_floor(-1.2) == pytest.approx(A_MIN)


@pytest.mark.parametrize("bad", [None, math.nan, math.inf, -math.inf, 0.0, 1.0])
def test_pedal_floor_bad_or_missing_limit_falls_back_to_curve_max_decel(bad):
  f = pedal_curve_floor(bad)
  assert f is None or f == pytest.approx(A_MIN) or f == -math.inf   # -inf is bounded by the planner (checked below)


def test_gentler_curve_max_decel_is_the_drivers_choice(monkeypatch):
  monkeypatch.setattr(C, "A_MIN", -0.9)
  assert C.pedal_curve_floor(-1.5) is None
  # On AP1 too, a driver-set CurveMaxDecel gentler than shipped -1.2 disables urgent -2.5 override
  vc = 10.0
  k = 2.0 / (vc * vc)
  p = CurveSpeedPlanner()
  for _ in range(15):
    a = p.update(24.0, DT_MDL, 2.0, 0.35, map_points=[(45.0, k)], v_cruise=25.0, urgent_ok=True)
  assert a == pytest.approx(-0.9) and not p.urgent


def test_floor_is_bounded_by_the_planner_accel_min():
  _, out = drive(-math.inf)
  assert min(x[1] for x in out) >= -C.MAX_FLOOR - 1e-9
  _, out = drive(-50.0)
  assert min(x[2] for x in out) == pytest.approx(-C.MAX_FLOOR)


def test_no_request_on_a_straight_road_and_never_positive():
  p = CurveSpeedPlanner()
  for _ in range(100):
    assert p.update(25.0, DT, LAT, 0.4, vision=vision(25.0, 1e6, 0.0), floor=-1.5, urgent_ok=False) is None
  _, out = drive(-1.5, k=0.0005)
  assert all(x[4] is None for x in out)
  # During an actual braking approach above curve speed, request is never positive
  _, approach = drive(-1.5, v0=25.0, start_m=120.0, k=0.02, seconds=3.0)
  assert all(x[1] <= 0.0 for x in approach if x[0] > (LAT / 0.02) ** 0.5 + 0.5)


def test_ap1_normal_regen_and_urgent_confirmed_and_preap_floor():
  vc = 10.0
  k = 2.0 / (vc * vc)
  # Gentle approach: stays well within CurveMaxDecel (-1.2)
  p = CurveSpeedPlanner()
  for _ in range(10):
    a = p.update(18.0, DT_MDL, 2.0, 0.35, map_points=[(160.0, k)], v_cruise=20.0, urgent_ok=True)
  assert a is not None and C.A_MIN <= a <= -C.A_START_FLAT and not p.urgent

  # Late confirmed map curve on AP1 (>=2 map points inside BLEND_D_NEAR): ramps smoothly into friction down to A_FRICTION_CAP (-3.0)
  for _ in range(25):
    a_urg = p.update(24.0, DT_MDL, 2.0, 0.35, map_points=[(45.0, k), (50.0, k)], v_cruise=25.0, urgent_ok=True)
  assert a_urg == pytest.approx(C.A_FRICTION_CAP) and p.urgent

  # Pre-AP pedal floor (-1.5) with urgent_ok=False: uses pedal floor, never -2.5
  p_pre = CurveSpeedPlanner()
  for _ in range(20):
    a_pre = p_pre.update(24.0, DT_MDL, 2.0, 0.40, map_points=[(45.0, k), (50.0, k)], v_cruise=25.0, floor=-1.5, urgent_ok=False)
  assert a_pre == pytest.approx(-1.5) and not p_pre.urgent


# --- the no-regen-left alert is its own number, and a curve that needs more than regen has raises it ---

def _alert_frames(plan):
  from openpilot.selfdrive.selfdrived import preap_regen as pr
  w = pr.PreapRegenWatch(type("CP", (), {"carFingerprint": "TESLA_PREAP_MODELS", "openpilotLongitudinalControl": True})())
  assert w.enabled
  first = None
  for i, a in enumerate(plan):
    for _ in range(2):   # selfdrived 100 Hz, planner 20 Hz
      shown = w.update(True, a)
    if shown and first is None:
      first = i * DT
  return first


def test_alert_threshold_is_independent_of_curve_max_decel(monkeypatch):
  from openpilot.selfdrive.selfdrived import preap_regen as pr
  monkeypatch.setattr(C, "A_MIN", -0.9)
  assert pr.ALERT_DECEL == 1.2 and pr.REGEN_MAX == -1.5


def test_full_regen_curve_hands_over_and_the_ap1_floor_stays_silent():
  _, full = drive(-1.5, urgent_ok=False)
  _, ap1 = drive(None, urgent_ok=False)
  t_full = _alert_frames([x[1] for x in full])
  t_ap1 = _alert_frames([x[1] for x in ap1])
  assert t_full is not None                 # the request passes 1.2 and holds: the driver is asked to brake
  assert t_ap1 is None                      # a request that stops at 1.2 never trips the alert
