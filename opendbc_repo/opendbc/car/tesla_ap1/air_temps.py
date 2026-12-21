"""Legacy Tesla Model S / X air temperatures for the sidebar (display only).

BODY_R1 (0x283, bus 0, about 1 Hz) carries AirTemp_Insd (cabin, byte 5, 0.25 C/bit, 255 = SNA) and AirTemp_Outsd
(outside, byte 7, 0.5 C/bit -40 C, 254 = INIT, 255 = SNA). Every logged AP1 Model S BODY_R1 frame has
AirTemp_Outsd = SNA, while GTW_ESP1 (0x208) GTW_ambientTemperature (byte 1, 0.5 C/bit -40 C) carries the outside air
temperature that regen-aware braking already reads (carState.bogpilot.ap1AmbientTempC). So the outdoor reading is
AirTemp_Outsd when the car sends it, otherwise GTW_ambientTemperature.

Nothing here feeds controls, the planner or safety.
"""
from __future__ import annotations

import math

BODY_R1 = 0x283
GTW_ESP1 = 0x208


def cabin_air_temp_c(body_r1: bytes | None) -> float:
  """Cabin air temperature (C) from a BODY_R1 frame, or NaN when missing, short or SNA."""
  if body_r1 is None or len(body_r1) < 8:
    return float("nan")
  raw = body_r1[5]
  if raw == 255:
    return float("nan")
  return raw * 0.25


def body_outside_temp_c(body_r1: bytes | None) -> float:
  """Outside air temperature (C) from BODY_R1 AirTemp_Outsd, or NaN when missing, short, INIT or SNA."""
  if body_r1 is None or len(body_r1) < 8:
    return float("nan")
  raw = body_r1[7]
  if raw >= 254:
    return float("nan")
  return raw * 0.5 - 40.0


def ambient_temp_c(gtw_esp1: bytes | None) -> float:
  """Outside air temperature (C) from GTW_ESP1 GTW_ambientTemperature (byte 1; the Model X sends 4 bytes), or NaN."""
  if gtw_esp1 is None or len(gtw_esp1) < 2:
    return float("nan")
  raw = gtw_esp1[1]
  if raw == 255:
    return float("nan")
  return raw * 0.5 - 40.0


def outdoor_air_temp_c(body_r1: bytes | None, gtw_esp1: bytes | None) -> float:
  outside = body_outside_temp_c(body_r1)
  return outside if math.isfinite(outside) else ambient_temp_c(gtw_esp1)


class AirTempTracker:
  """Keeps the latest BODY_R1 and GTW_ESP1 frames seen on the chassis bus (bus 0) from card's CAN packets."""

  def __init__(self, bus: int = 0):
    self.bus = bus
    self.body_r1: bytes | None = None
    self.gtw_esp1: bytes | None = None

  def update(self, can_packets) -> None:
    """can_packets: card's can_list, [(nanos, [(address, dat, src), ...]), ...]."""
    try:
      for _, frames in can_packets:
        for address, dat, src in frames:
          if src != self.bus:
            continue
          if address == BODY_R1:
            self.body_r1 = bytes(dat)
          elif address == GTW_ESP1:
            self.gtw_esp1 = bytes(dat)
    except Exception:
      pass   # display only: never disturb car state

  def fill(self, CS) -> None:
    """Write carState.bogpilot.cabinAirTempC / outdoorAirTempC (NaN when unavailable). Never raises."""
    try:
      bp = CS.bogpilot
      bp.cabinAirTempC = self.cabin_c()
      bp.outdoorAirTempC = self.outdoor_c()
    except Exception:
      pass

  def cabin_c(self) -> float:
    return cabin_air_temp_c(self.body_r1)

  def outdoor_c(self) -> float:
    return outdoor_air_temp_c(self.body_r1, self.gtw_esp1)
