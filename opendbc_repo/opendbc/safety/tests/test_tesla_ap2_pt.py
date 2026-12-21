#!/usr/bin/env python3
"""AP2 powertrain (second) panda safety. Raw wire tests, no DBC and no AP2 car data.

Param bits: LONG_CONTROL 1, AP1 8, AP2_POWERTRAIN 512 (256 is the Pre-AP radar emulation bit). Synthetic frames only:
no AP2 capture exists, so these tests pin the rules, not a car.
"""
import unittest

from opendbc.safety.tests.libsafety import libsafety_py

l = libsafety_py.libsafety

PT_LONG = 1 | 8 | 512
PT_NO_LONG = 8 | 512


def packet(addr, data, bus=0):
  return libsafety_py.make_CANPacket(addr, bus, bytes(data))


def acceleration(lo=375, hi=375, aeb=0):
  raw = (lo << 35) | (hi << 44) | (aeb << 16)
  return raw.to_bytes(8, "little")


class TestTeslaAp2Powertrain(unittest.TestCase):
  def init(self, param=PT_LONG):
    self.assertEqual(l.set_safety_hooks(10, param), 0)
    l.init_tests()
    l.set_timer(1000)

  def tx(self, addr, data, bus=0):
    return bool(l.safety_tx_hook(packet(addr, data, bus)))

  def rx(self, addr, data, bus=0):
    return bool(l.safety_rx_hook(packet(addr, data, bus)))

  def test_only_das_control_on_bus0_is_sendable(self):
    self.init()
    l.set_controls_allowed(True)
    for addr in range(0x800):
      for bus in range(4):
        for size in (4, 6, 8):
          if (addr, bus, size) != (0x2bf, 0, 8):
            self.assertFalse(self.tx(addr, bytes(size), bus), (addr, bus, size))
    self.assertTrue(self.tx(0x2bf, acceleration(375, 400)))

  def test_chassis_frames_never_pass(self):
    self.init()
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(0x2b9, acceleration()))
    self.assertFalse(self.tx(0x488, bytes(4)))
    self.assertFalse(self.tx(0x45, [1] + [0] * 7))
    self.assertFalse(self.tx(0x45, [1] + [0] * 7, 2))

  def test_long_flag_is_required(self):
    self.init(PT_NO_LONG)
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(0x2bf, acceleration()))

  def test_ap1_chassis_param_never_sends_0x2bf(self):
    # 9 | 256 was the old AP2 bit: it is no longer the powertrain mode, so it is AP1 chassis and 0x2bf stays blocked.
    for param in (8, 9, 25, 9 | 256):
      self.init(param)
      l.set_controls_allowed(True)
      self.assertFalse(self.tx(0x2bf, acceleration()))

  def test_accel_boundaries_and_aeb(self):
    for lo, hi, expected in ((287, 375, True), (375, 425, True), (286, 375, False), (375, 426, False)):
      self.init()
      l.set_controls_allowed(True)
      self.assertEqual(self.tx(0x2bf, acceleration(lo, hi)), expected, (lo, hi))
    for aeb in (1, 2, 3):
      self.init()
      l.set_controls_allowed(True)
      self.assertFalse(self.tx(0x2bf, acceleration(aeb=aeb)))
    self.init()
    l.set_controls_allowed(False)
    self.assertFalse(self.tx(0x2bf, acceleration(375, 376)))
    self.assertTrue(self.tx(0x2bf, acceleration(375, 375)))

  def test_both_accel_limits_negative_is_blocked(self):
    # Same rule as the AP1 chassis DAS_control: both limits below the inactive value could reverse the car at a standstill.
    self.init()
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(0x2bf, acceleration(300, 374)))
    self.assertFalse(self.tx(0x2bf, acceleration(287, 287)))
    self.assertTrue(self.tx(0x2bf, acceleration(300, 375)))

  def test_preap_radar_bit_never_selects_the_powertrain_mode(self):
    # Pre-AP with radar emulation (32 | 256) and Pre-AP with the AP2 bit (32 | 512) never get the AP2 powertrain hooks.
    for param in (32 | 256, 32 | 512, 32 | 64 | 512):
      self.init(param)
      l.set_controls_allowed(True)
      self.assertFalse(self.tx(0x2bf, acceleration()))

  def test_cruise_state_on_bus0_arms_and_disarms(self):
    self.init()
    self.assertTrue(self.rx(0x256, [0, 0x20] + [0] * 6))
    self.assertTrue(l.get_controls_allowed())
    self.assertTrue(self.rx(0x256, [0, 0x10] + [0] * 6))
    self.assertFalse(l.get_controls_allowed())

  def test_chassis_addresses_do_not_arm(self):
    self.init()
    self.rx(0x368, [0, 0x20] + [0] * 6)
    self.rx(0x256, [0, 0x20] + [0] * 6, 2)
    self.assertFalse(l.get_controls_allowed())

  def test_real_brake_and_gas(self):
    for addr, released, pressed in ((0x1f8, [4] + [0] * 7, [8] + [0] * 7),
                                    (0x106, [0] * 8, [0] * 6 + [1, 0])):
      self.init()
      self.assertTrue(self.rx(0x116, [0, 0, 188, 2, 0, 0]))
      self.assertTrue(self.rx(addr, released))
      l.set_controls_allowed(True)
      self.assertTrue(self.rx(addr, pressed))
      if addr == 0x1f8:
        self.assertFalse(l.get_controls_allowed())
      self.assertFalse(self.tx(0x2bf, acceleration(375, 400)), hex(addr))

  def test_stock_das_control_substitution_window(self):
    self.init()
    l.set_controls_allowed(True)
    self.assertEqual(l.safety_fwd_hook(2, 0x2bf), 0)
    self.assertTrue(self.tx(0x2bf, acceleration()))
    self.assertEqual(l.safety_fwd_hook(2, 0x2bf), -1)
    l.set_timer(1000 + 60000)
    self.assertEqual(l.safety_fwd_hook(2, 0x2bf), 0)
    # No other address is blocked, and bus 0 still forwards to bus 2.
    self.assertEqual(l.safety_fwd_hook(2, 0x2b9), 0)
    self.assertEqual(l.safety_fwd_hook(0, 0x2bf), 2)

  def test_stock_aeb_passes_through_and_blocks_op(self):
    self.init()
    l.set_controls_allowed(True)
    self.assertTrue(self.tx(0x2bf, acceleration()))
    self.assertTrue(self.rx(0x2bf, acceleration(aeb=1), 2))
    self.assertFalse(self.tx(0x2bf, acceleration()))
    self.assertEqual(l.safety_fwd_hook(2, 0x2bf), 0)

  def test_switching_modes_clears_state(self):
    self.init()
    l.set_controls_allowed(True)
    self.assertTrue(self.tx(0x2bf, acceleration()))
    self.init(9)
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(0x2bf, acceleration()))
    self.assertEqual(l.safety_fwd_hook(2, 0x2bf), 0)
    self.init(0)
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(0x2bf, acceleration()))


if __name__ == "__main__":
  unittest.main()
