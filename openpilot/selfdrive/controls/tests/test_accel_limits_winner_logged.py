"""Step 5 (Phase B): stage 2, acceleration limits, extracted into accel_limits.py at today's positions.

The golden replay is the bit-exact proof in closed loop; these tests compare the extracted pieces with the pre-extraction
code (kept below, verbatim, as the reference), check the order of the 2b caps, and check that the step 1 record names a
winner consistent with the limits cruise_limits() returns.
"""
import itertools
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from opendbc.car.tesla_ap1.throttle_gate import apply_cut
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib import accel_limits as al
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.ap1_planning import AP1_CRUISE_GAIN, AP1_CRUISE_J_SCALE
from openpilot.selfdrive.controls.lib.arbitration_record import ACCEL_LIMITS, ACCEL_LIMITS_EXTRA, StageRecord

CP = NS(steerRatio=15.0, wheelbase=2.96)


def old_get_cruise_accel(e2e, v_cruise, v_ego, a_cruise_prev, angle_steers, CP, dt, accel_coast, allow_throttle, profile_limits=None,
                         throttle_cut=None, ap1_shape=False, above_set=False, curve_tracking=False):
  """get_cruise_accel as it was at b5ea2d71 (before step 5), with its constants, minus the above_set zero snap and with the 1.5 m/s^3 above-set lift-off floor."""
  max_accel = ACCEL_MAX if e2e else np.interp(v_ego, [0., 10.0, 25., 40.], [1.6, 1.2, 0.8, 0.6])
  if profile_limits is not None and not e2e:
    max_accel = profile_limits[1]
  if not e2e:
    a_total_max = np.interp(v_ego, [20., 40.], [1.7, 3.2])
    a_y = v_ego ** 2 * angle_steers * CV.DEG_TO_RAD / (CP.steerRatio * CP.wheelbase)
    a_x_allowed = math.sqrt(max(a_total_max ** 2 - a_y ** 2, 0.))
    max_accel = min(max_accel, a_x_allowed)
    if throttle_cut is None:
      throttle_cut = 0.0 if allow_throttle else 1.0
    if throttle_cut > 0.0:
      clipped_accel_coast = max(accel_coast, ACCEL_MIN)
      coast_limit = np.interp(v_ego, [2.5, 5.0], [max_accel, clipped_accel_coast])
      max_accel = apply_cut(max_accel, coast_limit, throttle_cut)
  min_accel = profile_limits[0] if profile_limits is not None and not e2e else -1.2
  if curve_tracking and not e2e:
    min_accel = min(min_accel, -1.2) if above_set else -1.2
  speed_error, j_scale = v_cruise - v_ego, 1.0
  if ap1_shape and not e2e and not (above_set or curve_tracking):
    speed_error, j_scale = AP1_CRUISE_GAIN * speed_error, AP1_CRUISE_J_SCALE
  target_accel = np.clip(speed_error, min_accel, max_accel)
  # above_set no longer snaps a_cruise_prev to 0 (smooth tap-down ramp); while a positive accel is carried above the set
  # speed it lifts off at no less than ABOVE_SET_LIFTOFF_JERK (2.0), same as get_cruise_accel / record_cruise_limits
  j_cruise = np.interp(v_ego, [0., 10.0, 25., 40.], [1.6, 1.2, 0.8, 0.6]) * j_scale
  j_down = max(j_cruise, 2.0) if (above_set and a_cruise_prev > 0.0) else j_cruise
  if curve_tracking:
    j_down = max(j_down, 1.5)
  return float(np.clip(target_accel, a_cruise_prev - j_down * dt, a_cruise_prev + j_cruise * dt)), (min_accel, max_accel)


GRID = list(itertools.product(
  [False, True],                    # e2e
  [0.0, 2.0, 4.0, 12.0, 31.0],      # v_ego
  [0.0, 8.0, -40.0],                # steering angle
  [True, False],                    # allow_throttle
  [None, (-0.875, 1.2), (-3.5, 2.0)],
  [None, 0.0, 0.4, 1.0],            # throttle_cut
))


def test_tables_are_reexported_unchanged():
  assert lp.A_CRUISE_MAX_VALS == [1.6, 1.2, 0.8, 0.6] and lp.A_CRUISE_MAX_BP == [0., 10.0, 25., 40.]
  assert lp.A_CRUISE_MIN == -1.2 and lp.MIN_ALLOW_THROTTLE_SPEED == 2.5
  assert lp._A_TOTAL_MAX_V == [1.7, 3.2] and lp._A_TOTAL_MAX_BP == [20., 40.]
  assert lp.get_max_accel is al.get_max_accel and lp.cruise_limits is al.cruise_limits


@pytest.mark.parametrize("e2e,v,angle,allow,profile,cut", GRID)
def test_cruise_limits_equal_the_old_inline_limits(e2e, v, angle, allow, profile, cut):
  _, old = old_get_cruise_accel(e2e, 20.0, v, 0.0, angle, CP, 0.05, -0.4, allow, profile, cut)
  assert al.cruise_limits(e2e, v, angle, CP, -0.4, allow, profile, cut) == old


@pytest.mark.parametrize("e2e,v,angle,allow,profile,cut", GRID)
@pytest.mark.parametrize("v_cruise,prev,shape,above", [(25.0, 0.3, False, False), (5.0, 0.3, True, True), (12.0, -0.8, True, False)])
def test_get_cruise_accel_is_bit_identical(e2e, v, angle, allow, profile, cut, v_cruise, prev, shape, above):
  new = lp.get_cruise_accel(e2e, v_cruise, v, prev, angle, CP, 0.05, -0.4, allow, profile, cut, ap1_shape=shape, above_set=above)
  old, _ = old_get_cruise_accel(e2e, v_cruise, v, prev, angle, CP, 0.05, -0.4, allow, profile, cut, ap1_shape=shape, above_set=above)
  assert new == old


