from __future__ import annotations

from opendbc.car import structs, scale_rot_inertia, scale_tire_stiffness, STD_CARGO_KG


def get_safety_CP() -> structs.CarParams:
  """Stock Model Y CarParams matching 0.11.2 opendbc/safety/tests/test_tesla.py."""
  ret = structs.CarParams()
  ret.carFingerprint = "TESLA_MODEL_Y"
  ret.carName = "tesla"
  ret.brand = "tesla"
  ret.mass = 1899.0 + STD_CARGO_KG
  ret.wheelbase = 2.890
  ret.centerToFront = ret.wheelbase * 0.5
  ret.steerRatio = 12.0
  ret.tireStiffnessFactor = 1.0
  ret.rotationalInertia = scale_rot_inertia(ret.mass, ret.wheelbase)
  ret.tireStiffnessFront, ret.tireStiffnessRear = scale_tire_stiffness(
    ret.mass, ret.wheelbase, ret.centerToFront, ret.tireStiffnessFactor
  )
  return ret
