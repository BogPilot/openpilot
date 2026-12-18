#!/usr/bin/env python3
"""AP1 standby DAS_control (TESLA_FLAG_AP1_STANDSTILL): accepted only while disengaged, accelMax exactly 0.0,
accelMin in [-1.52, 0.0] m/s^2, and never with both accel limits negative (also on the engaged path)."""
import unittest

from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_ap1_standstill import das_control

l = libsafety_py.libsafety
SAFETY_TESLA = int(CarParams.SafetyModel.tesla)
AP1_LONG = 8 | 1
AP1_SS = AP1_LONG | 16
GEAR_P, GEAR_D = 1, 4


def di_torque1(pedal):
  dat = bytearray(8)
  dat[6] = pedal
  return libsafety_py.make_CANPacket(0x108, 0, bytes(dat))


def di_torque2(gear, speed_mph=0.0):
  raw = int(round((speed_mph + 25) / 0.05))
  dat = bytearray(6)
  dat[1] = (gear & 0x7) << 4
  dat[2] = raw & 0xFF
  dat[3] = (raw >> 8) & 0x0F
  return libsafety_py.make_CANPacket(0x118, 0, bytes(dat))


class TestTeslaAp1StandbyLimits(unittest.TestCase):
  def init(self, param=AP1_SS, allowed=False, gear=GEAR_D, speed_mph=0.0, gas=False):
    l.set_timer(1000)
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, param), 0)
    l.set_controls_allowed(allowed)
    self.assertTrue(l.safety_rx_hook(di_torque2(gear, speed_mph)))
    for _ in range(2):   # gas_pressed_prev follows on the second frame
      self.assertTrue(l.safety_rx_hook(di_torque1(50 if gas else 0)))
    l.set_controls_allowed(allowed)

  def tx(self, dat):
    return l.safety_tx_hook(libsafety_py.make_CANPacket(0x2b9, 0, dat))

  def test_default_car_side_frame_accepted(self):
    self.init()
    self.assertTrue(self.tx(das_control()))                         # -1.4 / 0.0, as actuator_plan sends it

  def test_floor(self):
    self.init()
    self.assertTrue(self.tx(das_control(accel_min=-1.52)))          # raw 337
    self.assertTrue(self.tx(das_control(accel_min=-1.48)))          # raw 338
    self.assertFalse(self.tx(das_control(accel_min=-1.56)))         # raw 336, below the floor
    self.assertFalse(self.tx(das_control(accel_min=-3.52)))         # the old window bottom

  def test_upper_limit_exactly_zero(self):
    self.init()
    self.assertFalse(self.tx(das_control(accel_max=-0.04)))
    self.assertFalse(self.tx(das_control(accel_max=0.04)))
    self.assertTrue(self.tx(das_control(accel_min=0.0, accel_max=0.0)))

  def test_park_below_floor_refused(self):
    self.init(gear=GEAR_P)
    self.assertFalse(self.tx(das_control(accel_min=-3.52)))
    self.assertTrue(self.tx(das_control()))                         # gear rules are not part of this step

  def test_gas_pressed_disengaged_below_floor_refused(self):
    self.init(gas=True)
    self.assertFalse(self.tx(das_control(accel_min=-3.52)))
    self.assertTrue(self.tx(das_control()))                         # no-gas rule is not part of this step

  def test_60_mph_disengaged_below_floor_refused(self):
    self.init(speed_mph=60.0)
    self.assertFalse(self.tx(das_control(accel_min=-3.52)))
    self.assertTrue(self.tx(das_control()))                         # speed rule is not part of this step

  def test_both_limits_negative_refused_disengaged(self):
    for kw in ({}, {"speed_mph": 60.0}, {"gear": GEAR_P}):
      self.init(**kw)
      self.assertFalse(self.tx(das_control(accel_min=-3.52, accel_max=-3.52)), kw)
      self.assertFalse(self.tx(das_control(accel_min=-1.4, accel_max=-0.2)), kw)

  def test_both_limits_negative_refused_engaged(self):
    for param in (AP1_LONG, AP1_SS):
      self.init(param=param, allowed=True, speed_mph=60.0)
      self.assertFalse(self.tx(das_control(set_speed_kph=50, accel_min=-2.0, accel_max=-1.0)), param)
      self.assertFalse(self.tx(das_control(set_speed_kph=50, accel_min=-3.5, accel_max=-0.04)), param)
      self.assertTrue(self.tx(das_control(set_speed_kph=50, accel_min=-3.5, accel_max=0.0)), param)
      self.assertTrue(self.tx(das_control(set_speed_kph=50, accel_min=0.0, accel_max=1.5)), param)

  def test_engaged_with_gas_only_inactive(self):
    self.init(allowed=True, speed_mph=60.0, gas=True)
    l.set_timer(1000 + 25_000)                                      # past the 20 ms gas-onset window (test_tesla_ap1_gas_onset)
    self.assertFalse(self.tx(das_control(accel_min=-3.52)))         # the old hole
    self.assertFalse(self.tx(das_control()))                        # standby shape is not for an engaged car
    self.assertFalse(self.tx(das_control(set_speed_kph=50, accel_min=-1.0)))
    self.assertTrue(self.tx(das_control(set_speed_kph=50, accel_min=0.0, accel_max=0.0)))  # neutral frame

  def test_engaged_without_gas_normal_window(self):
    self.init(allowed=True, speed_mph=60.0)
    self.assertTrue(self.tx(das_control(set_speed_kph=50, accel_min=-3.52, accel_max=0.0)))
    self.assertFalse(self.tx(das_control(set_speed_kph=50, accel_min=-3.6, accel_max=0.0)))

  def test_without_standstill_bit_unchanged(self):
    self.init(param=AP1_LONG)
    self.assertFalse(self.tx(das_control()))
    self.assertTrue(self.tx(das_control(set_speed_kph=50, accel_min=0.0, accel_max=0.0)))


if __name__ == "__main__":
  unittest.main()
