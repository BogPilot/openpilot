#!/usr/bin/env python3
"""AP2 / AP2.5: both pandas through an engage and a 30 s hold, with every rx check fed at the car's rates.

Chassis panda (internal, param 9 = AP1 | LONG_CONTROL) and powertrain panda (black panda, param 521 = 9 | AP2_POWERTRAIN)
each: rx checks valid, controls not allowed while the car's cruise is on standby, allowed on the car's cruise engage
(DI_state 0x368 on the chassis bus, DI_state 0x256 on the powertrain bus), still allowed after 30 s of steady traffic
with safety_tick once a second, the openpilot frames accepted the whole time, and back to not allowed on cancel.
openpilot's selfdrived needs every non-silent panda to report controlsAllowed while engaged (controlsMismatch), so both
must arm and hold together. Synthetic frames only; the AP1 layout the AP2 chassis bus uses."""
import unittest

from opendbc.can.packer import CANPacker
from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py

l = libsafety_py.libsafety
SAFETY_TESLA = int(CarParams.SafetyModel.tesla)
CHASSIS, POWERTRAIN = 9, 521
AP1 = CANPacker("tesla_ap1_can")
PT = CANPacker("tesla_powertrain")
STANDBY, ENABLED = 1, 2
STEP_US = 10000


def pkt(packer, name, bus, values):
  addr, dat, _ = packer.make_can_msg(name, bus, values)
  return libsafety_py.make_CANPacket(addr, bus, bytes(dat))


class Base:
  PARAM = 0

  def setUp(self):
    l.set_timer(0)
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, self.PARAM), 0)
    self.t = 0
    self.i = 0

  def frames(self, cruise):   # (packet, every n steps)
    raise NotImplementedError

  def openpilot_frames(self):
    raise NotImplementedError

  def run_for(self, seconds, cruise, send=False):
    accepted = rejected = 0
    for _ in range(int(seconds * 100)):
      self.t += STEP_US
      self.i += 1
      l.set_timer(self.t)
      for make, every in self.frames(cruise):
        if self.i % every == 0:
          self.assertTrue(l.safety_rx_hook(make()))
      if self.i % 100 == 0:
        l.safety_tick()
      if send:
        for make in self.openpilot_frames():
          if l.safety_tx_hook(make()):
            accepted += 1
          else:
            rejected += 1
    return accepted, rejected

  def engage_and_hold(self):
    self.run_for(2.0, STANDBY)
    self.assertTrue(l.safety_config_valid())
    self.assertFalse(l.get_controls_allowed())
    self.run_for(0.2, ENABLED)
    self.assertTrue(l.get_controls_allowed())
    accepted, rejected = self.run_for(30.0, ENABLED, send=True)
    self.assertTrue(l.get_controls_allowed() and l.safety_config_valid())
    self.assertGreater(accepted, 0)
    self.assertEqual(rejected, 0)
    self.run_for(0.2, STANDBY)
    self.assertFalse(l.get_controls_allowed())

  def test_stale_rx_drops_controls(self):
    self.run_for(2.0, STANDBY)
    self.run_for(0.2, ENABLED)
    self.assertTrue(l.get_controls_allowed())
    for _ in range(3):                      # the car's frames stop: rx checks time out at the next ticks
      self.t += 1000000
      l.set_timer(self.t)
      l.safety_tick()
    self.assertFalse(l.get_controls_allowed())
    self.assertFalse(l.safety_config_valid())


class TestChassisPanda(Base, unittest.TestCase):
  PARAM = CHASSIS

  def frames(self, cruise):
    c = self.i % 16
    return [
      (lambda: pkt(AP1, "DI_torque1", 0, {"DI_pedalPos": 0, "DI_torque1Counter": c}), 1),
      (lambda: pkt(AP1, "DI_torque2", 0, {"DI_vehicleSpeed": 62.0, "DI_torque2Counter": c}), 1),
      (lambda: pkt(AP1, "EPAS_sysStatus", 0, {"EPAS_internalSAS": 0.0, "EPAS_eacStatus": 2, "EPAS_handsOnLevel": 0,
                                               "EPAS_torsionBarTorque": 0.0, "EPAS_sysStatusCounter": c}), 4),
      (lambda: pkt(AP1, "BrakeMessage", 0, {"driverBrakeStatus": 1}), 2),
      (lambda: pkt(AP1, "DI_state", 0, {"DI_cruiseState": cruise, "DI_stateCounter": c}), 10),
      (lambda: pkt(AP1, "GTW_carState", 0, {}), 10),
      (lambda: pkt(AP1, "DAS_control", 2, {"DAS_accelMin": -0.5, "DAS_accelMax": 0.5, "DAS_controlCounter": self.i % 8}), 4),
    ]

  def openpilot_frames(self):
    if self.i % 4:
      return []
    return [lambda: pkt(AP1, "DAS_control", 0, {"DAS_accState": 4, "DAS_accelMin": -0.5, "DAS_accelMax": 0.5,
                                                "DAS_setSpeed": 100, "DAS_controlCounter": (self.i // 4) % 8})]

  def test_engage_and_hold(self):
    self.engage_and_hold()


class TestPowertrainPanda(Base, unittest.TestCase):
  PARAM = POWERTRAIN

  def frames(self, cruise):
    return [
      (lambda: pkt(PT, "DI_torque1", 0, {}), 1),
      (lambda: pkt(PT, "DI_torque2", 0, {"DI_vehicleSpeed": 62.0}), 1),
      (lambda: pkt(PT, "BrakeMessage", 0, {"driverBrakeStatus": 1}), 2),
      (lambda: pkt(PT, "DI_state", 0, {"DI_cruiseState": cruise}), 10),
      (lambda: pkt(PT, "DAS_control", 2, {"DAS_accelMin": -0.5, "DAS_accelMax": 0.5}), 4),
    ]

  def openpilot_frames(self):
    if self.i % 4:
      return []
    return [lambda: pkt(PT, "DAS_control", 0, {"DAS_accState": 4, "DAS_accelMin": -0.5, "DAS_accelMax": 0.5, "DAS_setSpeed": 100})]

  def test_engage_and_hold(self):
    self.engage_and_hold()


if __name__ == "__main__":
  unittest.main()
