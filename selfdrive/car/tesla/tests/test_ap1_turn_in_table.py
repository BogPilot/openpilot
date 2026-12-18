"""Turn-in (away from centre) host rate table: values, and that the limiter still stays under the panda and the lateral-jerk step."""
import numpy as np
import pytest

from openpilot.selfdrive.car.tesla import lateral_limits as LL
from openpilot.selfdrive.car.tesla.actuator_plan import apply_std_steer_angle_limits
from openpilot.selfdrive.car.tesla.values import CarControllerParams as P

SPEEDS = [0.5 * i for i in range(0, 91)]  # 0..45 m/s


def test_turn_in_table_values():
  assert list(P.ANGLE_RATE_LIMIT_UP.speed_bp) == [0., 5., 10., 15., 20.]
  assert list(P.ANGLE_RATE_LIMIT_UP.angle_v) == [10., 3.0, 1.9, 0.9, 0.6]
  assert list(P.ANGLE_RATE_LIMIT_DOWN.speed_bp) == [0., 5., 15.]
  assert list(P.ANGLE_RATE_LIMIT_DOWN.angle_v) == [10., 7.0, 0.8]


def test_turn_in_step_is_min_of_table_panda_and_jerk_and_never_above_panda():
  start = 5.0
  for v in SPEEDS:
    out = apply_std_steer_angle_limits(start + 1e3, start, v, P)
    step = abs(out - start)
    tbl = float(np.interp(v, P.ANGLE_RATE_LIMIT_UP.speed_bp, P.ANGLE_RATE_LIMIT_UP.angle_v))
    assert step == pytest.approx(min(tbl, LL.panda_rate_ceiling(v, True), LL.max_jerk_angle_step_deg(v)), abs=1e-6), v
    assert step <= LL.panda_rate_ceiling(v, True) + 1e-9, v
    assert step <= LL.max_jerk_angle_step_deg(v) + 1e-9, v


def test_turn_in_faster_than_before_between_10_and_34_mph_and_unchanged_unwind():
  for v in (7.5, 10.0, 12.5, 15.0, 20.0):
    out = apply_std_steer_angle_limits(5.0 + 1e3, 5.0, v, P)
    old = min(float(np.interp(v, [0., 5., 15.], [10., 1.6, .3])), LL.panda_rate_ceiling(v, True), LL.max_jerk_angle_step_deg(v))
    assert out - 5.0 > old
  for v in SPEEDS:
    out = apply_std_steer_angle_limits(5.0 - 1e3, 5.0, v, P)
    dn = float(np.interp(v, [0., 5., 15.], [10., 7.0, 0.8]))
    assert 5.0 - out == pytest.approx(min(dn, LL.panda_rate_ceiling(v, False), LL.max_jerk_angle_step_deg(v)), abs=1e-6)
