"""AP2 / AP2.5 Model S and X: simulated engage and hold through the real car code.

Synthetic AP1-layout chassis frames (the AP2 chassis bus uses the AP1 layout) go through CarInterface.update, the car
events (CarEvents) and the selfdrived state machine. The car is identified the way Car Selection does it (a saved
CarModel, ForcedFingerprint), with the black panda's powertrain traffic in the fingerprint, so openpilot long is on with
the chassis config 9 and the powertrain config 521. The test drives: Park (no entry), Drive with cruise on standby
(engageable, nothing blocking), cruise engaged (enable), 30 s held at highway speed with steering and both DAS_control
frames going out, then a driver cancel (user disable). No real CAN data is used."""
import pytest

from opendbc.can import CANDefine
from opendbc.can.packer import CANPacker
from opendbc.car import gen_empty_fingerprint, structs
from opendbc.car.tesla_ap1 import trims
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.tests.ap1_harness import decode
from opendbc.car.tesla_ap1.values import AP1_CHASSIS_SIGNATURE, CANBUS, CAR, ForcedFingerprint
from openpilot.selfdrive.car.car_events import CarEvents
from openpilot.selfdrive.selfdrived.events import ET, EVENT_NAME, EVENTS
from openpilot.selfdrive.selfdrived.state import State, StateMachine

PACKER = CANPacker("tesla_ap1_can")
PT_PACKER = CANPacker("tesla_powertrain")
DV = CANDefine("tesla_ap1_can").dv
PT_BUS = {0x106: 8, 0x116: 6, 0x1F8: 8, 0x256: 8}
AP_PT_BUS = {0x2BF: 8}
DOORS = ["DOOR_STATE_FL", "DOOR_STATE_FR", "DOOR_STATE_RL", "DOOR_STATE_RR", "DOOR_STATE_FrontTrunk", "BOOT_STATE"]
DT_NS = 10_000_000


def val(msg, sig, name):
  return next(k for k, v in DV[msg][sig].items() if v == name)


def ap2_cp(candidate):
  fp = gen_empty_fingerprint()
  fp[CANBUS.chassis] = dict(AP1_CHASSIS_SIGNATURE)
  fp[CANBUS.autopilot_chassis] = {0x2B9: 8, 0x488: 4, 0x399: 8, 0x389: 8, 0x239: 8, 0x3E9: 8, 0x3F9: 8}
  fp[CANBUS.powertrain] = dict(PT_BUS)
  fp[CANBUS.autopilot_powertrain] = dict(AP_PT_BUS)
  return CarInterface.get_params(candidate, ForcedFingerprint(fp), [], False, False, False)


