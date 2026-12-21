"""Stage 3 of the longitudinal control layering: one arbitration stage with a fixed internal order (Phase B, step 6).

LongitudinalPlanner._arbitrate runs it, at the place the inline code had, in today's order and with today's math:

  1. candidates, in this list order (also the tie order of the plain min): mpc (after the radar-priority cap), cruise
     (after the stage 2 caps), e2e (experimental only), curve (only when a_curve < 0)
  2. the min: CurveArbiter on cars with CSC (comfort slew on cruise and on curve above the bypass; mpc, e2e and a curve
     request at or below the bypass are brake class and never slewed), else the plain min()
  3. StopHold on should_stop (any() of the candidates' stop flags, released only after the hold time); never changes accel
  4. the ordered add-only transforms, each on the previous output: lead_accel_cap, regen stop shape, comfort regen
  5. the clip to [ACCEL_MIN, ACCEL_MAX] (stays the last line of LongitudinalPlanner.update)

Force stop and forceDecel are not candidates: they act through v_cruise, hence through the cruise candidate (comfort
class) until Phase C step 9. Comfort regen and the stop shape are transforms with their own state, not candidates.
"""
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource

CANDIDATE_ORDER = ("mpc", "cruise", "e2e", "curve")          # list order of the plain min (first of equal values wins)
ARBITER_ORDER = ("mpc", "cruise", "e2e", "curve")            # names handed to CurveArbiter, same order
BRAKE_CLASS = ("mpc", "e2e")                                 # never slewed; curve too when its comfort value <= BYPASS_ACCEL
COMFORT_CLASS = ("cruise",)                                  # slewed; curve too above the bypass
TRANSFORMS = ("lead_accel_cap", "shape_stop", "comfort_regen")   # add-only, in this order, after StopHold


def build_candidates(a_mpc, mpc_source, stop_mpc, a_cruise, stop_cruise, experimental, a_e2e, stop_e2e, a_curve):
  """(accel, source, should_stop) tuples in CANDIDATE_ORDER; e2e only when experimental, curve only when a_curve < 0."""
  candidates = [(a_mpc, mpc_source, stop_mpc),
                (a_cruise, LongitudinalPlanSource.cruise, stop_cruise)]
  if experimental:
    candidates.append((a_e2e, LongitudinalPlanSource.e2e, stop_e2e))
  if a_curve < 0.0:
    # Curve speed planner: an extra min() candidate, so it can only add braking.
    candidates.append((a_curve, LongitudinalPlanSource.cruise, False))
  return candidates


def build_named(a_mpc, a_cruise, experimental, a_e2e, a_curve):
  """The same candidates as (name, accel) for CurveArbiter."""
  named = [("mpc", a_mpc), ("cruise", a_cruise)]
  if experimental:
    named.append(("e2e", a_e2e))
  if a_curve < 0.0:
    named.append(("curve", a_curve))
  return named


def plain_min(candidates):
  """Cars without CSC: min() over the candidate list; the first of equal values wins. Returns (accel, source)."""
  a, source, _ = min(candidates, key=lambda c: c[0])
  return a, source


def arbiter_source(winner, mpc_source):
  """Plan source after CurveArbiter: mpc keeps the MPC's own source, e2e is e2e, everything else is cruise."""
  return {"mpc": mpc_source, "e2e": LongitudinalPlanSource.e2e}.get(winner, LongitudinalPlanSource.cruise)


def stop_requested(candidates):
  """should_stop before StopHold: any candidate asks to stop."""
  return any(should_stop for _, _, should_stop in candidates)
