#!/usr/bin/env python3
"""Pre-AP Tinkla Buddy display frames: panda safety flag 8192 (default off) and display-only checks. Raw-wire tests, no DBC."""
import unittest

from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_preap import (
  AP1, PEDAL, PREAP, SAFETY_TESLA, PreapCase, di_torque2, doors, epas, esp_b, pkt, stalk,
)

l = libsafety_py.libsafety
BUDDY = 8192
BUDDY_IDS = (0x399, 0x389, 0x239, 0x309, 0x3A9, 0x329, 0x369, 0x349, 0x659)
NEVER_IDS = (0x2B9, 0x3E9, 0x3B1)


def status_399(op_status):
  d = bytearray(8)
  d[0] = op_status & 0x0F
  return d


def fake_659(op_status, speed_control=False, steer=0x4000, pedal=False):
  d = bytearray(8)
  d[0] = (op_status & 0x0F) | (0x80 if speed_control else 0)
  d[2] = 0x20
  if pedal:
    d[5] |= 0x20
  d[6] = steer & 0xFF
  d[7] = (steer >> 8) & 0xFF
  return d


class BuddyCase(PreapCase):
  PARAM = PREAP | BUDDY


class TestBuddyFlagOff(PreapCase):
  def test_flag_value(self):
    self.assertEqual(BUDDY, 1 << 13)

  def test_every_buddy_id_blocked_on_every_bus_when_flag_off(self):
    for engaged in (False, True):
      if engaged:
        self.engage()
      for addr in BUDDY_IDS + NEVER_IDS:
        for bus in range(4):
          d = status_399(2) if addr != 0x659 else fake_659(2)
          self.assertFalse(self.tx(pkt(addr, d, bus)), (hex(addr), bus, engaged))

  def test_existing_preap_tx_still_allowed(self):
    self.assertTrue(self.tx(pkt(0x214, bytes([1, 0, 0]))))


class TestBuddyFlagOffPedal(TestBuddyFlagOff):
  PARAM = PREAP | PEDAL


class TestBuddyFlagOn(BuddyCase):
  def test_display_ids_allowed_on_bus_0_only(self):
    for addr in BUDDY_IDS:
      d = status_399(2) if addr != 0x659 else fake_659(2)
      self.assertTrue(self.tx(pkt(addr, d, 0)), hex(addr))
      for bus in (1, 2, 3):
        self.assertFalse(self.tx(pkt(addr, d, bus)), (hex(addr), bus))

  def test_control_frames_never_allowed(self):
    self.engage()
    for addr in NEVER_IDS:
      for bus in range(4):
        self.assertFalse(self.tx(pkt(addr, bytes(8), bus)), (hex(addr), bus))

  def test_existing_preap_tx_still_allowed(self):
    self.assertTrue(self.tx(pkt(0x214, bytes([1, 0, 0]))))
    self.assertFalse(self.tx(pkt(0x45, bytes([2]) + bytes(7))))   # stalk still cancel only

  def test_short_frames_blocked(self):
    self.assertFalse(self.tx(pkt(0x389, bytes(4), 0)))

  def test_399_active_needs_controls_allowed(self):
    for s in (0, 1, 2, 6, 8, 9):
      self.assertTrue(self.tx(pkt(0x399, status_399(s))), s)
    for s in (3, 4, 5):
      self.assertFalse(self.tx(pkt(0x399, status_399(s))), s)
    self.engage()
    for s in (3, 4, 5):
      self.assertTrue(self.tx(pkt(0x399, status_399(s))), s)

  def test_659_active_needs_controls_allowed(self):
    self.assertTrue(self.tx(pkt(0x659, fake_659(1))))
    self.assertTrue(self.tx(pkt(0x659, fake_659(2))))
    self.assertFalse(self.tx(pkt(0x659, fake_659(5))))
    self.assertFalse(self.tx(pkt(0x659, fake_659(2, speed_control=True))))
    self.engage()
    self.assertTrue(self.tx(pkt(0x659, fake_659(5, speed_control=True))))
    self.assertTrue(self.tx(pkt(0x659, fake_659(5))))

  def test_659_steering_and_pedal_bits_must_be_display_only(self):
    self.engage()
    self.assertTrue(self.tx(pkt(0x659, fake_659(5, steer=0x4000))))
    for steer in (0x0000, 0x4001, 0x3FFF, 0xC000, 0x4100, 0x7FFF):
      self.assertFalse(self.tx(pkt(0x659, fake_659(5, steer=steer))), hex(steer))
    self.assertFalse(self.tx(pkt(0x659, fake_659(5, pedal=True))))
    self.assertFalse(self.tx(pkt(0x659, fake_659(2, pedal=True))))

  def test_buddy_bit_with_ap1_bit_is_not_preap(self):
    # AP1 wins the dispatch: the Pre-AP Buddy list is never used, and AP1 never allows 0x659.
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, AP1 | BUDDY), 0)
    l.init_tests()
    l.set_controls_allowed(True)
    self.assertFalse(self.tx(pkt(0x659, fake_659(2))))
    for addr in (0x309, 0x3A9, 0x329, 0x369):
      self.assertFalse(self.tx(pkt(addr, bytes(8))), hex(addr))


class TestBuddyFlagOnPedal(BuddyCase):
  PARAM = PREAP | PEDAL | BUDDY

  def test_display_ids_allowed_with_pedal_rx_table(self):
    for addr in BUDDY_IDS:
      d = status_399(2) if addr != 0x659 else fake_659(2)
      self.assertTrue(self.tx(pkt(addr, d, 0)), hex(addr))
    self.assertFalse(self.tx(pkt(0x2B9, bytes(8))))


class TestAp1NeverAllowsFakeDas(unittest.TestCase):
  def test_ap1_blocks_659(self):
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, AP1), 0)
    l.init_tests()
    for allowed in (False, True):
      l.set_controls_allowed(allowed)
      for bus in range(4):
        self.assertFalse(bool(l.safety_tx_hook(pkt(0x659, fake_659(2), bus))), (bus, allowed))
