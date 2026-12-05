#!/usr/bin/env python3
"""Legacy Model S/X CAN ignition (GTW_status 0x348, bus 0, 8 bytes) in the F4 build.

The F4 board uses the live opendbc/safety/ignition.h, compiled against the 8-byte shim. Vectors follow
opendbc/safety/tests/test_tesla_legacy_ignition.py; each case is run on the F4 and the H7 builds.
"""
import unittest

import libsafety_f4


def gtw_status(counter, drive_rail_req, length=8, byte0_other=0x00, byte6_high=0x50, addr=0x348):
  dat = bytearray(length)
  if length > 0:
    dat[0] = byte0_other | (1 if drive_rail_req else 0)
  if length > 6:
    dat[6] = byte6_high | (counter & 0xF)
  if length > 7:
    dat[7] = ((addr & 0xFF) + (addr >> 8) + sum(dat[:7])) & 0xFF
  return addr, bytes(dat)


class Base:
  variant = None

  @classmethod
  def setUpClass(cls):
    cls.l = libsafety_f4.load(cls.variant)

  def feed(self, counters, drive_rail_req=True, bus=0, **kw):
    for c in counters:
      addr, dat = gtw_status(c, drive_rail_req, **kw)
      self.assertEqual(self.l.ign(addr, bus, dat), 0)

  def setUp(self):
    self.l.init_tests()
    self.feed([0])
    self.l.init_tests()

  def test_ignition_on(self):
    self.feed([1])
    self.assertTrue(self.l.get_ignition_can())

  def test_every_counter_start(self):
    for start in range(16):
      self.l.init_tests()
      self.feed([start])
      self.l.init_tests()
      self.feed([(start + 1) % 16])
      self.assertTrue(self.l.get_ignition_can(), start)

  def test_first_frame_alone_does_not_set(self):
    self.feed([5])
    self.assertFalse(self.l.get_ignition_can())

  def test_wrap(self):
    self.feed(list(range(1, 16)) + list(range(0, 16)))
    self.assertTrue(self.l.get_ignition_can())

  def test_off_and_on(self):
    self.feed([1, 2])
    self.feed([3], drive_rail_req=False)
    self.assertFalse(self.l.get_ignition_can())
    self.feed([4])
    self.assertTrue(self.l.get_ignition_can())

  def test_only_byte0_bit0(self):
    self.feed([1], drive_rail_req=False, byte0_other=0xFE)
    self.assertFalse(self.l.get_ignition_can())
    self.feed([2], byte0_other=0xFE)
    self.assertTrue(self.l.get_ignition_can())

  def test_skip_repeat_backwards_rejected(self):
    self.feed([1])
    self.l.init_tests()
    self.feed([3])
    self.assertFalse(self.l.get_ignition_can())
    self.l.init_tests()
    self.feed([3, 3, 3])
    self.assertFalse(self.l.get_ignition_can())
    self.feed([2])
    self.assertFalse(self.l.get_ignition_can())

  def test_bad_counter_does_not_clear(self):
    self.feed([1, 2])
    self.feed([9], drive_rail_req=False)
    self.assertTrue(self.l.get_ignition_can())

  def test_wrong_bus_length_address_ignored(self):
    for bus in (1, 2):
      self.l.init_tests()
      self.feed([1, 2, 3], bus=bus)
      self.assertFalse(self.l.get_ignition_can(), bus)
    for length in (3, 7):
      self.l.init_tests()
      self.feed([0, 1, 2], length=length)
      self.assertFalse(self.l.get_ignition_can(), length)
    for addr in (0x347, 0x349, 0x248):
      self.l.init_tests()
      self.feed([0, 1, 2], addr=addr)
      self.assertFalse(self.l.get_ignition_can(), addr)

  def test_constant_byte6_cannot_set(self):
    for b6 in (0x00, 0x05, 0xFF):
      self.l.init_tests()
      for _ in range(40):
        self.feed([b6 & 0xF], byte6_high=b6 & 0xF0)
      self.assertFalse(self.l.get_ignition_can(), b6)


class TestIgnitionF4(Base, unittest.TestCase):
  variant = 'f4'


class TestIgnitionH7(Base, unittest.TestCase):
  variant = 'h7'


if __name__ == '__main__':
  unittest.main()
