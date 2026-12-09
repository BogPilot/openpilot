"""Stage 2 of the longitudinal control layering: acceleration limits (control-layering Phase B, step 5).

Three pieces, each at the position it had before the extraction (no reordering, same math):

2a cruise_limits()     a_min = the profile floor (or A_CRUISE_MIN); a_max = min(stock or profile max, turn limit a_x_allowed,
                       throttle cut). Called inside get_cruise_accel, before the gain, the above_set cut and the jerk clip.
2b cruise_post_caps()  the CSC curve ceiling and rise limit (stateful; rises from the previous FINAL output), then the
                       radar-priority cruise inhibit. Called by the planner right after get_cruise_accel; the result is
                       stored as the planner's a_cruise (next tick's a_cruise_prev).
2c lead_accel_cap      positive accel cap near a lead (add-only), after arbitration (LongitudinalPlanner._apply_lead_accel_cap).

MaxDesiredAcceleration stays in LongControl (a downstream limit, not moved). The tables below were moved here unchanged
from longitudinal_planner.py, which imports them back under the same names.
"""
import math

import numpy as np

from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from opendbc.car.tesla_ap1.throttle_gate import apply_cut
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib.radar_priority import inhibit_cruise_accel

A_CRUISE_MAX_VALS = [1.6, 1.2, 0.8, 0.6]
A_CRUISE_MAX_BP = [0., 10.0, 25., 40.]
A_CRUISE_MIN = -1.2
MIN_ALLOW_THROTTLE_SPEED = 2.5

# Lookup table for turns
_A_TOTAL_MAX_V = [1.7, 3.2]
_A_TOTAL_MAX_BP = [20., 40.]


def get_max_accel(v_ego):
  return np.interp(v_ego, A_CRUISE_MAX_BP, A_CRUISE_MAX_VALS)


def cruise_limits(e2e, v_ego, angle_steers, CP, accel_coast, allow_throttle, profile_limits=None, throttle_cut=None):
  """2a: (min_accel, max_accel) of the cruise law. e2e (experimental): stock ACCEL_MAX, the stock floor, no turn or throttle cut."""
  max_accel = ACCEL_MAX if e2e else get_max_accel(v_ego)

  if profile_limits is not None and not e2e:
    max_accel = profile_limits[1]

  if not e2e:
    a_total_max = np.interp(v_ego, _A_TOTAL_MAX_BP, _A_TOTAL_MAX_V)
    a_y = v_ego ** 2 * angle_steers * CV.DEG_TO_RAD / (CP.steerRatio * CP.wheelbase)
    a_x_allowed = math.sqrt(max(a_total_max ** 2 - a_y ** 2, 0.))
    max_accel = min(max_accel, a_x_allowed)
    # throttle_cut: AP1 0..1 fraction (tesla_ap1/throttle_gate.py); None keeps the stock 0/1 allow_throttle cut.
    if throttle_cut is None:
      throttle_cut = 0.0 if allow_throttle else 1.0
    if throttle_cut > 0.0:
      clipped_accel_coast = max(accel_coast, ACCEL_MIN)
      coast_limit = np.interp(v_ego, [MIN_ALLOW_THROTTLE_SPEED, MIN_ALLOW_THROTTLE_SPEED*2], [max_accel, clipped_accel_coast])
      max_accel = apply_cut(max_accel, coast_limit, throttle_cut)

  min_accel = profile_limits[0] if profile_limits is not None and not e2e else A_CRUISE_MIN
  return min_accel, max_accel


def cruise_post_caps(curve_speed, a_cruise, a_prev, lead_one):
  """2b: the curve ceiling (stateful), then the radar-priority inhibit. Returns (after the curve cap, after the inhibit)."""
  # Curve ahead: positive cruise accel may not exceed what keeps every curve point reachable, and rises gently from the
  # previous plan output (braking untouched).
  a_cruise_curve = curve_speed.cap_cruise_accel(a_cruise, a_prev)
  # Radar priority lead closing fast inside 100 m: no positive cruise accel (a lower cruise candidate only removes acceleration).
  return a_cruise_curve, inhibit_cruise_accel(a_cruise_curve, lead_one)
