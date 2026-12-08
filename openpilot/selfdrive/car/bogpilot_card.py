"""BogPilot: card's bogpilotCarState publisher (367e1fe bogpilot_card.py / card.py state_publish).

0.11.2 carries the BogPilot car-state fields on carState.bogpilot (opendbc BogPilotCarState). The
onroad UI and the BogPilot planner read them from bogpilotCarState as 367e1fe did, so card mirrors the
shared fields here. isParked is gearShifter == park (bogpilot_card.py:281). AP1-only extras
(@21 and up in BogPilotCarState) stay on carState.bogpilot.
"""
from __future__ import annotations

from opendbc.car.tesla_ap1.car_gps import CarGps
from openpilot.cereal import custom, messaging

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


def bogpilot_car_state_msg(CS):
  msg = messaging.new_message("bogpilotCarState")
  msg.valid = CS.canValid
  msg.bogpilotCarState = bogpilot_car_state(CS)
  return msg
