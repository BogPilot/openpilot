"""Lead-aware acceleration cap for the legacy Teslas (AP1 Model S/X, AP2 / AP2.5 Model S/X, Pre-AP Model S).

Credit: NAP / sunnypilot Tesla Pre-AP "Adaptive Accel Limits" (MIT). The follow-limit table (ACCEL_PREAP_FOLLOW) and the
blend ratio (1.2x to 1.5x of the safe obstacle distance) are NAP's values, unchanged, listed here for review.

Why: the stock-style accel profile limits only the cruise-speed path; once a lead is close the car can still be handed a
large positive request by the cruise path while the lead path settles, which gives gas, overshoot, regen, gas. With the
toggle on, the final planner accel is capped by a speed table, blended in by how close the lead is, so the car stops
lunging at a slower lead. It only ever lowers a POSITIVE request. Braking is never touched.

On by default (AdaptiveAccelLead = 1; legacy Teslas get it once, bogpilot_ap1_profile.py). Off (AdaptiveAccelLead = 0) the
planner never calls this module: zero behaviour change.

Pull-away relaxation: when a lead pulls away from a stop, the cap held the launch to the 0.3 m/s^2 table floor, and around
10-12 mph the Human-Like Following time springs back to the personality value, which makes the cap read the gap as close again
and clamp accel to about 0.9 m/s^2 while the lead is still faster and speeding up. While the lead is confirmed to be pulling
away (faster than the car and not slowing down, for PULL_AWAY_CONFIRM_S), the cap is relaxed toward the normal ceiling and its
follow limit is raised to at least LAUNCH_FLOOR. Full cap strength returns on the first tick the lead stops pulling away.
"""
from __future__ import annotations

import math

import numpy as np

# NAP ACCEL_PREAP_BP / ACCEL_PREAP_FOLLOW (opendbc/car/tesla/preap/constants.py). m/s, m/s^2.
FOLLOW_BP = (0.0, 1.3, 7.5, 15.0, 25.0, 30.0, 40.0)
FOLLOW_ACCEL = (0.3, 0.6, 0.9, 0.8, 0.7, 0.5, 0.45)
# Cap strength is 1 at or below FULL_RATIO and 0 at or above NONE_RATIO, linear between (NAP: 1 - (r - 1.2) / 0.3).
FULL_RATIO = 1.2
NONE_RATIO = 1.5
# Same constants as longitudinal_mpc_lib.long_mpc (a test pins them to the MPC's).
COMFORT_BRAKE = 2.5
STOP_DISTANCE = 6.0

# Pull-away relaxation.
PULL_AWAY_SPEED_MARGIN = 0.3   # m/s: the lead must be faster than the car by more than this (about 0.7 mph)
PULL_AWAY_MIN_LEAD_ACCEL = 0.0  # m/s^2: the lead must not be slowing down (aLeadK)
PULL_AWAY_CONFIRM_S = 0.3      # s: the pull-away must hold this long before the cap relaxes (6 planner ticks)
PULL_AWAY_RAMP_S = 0.5         # s: relaxation fades in over this long, so accel does not step up
LAUNCH_FLOOR = 0.8             # m/s^2: follow limit floor while relaxed (table floor is 0.3)


def follow_limit(v_ego: float) -> float:
  return float(np.interp(v_ego, FOLLOW_BP, FOLLOW_ACCEL))


def cap_strength(v_ego: float, lead_distance: float, lead_speed: float, t_follow: float) -> float:
  """0..1: how much of the follow limit applies. Obstacle-equivalent distance over the safe obstacle distance."""
  obstacle = lead_distance + max(lead_speed, 0.0) ** 2 / (2 * COMFORT_BRAKE)
  safe = v_ego ** 2 / (2 * COMFORT_BRAKE) + t_follow * v_ego + STOP_DISTANCE
  ratio = obstacle / max(safe, 1.0)
  return float(np.clip(1.0 - (ratio - FULL_RATIO) / (NONE_RATIO - FULL_RATIO), 0.0, 1.0))


class PullAwayRelax:
  """Tracks whether the lead is pulling away. relax is 0..1: 0 = full cap, 1 = fully relaxed.

  Entry needs the pull-away condition for PULL_AWAY_CONFIRM_S without a break; exit is immediate on the first tick the
  condition fails (lead not faster, lead slowing, lead lost, or bad input). While relaxed, t_follow_for_cap never rises
  above the lowest following time seen since the pull-away began, so the Human-Like Following spring-back cannot re-clamp."""

  def __init__(self, dt: float = 0.05):
    self.dt = float(dt)
    self.reset()

  def reset(self) -> None:
    self.held_s = 0.0
    self.relax = 0.0
    self.t_follow_floor: float | None = None

  @staticmethod
  def pulling_away(present: bool, v_ego: float, v_lead: float, a_lead: float) -> bool:
    vals = (v_ego, v_lead, a_lead)
    if not present or not all(math.isfinite(v) for v in vals):
      return False
    return v_lead > v_ego + PULL_AWAY_SPEED_MARGIN and a_lead >= PULL_AWAY_MIN_LEAD_ACCEL

  def update(self, present: bool, v_ego: float, v_lead: float, a_lead: float, t_follow: float) -> float:
    if not self.pulling_away(present, v_ego, v_lead, a_lead):
      self.reset()
      return 0.0
    self.held_s += self.dt
    if math.isfinite(t_follow):
      self.t_follow_floor = t_follow if self.t_follow_floor is None else min(self.t_follow_floor, t_follow)
    if self.held_s + 1e-9 >= PULL_AWAY_CONFIRM_S:
      self.relax = min(1.0, self.relax + self.dt / PULL_AWAY_RAMP_S)
    return self.relax

  def t_follow_for_cap(self, t_follow: float) -> float:
    if self.relax > 0.0 and self.t_follow_floor is not None:
      return min(t_follow, self.t_follow_floor)
    return t_follow


def lead_accel_cap(accel_max: float, v_ego: float, lead_distance: float, lead_speed: float, t_follow: float,
                   relax: float = 0.0) -> float | None:
  """The positive accel ceiling for this step, or None when the lead is far enough that nothing is capped.

  accel_max is the ceiling that would otherwise apply (blend start); the result is never above it."""
  values = (accel_max, v_ego, lead_distance, lead_speed, t_follow)
  if not all(math.isfinite(v) for v in values):
    return None   # bad input: leave the plan alone
  strength = cap_strength(v_ego, lead_distance, lead_speed, t_follow)
  limit = follow_limit(v_ego)
  if relax > 0.0 and math.isfinite(relax):
    # Relaxed: less of the follow limit applies, and the follow limit itself is at least the launch floor.
    strength *= 1.0 - min(relax, 1.0)
    limit = max(limit, LAUNCH_FLOOR)
  if strength <= 0.0:
    return None
  blended = accel_max * (1.0 - strength) + limit * strength
  return float(min(accel_max, blended))
