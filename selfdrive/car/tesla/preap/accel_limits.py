"""Pre-AP accel envelope helpers (NAP-style personality profiles).

Credit: NAP-style.
"""
from __future__ import annotations

import numpy as np

from openpilot.selfdrive.car.tesla.preap.vdas_constants import (
  ACCEL_PREAP_BP, ACCEL_PREAP_PROFILES, REGEN_MAX,
)


def get_preap_accel_limits(current_speed: float, personality: int = 1) -> tuple[float, float]:
  profile = ACCEL_PREAP_PROFILES.get(int(personality), ACCEL_PREAP_PROFILES[1])
  a_max = float(np.interp(current_speed, ACCEL_PREAP_BP, profile))
  return float(REGEN_MAX), a_max


def cap_preap_accel_request(accel_request: float, current_speed: float, personality: int = 1) -> float:
  """Highest positive accel the pedal is asked for after the engage ramp: the same personality envelope as the ramp, at the
  current speed. LongControl alone allows the generic 2.0 m/s^2, and the panda cannot bound accel on the pedal (it only caps
  the raw pedal command). Braking requests pass unchanged."""
  _, a_max = get_preap_accel_limits(current_speed, personality)
  return min(float(accel_request), a_max)
