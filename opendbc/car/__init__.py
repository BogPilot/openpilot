"""BogPilot 0.9.7 compatibility shim for tests ported from 0.11.2 (opendbc.car)."""
from enum import Enum


class Bus(str, Enum):
  pt = "pt"
  cam = "cam"
  radar = "radar"
  chassis = "chassis"
