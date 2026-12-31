"""AP1 lead-braking early-regen onset invariants (anchored to 19ab7acc)."""
from __future__ import annotations

import pytest

from openpilot.selfdrive.controls.tests import golden_replay_harness as grh


def _has_native_acados() -> bool:
  from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.c_generated_code.acados_ocp_solver_pyx import (
    AcadosOcpSolverCython,
  )
  return hasattr(AcadosOcpSolverCython, "reset")


def _onset_time(rec: dict, threshold: float, after_s: float = 3.0) -> float | None:
  a = rec["plan"]["aTarget"]
  start_idx = int(round(after_s / 0.05))
  for i in range(start_idx, len(a)):
    if a[i] <= threshold:
      return round(i * 0.05, 4)
  return None


def _run_or_load_golden(name: str) -> dict:
  if _has_native_acados():
    sc = grh._scenarios()[name]
    return grh.run_scenario(sc)
  return grh.load_golden(name)


# Baseline onset times anchored at 19ab7acc (Dec 30 early-regen push):
# - lead_brake_minus3:             aTarget <= -0.25 at 3.50 s, <= -0.50 at 3.75 s
# - lead_brake_minus3_ap1_profile: aTarget <= -0.25 at 3.50 s, <= -0.50 at 3.75 s
# - lead_two_braking:              aTarget <= -0.25 at 3.00 s, <= -0.50 at 4.35 s
@pytest.mark.parametrize("name,max_onset_quarter_s,max_onset_half_s", [
  ("lead_brake_minus3", 3.50, 3.75),
  ("lead_brake_minus3_ap1_profile", 3.50, 3.75),
  ("lead_two_braking", 3.00, 4.35),
])
def test_ap1_lead_braking_early_regen_onset_not_regressed(name: str, max_onset_quarter_s: float, max_onset_half_s: float):
  """The three AP1 lead-braking scenarios pushed at 19ab7acc must keep their
  early-regen onset (no later than at 19ab7acc)."""
  rec = _run_or_load_golden(name)
  onset_quarter_s = _onset_time(rec, -0.25, after_s=3.0)
  onset_half_s = _onset_time(rec, -0.50, after_s=3.0)
  assert onset_quarter_s is not None and onset_quarter_s <= max_onset_quarter_s + 1e-6, (
    f"{name}: early-regen onset (aTarget<=-0.25) regressed to {onset_quarter_s}s (max allowed {max_onset_quarter_s}s)"
  )
  assert onset_half_s is not None and onset_half_s <= max_onset_half_s + 1e-6, (
    f"{name}: regen ramp (aTarget<=-0.50) regressed to {onset_half_s}s (max allowed {max_onset_half_s}s)"
  )