class Curve:
  def __init__(self, cap):
    self.cap, self.calls = cap, []

  def cap_cruise_accel(self, a, a_prev):
    self.calls.append((a, a_prev))
    return min(a, self.cap)


def test_post_caps_order_curve_then_inhibit():
  curve = Curve(0.5)
  after_curve, out = al.cruise_post_caps(curve, 1.0, 0.2, NS(present=False, radar=False, modelProb=1.0, vRel=0.0, dRel=0.0))
  assert curve.calls == [(1.0, 0.2)] and after_curve == 0.5 and out == 0.5


def test_post_caps_inhibit_sees_the_curve_capped_value():
  from openpilot.selfdrive.controls.lib.radar_priority import RP_MODEL_PROB, inhibit_cruise_accel
  ld = NS(present=True, radar=True, modelProb=RP_MODEL_PROB, vRel=-6.0, dRel=90.0)   # a marked lead closing fast
  assert inhibit_cruise_accel(1.0, ld) == 0.0
  for a in (1.0, 0.3, -0.5):
    after_curve, out = al.cruise_post_caps(Curve(0.5), a, 0.0, ld)
    assert out == inhibit_cruise_accel(min(a, 0.5), ld)


@pytest.mark.parametrize("e2e,v,angle,allow,profile,cut", GRID[::3])
@pytest.mark.parametrize("v_cruise,prev", [(25.0, 0.0), (5.0, 0.0), (12.0, 1.5), (12.3, 0.0)])
def test_record_winner_is_consistent_with_the_limits(e2e, v, angle, allow, profile, cut, v_cruise, prev):
  a_out = lp.get_cruise_accel(e2e, v_cruise, v, prev, angle, CP, 0.05, -0.4, allow, profile, cut)
  rec = StageRecord("accel_limits", ACCEL_LIMITS, ACCEL_LIMITS_EXTRA)
  winner, _ = lp.record_cruise_limits(rec, a_out, e2e, v_cruise, v, prev, angle, CP, 0.05, -0.4, allow, profile, cut)
  lo, hi = al.cruise_limits(e2e, v, angle, CP, -0.4, allow, profile, cut)
  c = rec.contributors
  assert winner in ACCEL_LIMITS
  if winner in ("max_stock", "max_profile", "max_turn", "max_throttle"):
    assert a_out == pytest.approx(hi) and c[winner] == pytest.approx(hi)
  elif winner == "floor":
    assert a_out == pytest.approx(lo) and c["floor"] == lo
  elif winner == "jerk_low":
    assert a_out == pytest.approx(c["jerk_low"])
  elif winner == "jerk_high":
    assert a_out == pytest.approx(c["jerk_high"])
  else:
    assert winner == "speed_error" and a_out == pytest.approx(c["speed_error"])


def test_above_set_liftoff_floor_while_positive_and_normal_jerk_once_not_positive():
  assert lp.ABOVE_SET_LIFTOFF_JERK == 2.0
  dt = 0.05
  for v in (2.0, 12.0, 31.0):
    for shape in (False, True):
      j_cruise = float(np.interp(v, [0., 10.0, 25., 40.], [1.6, 1.2, 0.8, 0.6]))
      j_lift = max(j_cruise, 2.0)
      # above the set, carrying +0.3: one lift-off step of j_lift * dt (the target is well below, v_cruise 1.0)
      a = lp.get_cruise_accel(False, 1.0, v, 0.3, 0.0, CP, dt, -0.4, True, None, None, ap1_shape=shape, above_set=True)
      assert a == pytest.approx(0.3 - j_lift * dt)
      rec = StageRecord("accel_limits", ACCEL_LIMITS, ACCEL_LIMITS_EXTRA)
      lp.record_cruise_limits(rec, a, False, 1.0, v, 0.3, 0.0, CP, dt, -0.4, True, None, None, ap1_shape=shape, above_set=True)
      assert rec.contributors["jerk_low"] == pytest.approx(0.3 - j_lift * dt)
      # above the set, but the carried accel is already <= 0: the normal cruise jerk
      for prev in (0.0, -0.2):
        a = lp.get_cruise_accel(False, 1.0, v, prev, 0.0, CP, dt, -0.4, True, None, None, ap1_shape=shape, above_set=True)
        assert a == pytest.approx(prev - j_cruise * dt)
        rec = StageRecord("accel_limits", ACCEL_LIMITS, ACCEL_LIMITS_EXTRA)
        lp.record_cruise_limits(rec, a, False, 1.0, v, prev, 0.0, CP, dt, -0.4, True, None, None, ap1_shape=shape, above_set=True)
        assert rec.contributors["jerk_low"] == pytest.approx(prev - j_cruise * dt)
      # not above the set: the normal cruise jerk (shaped on AP1), even from a positive carried accel
      j_shaped = j_cruise * (AP1_CRUISE_J_SCALE if shape else 1.0)
      a = lp.get_cruise_accel(False, 1.0, v, 0.3, 0.0, CP, dt, -0.4, True, None, None, ap1_shape=shape, above_set=False)
      assert a == pytest.approx(0.3 - j_shaped * dt)
