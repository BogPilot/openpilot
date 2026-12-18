from __future__ import annotations

from openpilot.selfdrive.controls.lib.vehicle_model import VehicleModel, dyn_ss_sol, create_dyn_state_matrices


def calc_slip_factor(vm_or_cp) -> float:
  if hasattr(vm_or_cp, "cF") and hasattr(vm_or_cp, "aF"):
    m, aF, aR, cF, cR, L = vm_or_cp.m, vm_or_cp.aF, vm_or_cp.aR, vm_or_cp.cF, vm_or_cp.cR, vm_or_cp.l
    return float(m * (cF * aF - cR * aR) / (L ** 2 * cF * cR))
  mass = getattr(vm_or_cp, "mass", 1.0) or 1.0
  aF = vm_or_cp.centerToFront
  aR = vm_or_cp.wheelbase - aF
  cF = getattr(vm_or_cp, "tireStiffnessFront", 0.0)
  cR = getattr(vm_or_cp, "tireStiffnessRear", 0.0)
  return float(mass * (cF * aF - cR * aR) / (vm_or_cp.wheelbase ** 2 * cF * cR))


__all__ = ["VehicleModel", "calc_slip_factor", "dyn_ss_sol", "create_dyn_state_matrices"]
