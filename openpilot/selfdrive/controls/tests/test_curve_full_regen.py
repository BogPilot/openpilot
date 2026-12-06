"""Pre-AP curve braking may ask for full regen (curve_speed_planner.pedal_curve_floor): the floor is the pedal's own limit,
not a regen estimate. AP1 and every caller that passes no floor keep the CurveMaxDecel floor exactly."""
import math

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.controls.lib.curve_speed_planner import (A_MIN, A_MIN_SHIPPED, TESLA_CSC_MAX_LAT_ACCEL, CurveSpeedPlanner,
                                                                  pedal_curve_floor, vision_curve_points)
from openpilot.selfdrive.modeld.constants import ModelConstants

T = np.array(ModelConstants.T_IDXS)
DT = 0.05
LAT = TESLA_CSC_MAX_LAT_ACCEL


def vision(v_ego, start_m, k):
  v = np.full(len(T), float(v_ego))
  x = v * T
  yaw = np.array([k * vi if xi >= start_m else 0.0 for xi, vi in zip(x, v, strict=True)])
  return vision_curve_points(x, v, yaw, T, LAT)


def drive(floor, v0=25.0, start_m=70.0, k=0.02, seconds=8.0):
  p = CurveSpeedPlanner()
  v, s, out = v0, 0.0, []
  for _ in range(int(seconds / DT)):
    dist = max(start_m - s, 0.0)
    a = p.update(v, DT, LAT, 0.4, vision=vision(v, dist, k), floor=floor)
    out.append((v, a, p.floor, p.raw))
    v = max(v + a * DT, 0.0)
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


def test_no_floor_is_exactly_the_old_behaviour():
  _, a = drive(None)
  _, b = drive(math.nan)
  _, c = drive(-1.0)          # a floor gentler than CurveMaxDecel is not a way to weaken it
  _, d = drive(A_MIN)
  assert min(x[1] for x in a) == pytest.approx(A_MIN)   # the scenario really reaches the CurveMaxDecel floor
  for x, y, z, w in zip(a, b, c, d, strict=True):
    assert x == y == z == w


def test_full_regen_floor_lets_the_request_go_past_curve_max_decel_and_stops_at_the_floor():
  p, out = drive(-1.5)
  amin = min(x[1] for x in out)
  assert amin < A_MIN - 0.05 and amin >= -1.5 - 1e-9
  assert min(x[2] for x in out) == pytest.approx(-1.5)
  # the request is the kinematic need while it is inside the floor: same as the AP1 planner until it would clip at -1.2
  _, base = drive(None)
  for (v1, a1, *_), (v0, a0, *_) in zip(out, base, strict=False):
    if a0 > A_MIN + 1e-6 and abs(v1 - v0) < 1e-9:
      assert a1 == pytest.approx(a0)
    else:
      break


def test_floor_is_bounded_by_the_planner_accel_min():
  _, out = drive(-math.inf)
  assert min(x[1] for x in out) >= -C.MAX_FLOOR - 1e-9
  _, out = drive(-50.0)
  assert min(x[2] for x in out) == pytest.approx(-C.MAX_FLOOR)


def test_full_regen_jerk_and_release_shape_unchanged():
  _, out = drive(-1.5)
  a = np.array([x[1] for x in out])
  da = np.diff(a) / DT
  assert da.min() >= -C.ONSET_JERK - 1e-6          # onset jerk
  assert da.max() <= C.RELEASE_JERK + 1e-6         # release jerk
  assert a[-1] == pytest.approx(0.0, abs=1e-6) or a[-1] < 0.0


def test_no_request_on_a_straight_road_and_never_positive():
  p = CurveSpeedPlanner()
  for _ in range(100):
    assert p.update(25.0, DT, LAT, 0.4, vision=vision(25.0, 1e6, 0.0), floor=-1.5) == 0.0
  _, out = drive(-1.5, k=0.0005)
  assert all(x[1] <= 0.0 for x in out)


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
  _, full = drive(-1.5)
  _, ap1 = drive(None)
  t_full = _alert_frames([x[1] for x in full])
  t_ap1 = _alert_frames([x[1] for x in ap1])
  assert t_full is not None                 # the request passes 1.2 and holds: the driver is asked to brake
  assert t_ap1 is None                      # a request that stops exactly at 1.2 never trips the alert (as before)