class Car:
  """The AP1-layout frames the chassis panda forwards to the device on bus 0 and bus 2, one 10 ms step at a time."""

  def __init__(self, model_x=False):
    self.model_x = model_x    # Model X seatbelt is RCM_status (the AP1 Model X layout; no AP2 Model X log yet)
    self.i = 0
    self.speed_kph = 0.0
    self.gear = "DI_GEAR_P"
    self.cruise = "STANDBY"
    self.cancel = False
    self.eac_active = False   # EPAS reports EAC_ACTIVE while it follows an angle request (as the real rack does)
    self.angle = 0.0

  def follow(self, frames):
    """The rack: a 0x488 angle request on bus 0 makes EPAS active and the wheel follow it; anything else releases it."""
    for a, d, b in frames:
      if a == 0x488 and b == CANBUS.chassis:
        _name, v = decode(a, d)
        self.eac_active = int(v["DAS_steeringControlType"]) == 1
        if self.eac_active:
          self.angle = float(v["DAS_steeringAngleRequest"])

  def frames(self):
    i = self.i
    self.i += 1
    c4 = i % 16
    out = []

    def add(name, bus, values, every=1, packer=PACKER):
      if i % every == 0:
        a, d, _ = packer.make_can_msg(name, bus, values)
        out.append((a, d, bus))
    b0, b2 = CANBUS.chassis, CANBUS.autopilot_chassis
    add("ESP_B", b0, {"ESP_vehicleSpeed": self.speed_kph}, 2)
    add("DI_torque1", b0, {"DI_pedalPos": 0, "DI_torqueMotor": 0, "DI_motorRPM": self.speed_kph * 30, "DI_torque1Counter": c4})
    add("DI_torque2", b0, {"DI_gear": val("DI_torque2", "DI_gear", self.gear), "DI_vehicleSpeed": self.speed_kph / 1.609,
                          "DI_brakePedalState": 0, "DI_torque2Counter": c4})
    add("STW_ANGLHP_STAT", b0, {"StW_AnglHP": self.angle})
    add("EPAS_sysStatus", b0, {"EPAS_eacStatus": val("EPAS_sysStatus", "EPAS_eacStatus", "EAC_ACTIVE" if self.eac_active else "EAC_AVAILABLE"),
                               "EPAS_internalSAS": self.angle, "EPAS_torsionBarTorque": 0.0, "EPAS_steeringRackForce": 0.0,
                               "EPAS_eacErrorCode": val("EPAS_sysStatus", "EPAS_eacErrorCode", "EAC_ERROR_IDLE"),
                               "EPAS_handsOnLevel": 0, "EPAS_sysStatusCounter": c4}, 4)
    add("DI_state", b0, {"DI_cruiseState": val("DI_state", "DI_cruiseState", self.cruise), "DI_cruiseSet": 65 / 1.609,
                         "DI_speedUnits": 1, "DI_stateCounter": c4}, 10)
    add("STW_ACTN_RQ", b0, {"SpdCtrlLvr_Stat": 1 if self.cancel else 0, "MC_STW_ACTN_RQ": c4}, 10)
    add("GTW_carState", b0, {d: val("GTW_carState", d, "CLOSED") for d in DOORS}, 10)
    # A rear-motor, coil-spring, right-hand-drive car: none of these may stop engage or keep it from holding.
    add("GTW_carConfig", b0, {"GTW_fourWheelDrive": 0, "GTW_airSuspensionInstalled": 0, "GTW_rhd": 1}, 100)
    add("BrakeMessage", b0, {"driverBrakeStatus": 1}, 2)
    if self.model_x:
      add("RCM_status", b0, {"RCM_buckleDriverStatus": 1}, 10)
    else:
      add("SDM1", b0, {"SDM_bcklDrivStatus": 1}, 10)
    # The AP2 computer: the chassis copy of DAS_control is all zeros (counter and checksum too) and the real stock frame is
    # 0x2BF on the Autopilot-side powertrain bus (host bus 6), 25 Hz, counter rolling by one (AP2 Model S log, parked).
    add("DAS_control", b2, {"DAS_accState": 0, "DAS_controlCounter": 0}, 4)
    add("DAS_control", CANBUS.autopilot_powertrain, {"DAS_accState": 0, "DAS_controlCounter": (i // 4) % 8}, 4, PT_PACKER)
    return out


def events_of(ev):
  return {EVENT_NAME[n] for n in ev.names}


@pytest.mark.parametrize("candidate", [CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX])
def test_ap2_engages_and_stays_engaged(candidate):
  CP = ap2_cp(candidate)
  assert not CP.dashcamOnly and CP.openpilotLongitudinalControl and CP.pcmCruise
  assert [c.safetyParam for c in CP.safetyConfigs] == [25, 521]  # 9 | standstill 16: alpha turns standstill engage on by default on AP2 as on AP1
  assert not any(c.safetyParam & (1024 | 2048) for c in CP.safetyConfigs)   # Auto Height is AP1 only: no 0x308 sends
  CI, EV, sm = CarInterface(CP), CarEvents(CP), StateMachine()
  car, t, prev = Car(model_x=candidate == CAR.TESLA_AP2_MODELX), 0, structs.CarState()
  seen = {"no_entry": set(), "soft": set(), "immediate": set()}
  sends = {}
  counters = []

  def step(enabled_cc):
    nonlocal t, prev
    t += DT_NS
    cs = CI.update([(t, car.frames())])
    ev = EV.update(cs, prev, CC)
    for n in ev.names:
      kinds = EVENTS.get(n, {})
      if ET.NO_ENTRY in kinds:
        seen["no_entry"].add(EVENT_NAME[n])
      if ET.SOFT_DISABLE in kinds:
        seen["soft"].add(EVENT_NAME[n])
      if ET.IMMEDIATE_DISABLE in kinds:
        seen["immediate"].add(EVENT_NAME[n])
    enabled, active = sm.update(ev)
    CC.enabled = enabled
    CC.latActive = active
    CC.longActive = active
    CC.actuators.accel = 0.3 if active else 0.0
    CC.hudControl.setSpeed = 29.0
    _, frames = CI.apply(CC.as_reader(), t)
    car.follow(frames)
    if active:
      for a, _d, b in frames:
        sends[(a, b)] = sends.get((a, b), 0) + 1
        if a == 0x2BF and b == CANBUS.powertrain:
          counters.append((int.from_bytes(bytes(_d), 'little') >> 53) & 7)
    prev = cs
    return cs, ev

  CC = structs.CarControl()
  # 1) Parked: the car is valid, Park blocks entry and nothing else from the car does.
  for _ in range(300):
    cs, _ev = step(False)
  assert cs.canValid and cs.cruiseState.available and cs.gearShifter == structs.CarState.GearShifter.park
  assert not (cs.doorOpen or cs.seatbeltUnlatched or cs.steerFaultTemporary or cs.steerFaultPermanent or cs.espDisabled)
  # Park, and the AP1 openpilot-long rule: at a standstill with no dashboard speed limit and no stalk tap the set speed is
  # unknown, so entry is refused (op_long_set_speed.py), exactly as on AP1.
  assert seen["no_entry"] == {"wrongGear", "ap1SpeedLimitUnknown"}

  # 2) Drive, rolling at highway speed, cruise on standby: nothing blocks entry.
  car.gear, car.speed_kph = "DI_GEAR_D", 100.0
  for k in seen:
    seen[k] = set()
  for _ in range(300):
    cs, _ev = step(False)
  assert cs.canValid and cs.cruiseState.available and not cs.cruiseState.enabled
  assert cs.gearShifter == structs.CarState.GearShifter.drive
  assert seen == {"no_entry": set(), "soft": set(), "immediate": set()}, seen
  assert sm.state == State.disabled

  # 3) The driver engages the car's cruise: openpilot enables on the rising edge.
  car.cruise = "ENABLED"
  for _ in range(20):
    cs, ev = step(False)
  assert cs.cruiseState.enabled and sm.state == State.enabled

  # 4) Hold 30 s: no soft or immediate disable, steering and both DAS_control frames keep going out.
  for k in seen:
    seen[k] = set()
  sends.clear()
  for _ in range(3000):
    cs, _ev = step(True)
    assert sm.state == State.enabled
  assert seen["soft"] == set() and seen["immediate"] == set(), seen
  assert cs.canValid and not cs.steerFaultTemporary and not cs.steerFaultPermanent
  assert sends.get((0x488, CANBUS.chassis), 0) > 1000               # steering, 50 Hz
  assert sends.get((0x2B9, CANBUS.chassis), 0) == 0                 # no chassis DAS_control on AP2 (its stock copy is zeros)
  assert sends.get((0x2BF, CANBUS.powertrain), 0) > 500             # powertrain DAS_control through the black panda
  assert not any(b == CANBUS.autopilot_powertrain for _a, b in sends)
  # our own counter: +1 (mod 8) on every frame, no gap or repeat over the 30 s
  assert len(counters) > 500 and all((y - x) % 8 == 1 for x, y in zip(counters, counters[1:], strict=False))
  # Drive layout after 30 s at speed with no DI_torque1Front (0x186) and fourWheelDrive 0: the S lands on the AP1 Model S
  # single-motor profile; every Model X is dual.
  det = CI.CS.drive_detect.detected()
  twin = CAR.TESLA_AP1_MODELX if candidate == CAR.TESLA_AP2_MODELX else CAR.TESLA_AP1_MODELS
  assert det.layout == (trims.LAYOUT_DUAL if twin == CAR.TESLA_AP1_MODELX else trims.LAYOUT_SINGLE)
  ap2, ap1 = trims.profile_for(str(candidate), trims.AUTO, det), trims.profile_for(str(twin), trims.AUTO, det)
  assert (ap2.layout, ap2.mass_kg, ap2.regen_peak_kw) == (ap1.layout, ap1.mass_kg, ap1.regen_peak_kw)

  # 5) Driver cancels: the car's cruise drops and openpilot disengages.
  car.cruise = "STANDBY"
  for _ in range(30):
    cs, ev = step(True)
  assert sm.state == State.disabled


def test_ap2_without_black_panda_is_lateral_only_and_still_engages():
  fp = gen_empty_fingerprint()
  fp[CANBUS.chassis] = dict(AP1_CHASSIS_SIGNATURE)
  fp[CANBUS.autopilot_chassis] = {0x2B9: 8, 0x488: 4, 0x399: 8}
  CP = CarInterface.get_params(CAR.TESLA_AP2_MODELS, ForcedFingerprint(fp), [], False, False, False)
  assert not CP.openpilotLongitudinalControl and [c.safetyParam for c in CP.safetyConfigs] == [8]
  CI, EV, sm = CarInterface(CP), CarEvents(CP), StateMachine()
  car, t, prev, CC = Car(), 0, structs.CarState(), structs.CarControl()
  car.gear, car.speed_kph = "DI_GEAR_D", 100.0
  for i in range(600):
    car.cruise = "ENABLED" if i >= 300 else "STANDBY"
    t += DT_NS
    cs = CI.update([(t, car.frames())])
    ev = EV.update(cs, prev, CC)
    CC.enabled, CC.latActive = sm.update(ev)
    _, frames = CI.apply(CC.as_reader(), t)
    car.follow(frames)
    assert not any(a == 0x2BF for a, _d, _b in frames)
    prev = cs
  assert sm.state == State.enabled and cs.canValid
