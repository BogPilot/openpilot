"""The car's own GPS from chassis CAN, for the map position cross-check (openpilot/system/bogpilot/car_gps_check.py).

0x3D8 MCU_locationStatus (about 1 Hz on AP1 Model S and X): latitude and longitude (1e-6 deg) and the MCU's own accuracy
estimate (0.2 m steps, 0 = not reported). 0x2F8 UI_gpsVehicleSpeed (1 Hz, already read for the dashboard speed limit):
GPS heading and speed, and UI_gpsNmeaMIA (the MCU lost its GPS feed). Both are frequency 0 (OPTIONAL): a car without them
never trips canValid, and the values below just stay "no frame".

Decoded only when a new 0x3D8 frame has arrived; card sends the result as bogpilotCarGps (not logged). Nothing in
carstate, card, controls or the panda acts on it: map position only.
"""
from __future__ import annotations

import math

from openpilot.common.conversions import Conversions as CV
from openpilot.selfdrive.car.tesla.speed_limit import frame_fresh, last_frame_nanos

MSG = "MCU_locationStatus"
SPEED_MSG = "UI_gpsVehicleSpeed"
SPEED_MAX_AGE_S = 2.0      # 0x2F8 comes every second; older heading / speed is not used to move the position


class CarGps:
  def __init__(self):
    self.frame_nanos = 0          # parser time of the 0x3D8 frame the values come from; 0 = none yet
    self.latitude = 0.0
    self.longitude = 0.0
    self.accuracy = 0.0
    self.heading = math.nan
    self.speed = math.nan

  def update(self, cp) -> bool:
    """Call every step with the chassis parser (a dictionary lookup unless a new frame arrived). True on a new frame."""
    ts = last_frame_nanos(cp, MSG)
    if not ts or ts == self.frame_nanos:
      return False
    m = cp.vl[MSG]
    self.frame_nanos = int(ts)
    self.latitude = float(m["MCU_latitude"])
    self.longitude = float(m["MCU_longitude"])
    self.accuracy = float(m["MCU_gpsAccuracy"])
    g = cp.vl.get(SPEED_MSG, {})
    if frame_fresh(cp, SPEED_MSG, SPEED_MAX_AGE_S) and not int(g.get("UI_gpsNmeaMIA", 1)):
      self.heading = float(g["UI_gpsVehicleHeading"])
      self.speed = float(g["UI_gpsVehicleSpeed"]) * CV.KPH_TO_MS
    else:
      self.heading = self.speed = math.nan
    return True

  def fill(self, msg) -> None:
    """Fill a custom.BogPilotCarGps builder."""
    msg.frameNanos = self.frame_nanos
    msg.latitude = self.latitude
    msg.longitude = self.longitude
    msg.accuracy = self.accuracy
    msg.heading = self.heading
    msg.speed = self.speed
