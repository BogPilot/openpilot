"""AP1 host: the first ANGLE frame of a steering session goes out at the measured wheel (the panda rate reference while
openpilot is not steering); later frames are rate limited from the last command as before."""
from collections import deque

import pytest

from openpilot.selfdrive.car.tesla import lateral_limits as LL
from openpilot.selfdrive.car.tesla.actuator_plan import apply_std_steer_angle_limits, build_actuator_plan
from openpilot.selfdrive.car.tesla.tests.test_preap_carstate_controller import _params_dir  # noqa: F401  (autouse: temp params dir, fake clock)
from openpilot.selfdrive.car.tesla.values import CarControllerParams


def _plan(req, meas, last, v, start, **k):
  args = dict(chassis_das_only=True, epas_error="EAC_ERROR_IDLE", eac_fault=False, hands_on_level=0, eac_status="EAC_ACTIVE",
              v_ego_raw=v, angle_session_start=start)
  args.update(k)
  return build_actuator_plan(0, True, False, True, True, False, meas, req, last, v, 0.0, 0, deque(), False, **args)


@pytest.mark.parametrize("v", [5.0, 15.0, 25.0, 35.0])
def test_first_frame_is_the_measured_wheel(v):
  plan = _plan(req=12.0, meas=4.3, last=2.0, v=v, start=True)
  assert plan.steer.enabled
  assert plan.steer.angle_deg == pytest.approx(4.3)
  assert plan.apply_angle_last == pytest.approx(4.3)


def test_later_frames_step_from_the_last_command():
  v = 25.0
  plan = _plan(req=12.0, meas=4.3, last=2.0, v=v, start=False)
  expected = apply_std_steer_angle_limits(12.0, 2.0, v, CarControllerParams)
  assert 2.0 < expected <= 2.0 + LL.max_jerk_angle_step_deg(v) + 1e-9
  assert plan.steer.angle_deg == pytest.approx(expected)


def test_first_frame_keeps_the_lateral_accel_bound():
  v = 30.0
  bound = LL.limit_lat_accel_angle(200.0, v)
  assert bound < 200.0
  plan = _plan(req=0.0, meas=200.0, last=200.0, v=v, start=True)
  assert plan.steer.angle_deg == pytest.approx(bound)


def test_measured_hold_session_also_starts_at_the_wheel():
  plan = _plan(req=12.0, meas=-3.1, last=0.0, v=20.0, start=True, soft_start=True)
  assert plan.steer.enabled
  assert plan.steer.angle_deg == pytest.approx(-3.1)


def test_no_angle_frame_means_no_session_start_effect():
  # hands at or above 2: NONE at the wheel, as before (the flag only changes ANGLE frames)
  plan = _plan(req=12.0, meas=6.0, last=0.0, v=20.0, start=True, hands_on_level=2)
  assert not plan.steer.enabled
  assert plan.steer.angle_deg == pytest.approx(6.0)
