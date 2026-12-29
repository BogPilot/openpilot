"""Stage 3 of the longitudinal control layering: one lowest-wins arbitration stage.

LongitudinalPlanner._arbitrate runs it:
  1. candidates, in CANDIDATE_ORDER: mpc (after radar-priority cap), cruise (after stage 2 caps),
     e2e (experimental only), curve (whenever a_curve is not None).
  2. the min: plain_min() over all candidates (lowest wins; first of equal values wins).
  3. StopHold on should_stop (any() of the candidates' stop flags); never changes accel.
  4. ordered add-only transforms: lead_accel_cap, regen stop shape, comfort regen.
  5. clip to [ACCEL_MIN, ACCEL_MAX].
"""
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource

CANDIDATE_ORDER = ("mpc", "cruise", "e2e", "curve")
TRANSFORMS = ("lead_accel_cap", "shape_stop", "comfort_regen")


def build_candidates(a_mpc, mpc_source, stop_mpc, a_cruise, stop_cruise, experimental, a_e2e, stop_e2e, a_curve):
  """(accel, source, should_stop) tuples in CANDIDATE_ORDER; e2e only when experimental, curve when a_curve is not None."""
  candidates = [(a_mpc, mpc_source, stop_mpc),
                (a_cruise, LongitudinalPlanSource.cruise, stop_cruise)]
  if experimental:
    candidates.append((a_e2e, LongitudinalPlanSource.e2e, stop_e2e))
  if a_curve is not None:
    candidates.append((a_curve, LongitudinalPlanSource.cruise, False))
  return candidates


def plain_min(candidates):
  """Lowest-wins min() over the candidate list; the first of equal values wins. Returns (accel, source)."""
  a, source, _ = min(candidates, key=lambda c: c[0])
  return a, source


def stop_requested(candidates):
  """should_stop before StopHold: any candidate asks to stop."""
  return any(should_stop for _, _, should_stop in candidates)
