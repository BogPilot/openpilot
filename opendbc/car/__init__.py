from __future__ import annotations

from openpilot.common.numpy_fast import clip
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.car import (
  STD_CARGO_KG,
  VehicleDynamicsParams,
  create_button_events,
  dbc_dict,
  gen_empty_fingerprint,
  scale_rot_inertia,
  scale_tire_stiffness,
)
from opendbc.car import structs

ACCELERATION_DUE_TO_GRAVITY = 9.81


def rate_limit(new_value: float, last_value: float, dw_step: float, up_step: float) -> float:
  return float(clip(new_value, last_value + dw_step, last_value + up_step))


def scale_tire_stiffness_per_mass(wheelbase: float, center_to_front: float, tire_stiffness_factor: float) -> tuple[float, float]:
  cf, cr = scale_tire_stiffness(1.0, wheelbase, center_to_front, tire_stiffness_factor)
  return cf, cr


from enum import StrEnum, auto


class Bus(StrEnum):
  pt = auto()
  cam = auto()
  radar = auto()
  adas = auto()
  alt = auto()
  body = auto()
  chassis = auto()
  loopback = auto()
  main = auto()
  party = auto()
  ap_party = auto()
