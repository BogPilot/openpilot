from __future__ import annotations

from dataclasses import dataclass

from openpilot.selfdrive.car.vin import VIN_UNKNOWN, VIN_RE, get_vin, is_valid_vin


@dataclass(frozen=True)
class Vin:
  vin: str

  @property
  def wmi(self) -> str:
    return self.vin[:3]

  @property
  def vds(self) -> str:
    return self.vin[3:9]

  @property
  def vis(self) -> str:
    return self.vin[9:17]


__all__ = ["VIN_UNKNOWN", "VIN_RE", "Vin", "get_vin", "is_valid_vin"]
