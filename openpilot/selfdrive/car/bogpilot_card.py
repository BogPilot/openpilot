"""BogPilot: card's bogpilotCarState publisher (367e1fe bogpilot_card.py / card.py state_publish).

0.11.2 carries the BogPilot car-state fields on carState.bogpilot (opendbc BogPilotCarState). The
onroad UI and the BogPilot planner read them from bogpilotCarState as 367e1fe did, so card mirrors the
shared fields here. isParked is gearShifter == park (bogpilot_card.py:281). AP1-only extras
(@21 and up in BogPilotCarState) stay on carState.bogpilot.
"""
from __future__ import annotations

import math

from opendbc.car.tesla_ap1.car_gps import CarGps
from openpilot.cereal import custom, messaging
from openpilot.system.bogpilot import car_gps_check as cgc

# field names shared by custom.BogPilotCarStateMsg and car.CarState.BogPilotCarState
MIRRORED_FIELDS = (
  "accelPressed", "alwaysOnLateralAllowed", "alwaysOnLateralEnabled", "brakeLights", "dashboardSpeedLimit",
  "decelPressed", "distancePressed", "distanceLongPressed", "distanceVeryLongPressed", "ecoGear", "forceCoast",
  "pauseLateral", "pauseLongitudinal", "sportGear", "trafficModeEnabled", "resumePressed", "spdCtrlLvr",
  "ap1AmbientTempC", "ap1MotorTorqueNm", "ap1MotorRpm", "ap1BrakePedalState",
  "ap1FrontMotorTorqueNm", "ap1FrontMotorRpm", "ap1DriveLayout", "ap1PerfRear", "ap1RearRpmPerMs", "ap1FrontRpmPerMs",
  "ap1RpmPerMsMeasured",
)


def bogpilot_car_state(CS):
  fpcs = custom.BogPilotCarStateMsg.new_message()
  bp = CS.bogpilot
  for name in MIRRORED_FIELDS:
    setattr(fpcs, name, getattr(bp, name))
  fpcs.isParked = str(CS.gearShifter) == "park" or bool(bp.isParked)
  return fpcs


def bogpilot_car_gps_msg(car_state, last_sent: int, valid: bool):
  """(bogpilotCarGps or None, frame time sent) from carstate's CarGps (opendbc tesla_ap1/car_gps.py): one message per new
  0x3D8 frame, none on a car without it. Map position cross-check only."""
  car_gps = getattr(car_state, "car_gps", None)
  if not isinstance(car_gps, CarGps) or not car_gps.frame_nanos or car_gps.frame_nanos == last_sent:
    return None, last_sent
  msg = messaging.new_message("bogpilotCarGps")
  msg.valid = bool(valid)
  car_gps.fill(msg.bogpilotCarGps)
  return msg, car_gps.frame_nanos


class CarGpsLive:
  """bogpilotCarState.carGpsOk: the map position feed's own car GPS test (car_gps_check.CarGpsCheck.fresh: a frame
  within 2 s, a believable position and accuracy, a fresh speed and heading, not frozen while moving), run in card on
  carstate's CarGps so the onroad no-GPS icon can count the car's fix without a subscription of its own. Fed once per
  new 0x3D8 frame; False on a car without the frame, or when SUBSTITUTE_CAR_GPS is off (the map then never uses it)."""

  def __init__(self):
    self.check = cgc.CarGpsCheck()

  def update(self, car_state, now_nanos: int) -> bool:
    car_gps = getattr(car_state, "car_gps", None)
    if not isinstance(car_gps, CarGps) or not car_gps.frame_nanos:
      return False
    if car_gps.frame_nanos != self.check.frame_nanos:
      self.check.update_car(car_gps.frame_nanos, car_gps.latitude, car_gps.longitude, car_gps.accuracy,
                            car_gps.heading, car_gps.speed)
    return bool(cgc.SUBSTITUTE_CAR_GPS and self.check.fresh(now_nanos * 1e-9))


def bogpilot_car_state_msg(CS, car_gps_ok: bool = False):
  msg = messaging.new_message("bogpilotCarState")
  msg.valid = CS.canValid
  msg.bogpilotCarState = bogpilot_car_state(CS)
  msg.bogpilotCarState.carGpsOk = bool(car_gps_ok)
  return msg


def update_osm_limit(cs, sm) -> None:
  """AP1 CarState.osm_limit_ms from the planner's Map Data limit (bogpilotPlan.slcMapSpeedLimit, m/s; 0 = none or Speed Limit Controller
  off). It comes from mapd and the GPS position, never from the dashboard limit, so there is no loop. A stale plan reads as 0 (unknown)."""
  if not hasattr(cs, "osm_limit_ms"):
    return
  fresh = bool(sm.alive["bogpilotPlan"] and sm.valid["bogpilotPlan"])
  cs.osm_limit_ms = osm_limit_from_plan(sm["bogpilotPlan"] if fresh else None)


def osm_limit_from_plan(plan) -> float:
  """bogpilotPlan.slcMapSpeedLimit (OpenStreetMap current limit, m/s) as a finite value above 0, else 0.0 (unknown)."""
  try:
    v = float(plan.slcMapSpeedLimit) if plan is not None else 0.0
  except (AttributeError, TypeError, ValueError):
    return 0.0
  return v if math.isfinite(v) and v > 0.0 else 0.0
