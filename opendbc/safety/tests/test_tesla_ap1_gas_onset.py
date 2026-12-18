#!/usr/bin/env python3
"""AP1 DAS_control at the gas onset: for 20 ms after the panda first sees DI_pedalPos != 0, one frame asking for no
acceleration (accelMax exactly 0.0, accelMin in [-1.52, 0.0]) still passes while controls are allowed. The car side sees the
press one CarState later. Positive requests stay refused from the first pressed frame; after the window, or after the one
frame, only the neutral frame passes."""
import unittest

from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_ap1_standstill import das_control
from opendbc.safety.tests.test_tesla_ap1_standby_limits import di_torque1, di_torque2, GEAR_D, AP1_LONG, AP1_SS

l = libsafety_py.libsafety
SAFETY_TESLA = int(CarParams.SafetyModel.tesla)
T0 = 1_000_000
STOP = dict(set_speed_kph=0.0, accel_min=-0.12, accel_max=0.0)      # an engaged stopping frame, as in the logs
NEUTRAL = dict(set_speed_kph=10.0, accel_min=0.0, accel_max=0.0)


class TestTeslaAp1GasOnset(unittest.TestCase):
  def init(self, param=AP1_SS, allowed=True, speed_mph=1.0):
    l.set_timer(T0)
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, param), 0)
    l.set_controls_allowed(allowed)
    self.assertTrue(l.safety_rx_hook(di_torque2(GEAR_D, speed_mph)))
    for _ in range(2):
      self.assertTrue(l.safety_rx_hook(di_torque1(0)))
    l.set_controls_allowed(allowed)

  def press(self, at_us, pedal=1):
    l.set_timer(at_us)
    self.assertTrue(l.safety_rx_hook(di_torque1(pedal)))

  def tx(self, at_us, **kw):
    l.set_timer(at_us)
    return l.safety_tx_hook(libsafety_py.make_CANPacket(0x2b9, 0, das_control(**kw)))

  def test_no_gas_unchanged(self):
    self.init()
    self.assertTrue(self.tx(T0 + 1000, **STOP))
    self.assertTrue(self.tx(T0 + 2000, set_speed_kph=10.0, accel_min=-1.0, accel_max=1.0))

  def test_one_frame_in_window(self):
    for param in (AP1_LONG, AP1_SS):
      self.init(param=param)
      self.press(T0 + 10_000)
      self.assertTrue(self.tx(T0 + 11_000, **STOP), param)           # the frame the car side built before the press
      self.assertFalse(self.tx(T0 + 12_000, **STOP), param)          # one frame only
      self.assertTrue(self.tx(T0 + 13_000, **NEUTRAL), param)

  def test_window_is_20_ms(self):
    self.init()
    self.press(T0 + 10_000)
    self.assertTrue(self.tx(T0 + 30_000, **STOP))
    self.init()
    self.press(T0 + 10_000)
    self.assertFalse(self.tx(T0 + 30_001, **STOP))

  def test_window_does_not_restart_while_held(self):
    self.init()
    self.press(T0 + 10_000)
    for i in range(1, 5):
      self.press(T0 + 10_000 + i * 10_000, pedal=20)
    self.assertFalse(self.tx(T0 + 51_000, **STOP))

  def test_positive_request_refused_from_first_frame(self):
    self.init()
    self.press(T0 + 10_000)
    self.assertFalse(self.tx(T0 + 11_000, set_speed_kph=10.0, accel_min=-0.12, accel_max=0.04))
    self.assertFalse(self.tx(T0 + 11_000, set_speed_kph=10.0, accel_min=0.0, accel_max=1.5))

  def test_deep_braking_refused(self):
    self.init()
    self.press(T0 + 10_000)
    self.assertFalse(self.tx(T0 + 11_000, set_speed_kph=0.0, accel_min=-1.56, accel_max=0.0))
    self.assertFalse(self.tx(T0 + 11_000, set_speed_kph=0.0, accel_min=-3.5, accel_max=0.0))

  def test_both_negative_still_refused(self):
    self.init()
    self.press(T0 + 10_000)
    self.assertFalse(self.tx(T0 + 11_000, set_speed_kph=0.0, accel_min=-0.12, accel_max=-0.04))

  def test_new_press_opens_a_new_window(self):
    self.init()
    self.press(T0 + 10_000)
    self.assertTrue(self.tx(T0 + 11_000, **STOP))
    self.press(T0 + 20_000, pedal=0)
    self.press(T0 + 30_000)
    self.assertTrue(self.tx(T0 + 31_000, **STOP))

  def test_release_closes_the_window(self):
    self.init()
    self.press(T0 + 10_000)
    self.press(T0 + 12_000, pedal=0)
    self.assertTrue(self.tx(T0 + 13_000, **STOP))                    # no gas: the normal engaged window
    self.press(T0 + 14_000, pedal=0)
    l.set_timer(T0 + 14_500)
    self.assertTrue(l.safety_rx_hook(di_torque2(GEAR_D, 1.0)))

  def test_not_while_disengaged(self):
    self.init(param=AP1_LONG, allowed=False)
    self.press(T0 + 10_000)
    self.assertFalse(self.tx(T0 + 11_000, **STOP))


if __name__ == "__main__":
  unittest.main()
