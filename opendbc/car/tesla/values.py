from __future__ import annotations

from enum import IntFlag

from opendbc.car.lateral import AngleSteeringLimitsVM


class CarControllerParams:
  ANGLE_LIMITS: AngleSteeringLimitsVM = AngleSteeringLimitsVM(
    360,  # deg
    MAX_ANGLE_RATE=5,  # deg/20ms frame
  )
  STEER_STEP = 2
  ACCEL_MAX = 2.0
  ACCEL_MIN = -3.48
  JERK_LIMIT_MAX = 4.9
  JERK_LIMIT_MIN = -4.9


class TeslaSafetyFlags(IntFlag):
  LONG_CONTROL = 1
  DAS_STEERING_3_BIT_DEPRECATED = 2

from openpilot.selfdrive.car.tesla.values import CAR  # noqa: E402,F401
