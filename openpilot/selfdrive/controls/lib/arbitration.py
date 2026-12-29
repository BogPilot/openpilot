"""Stage 3 of the longitudinal control layering: one lowest-wins arbitration stage.

LongitudinalPlanner._arbitrate runs it:
  1. candidates, in CANDIDATE_ORDER:
     - mpc (after radar-priority cap)
     - settle (StoppedGateSettle, when < 0; AP1/AP2 under AP1StoppedLeadGate)
     - cruise (after stage 2 caps)
     - e2e (experimental only)
     - curve (whenever a_curve is not None)
     - regen (AP1/AP2 merged LeadRegenController a_regen, when not None)
     - lead_cap (AdaptiveAccelLead positive accel ceiling, when active)
  2. the min: plain_min() over all candidates (lowest wins; first of equal values wins).
  3. StopHold on should_stop (any() of the candidates' stop flags); never changes accel.
  4. ordered add-only transform: comfort_regen (Pre-AP only; AP1/AP2 use the regen candidate).
  5. clip to [ACCEL_MIN, ACCEL_MAX].
"""
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource

CANDIDATE_ORDER = ("mpc", "settle", "cruise", "e2e", "curve", "regen", "lead_cap")
TRANSFORMS = ("comfort_regen",)


def build_candidates(a_mpc, mpc_source, stop_mpc, a_cruise, stop_cruise, experimental, a_e2e, stop_e2e, a_curve,
                     a_regen=None, a_lead_cap=None, a_settle=None, stop_settle=False):
  """(accel, source, should_stop) tuples in CANDIDATE_ORDER."""
  candidates = [(a_mpc, mpc_source, stop_mpc)]
  if a_settle is not None:
    candidates.append((a_settle, mpc_source, stop_settle))
  candidates.append((a_cruise, LongitudinalPlanSource.cruise, stop_cruise))
  if experimental:
    candidates.append((a_e2e, LongitudinalPlanSource.e2e, stop_e2e))
  if a_curve is not None:
    candidates.append((a_curve, LongitudinalPlanSource.cruise, False))
  if a_regen is not None:
    candidates.append((a_regen, mpc_source, False))
  if a_lead_cap is not None:
    candidates.append((a_lead_cap, None, False))
  return candidates


def plain_min(candidates):
  """Lowest-wins min() over the candidate list; the first of equal values wins. Returns (accel, source).

  A ceiling candidate (source is None, e.g. lead_accel_cap) lowers accel while preserving the underlying
  plan source of the lowest sourced candidate.
  """
  a, source, _ = min(candidates, key=lambda c: c[0])
  if source is None:
    sourced = [c for c in candidates if c[1] is not None]
    if sourced:
      _, source, _ = min(sourced, key=lambda c: c[0])
  return a, source


def stop_requested(candidates):
  """should_stop before StopHold: any candidate asks to stop."""
  return any(should_stop for _, _, should_stop in candidates)
