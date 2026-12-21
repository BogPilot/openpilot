"""Stage 1 of the longitudinal control layering: the speed target (control-layering Phase B, step 3).

Two phases, in today's order (the planner calls them at the same places as before the extraction):

  phase 1, speed set (LongitudinalPlanner._speed_set):
    driver_set   carState.vCruise, capped at V_CRUISE_MAX (km/h), converted to m/s
    force_decel  controlsState.forceDecel zeroes it
    slc          the speed controller (set / speed limit / tap latch, phase3_speed_control.py) may replace it; stateful,
                 and it must keep seeing the forceDecel-zeroed value
    tap_latch    (inside the speed controller)
    force_decel  zeroes it again, so forceDecel wins over a stalk set
    above_set    legacy Teslas only: the set speed is below v_ego (taken here, before CSC and force stop)

  CSC (Ap1CurveSpeed.update) stays a call in the planner between the phases and receives v_set.

  phase 2, force-stop target (LongitudinalPlanner._force_stop_target):
    force_stop   the force-stop arbiter may lower the target (needs the conditional experimental mode state, which needs
                 the follow time, so it cannot run in phase 1)

Precedence: v_set = min(driver set / speed limit / tap latch, 0 if forceDecel); v_control = min(v_set, force-stop target).
v_set feeds limits(), CSC, above_set and the display; v_control feeds get_cruise_accel. No behavior change: the helpers below
are the same expressions the planner used inline.
"""
from typing import NamedTuple

SPEED_TARGET_CONTRIBUTORS = ("driver_set", "force_decel", "slc", "tap_latch", "force_stop")


class SpeedSet(NamedTuple):
  v_cruise_kph: float   # min(carState.vCruise, V_CRUISE_MAX), km/h (the driver set speed before anything else)
  v_sc: float           # m/s, the speed controller's output (before the second forceDecel zero)
  v_set: float          # m/s, after the second forceDecel zero: what limits(), CSC and above_set see
  above_set: bool       # legacy Teslas: v_set < v_ego


def force_decel_zero(v_cruise, force_decel):
  """forceDecel (driver monitoring no response, soft disable) zeroes the target."""
  if force_decel:
    return 0.0
  return v_cruise


def is_above_set(legacy, v_set, v_ego):
  """Legacy Teslas (AP1, AP1_X, PREAP): the car is above the set speed. Every other car: False."""
  return legacy and v_set < v_ego
