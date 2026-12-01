#!/usr/bin/env python3
"""Pre-AP Comma Pedal GAS_SENSOR (0x552) integrity in the panda (tesla_preap.h tesla_preap_pedal_integrity / _valid).

The pedal sends byte 4 = STATE << 4 | IDX (+1 per frame, mod 16) and byte 5 = byte sum of the address bytes and bytes 0-4.
- A frame with a wrong checksum makes the pedal invalid at once, until a frame with a good checksum, and never drives gas_pressed.
- Counter errors use the generic rx-check tolerance: +1 per frame whose IDX is not the last one plus one, -1 per frame that is,
  clamped to 0..MAX_WRONG_COUNTERS (5); the pedal is invalid at 5.
- While invalid, every enabled GAS_COMMAND (0x551) is blocked; idle commands and steering are not affected.
- Only the latched pedal bus is checked; init resets everything (invalid until the first good frame).
"""
import unittest

from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_preap import PEDAL, PREAP, SAFETY_TESLA, PreapCase, pedal_cmd, pedal_sensor, steer

l = libsafety_py.libsafety
MAX_WRONG_COUNTERS = 5


class PedalIntegrityCase(PreapCase):
  PARAM = PREAP | PEDAL

  def setUp(self):
    super().setUp()
    self.idx = 0

  def good(self, val=0, n=1):
    for _ in range(n):
      self.idx = (self.idx + 1) % 16
      self.assertTrue(l.safety_rx_hook(pedal_sensor(val, idx=self.idx)))

  def enabled_ok(self):
    return self.tx(pedal_cmd(300, True))


class TestPedalIntegrity(PedalIntegrityCase):
  def test_valid_stream_allows_the_pedal(self):
    self.good(n=20)
    self.engage()
    self.assertTrue(self.enabled_ok())

  def test_invalid_until_the_first_good_frame_after_init(self):
    self.assertEqual(l.set_safety_hooks(SAFETY_TESLA, self.PARAM), 0)
    l.init_tests()
    l.set_timer(self.t)
    l.set_controls_allowed(True)
    self.assertFalse(self.enabled_ok(), "no 0x552 since init: invalid")
    self.good(n=1)
    self.assertTrue(self.enabled_ok())

  def test_bad_checksum_blocks_at_once_and_a_good_frame_restores(self):
    self.good(n=10)
    self.engage()
    self.assertTrue(self.enabled_ok())
    self.idx = (self.idx + 1) % 16
    self.assertTrue(l.safety_rx_hook(pedal_sensor(0, idx=self.idx, checksum=0x00)))
    self.assertFalse(self.enabled_ok())
    self.assertTrue(self.tx(pedal_cmd(0, False)), "idle commands still go out")
    self.assertTrue(self.tx(steer(0)), "steering is not affected")
    self.assertTrue(l.get_controls_allowed())
    self.good(n=1)   # skipped one counter value (the bad frame did not count): one counter error, below the limit
    self.assertTrue(self.enabled_ok())

  def test_every_wrong_checksum_value_is_rejected(self):
    self.good(n=10)
    self.engage()
    for ck in range(256):
      self.idx = (self.idx + 1) % 16
      right = (0x05 + 0x52 + self.idx) & 0xFF   # bytes 0-3 are 0 for a reading of 0, byte 4 is the counter
      l.safety_rx_hook(pedal_sensor(0, idx=self.idx, checksum=ck))
      self.assertEqual(self.enabled_ok(), ck == right, ck)
      self.good(n=MAX_WRONG_COUNTERS)   # recover before the next value

  def test_bad_checksum_frame_never_drives_gas_pressed(self):
    self.good(n=10)
    self.engage()
    self.idx = (self.idx + 1) % 16
    l.safety_rx_hook(pedal_sensor(900, idx=self.idx, checksum=0x00))   # would be a press if it were trusted
    self.good(val=0, n=1)
    self.assertTrue(self.enabled_ok())

  def test_stuck_counter_blocks_after_the_tolerance(self):
    self.good(n=10)
    self.engage()
    for n in range(1, MAX_WRONG_COUNTERS + 1):
      self.assertTrue(l.safety_rx_hook(pedal_sensor(0, idx=self.idx)))   # same IDX again, checksum still valid
      self.assertEqual(self.enabled_ok(), n < MAX_WRONG_COUNTERS, n)
    self.assertTrue(self.tx(steer(0)))
    self.assertTrue(l.get_controls_allowed())

  def test_counter_recovers_one_step_per_good_frame(self):
    self.good(n=10)
    self.engage()
    for _ in range(MAX_WRONG_COUNTERS + 3):   # saturates at 5, not 8
      l.safety_rx_hook(pedal_sensor(0, idx=self.idx))
    self.assertFalse(self.enabled_ok())
    self.good(n=1)   # 5 -> 4
    self.assertTrue(self.enabled_ok())

  def test_isolated_skips_are_tolerated(self):
    """Real logs: a pedal that misses one send at start-up (counter +2) a few times, seconds apart."""
    self.good(n=10)
    self.engage()
    for _ in range(10):
      self.idx = (self.idx + 2) % 16
      l.safety_rx_hook(pedal_sensor(0, idx=self.idx))
      self.assertTrue(self.enabled_ok())
      self.good(n=3)
      self.assertTrue(self.enabled_ok())

  def test_repeated_skips_close_together_block(self):
    self.good(n=10)
    self.engage()
    for _ in range(MAX_WRONG_COUNTERS):
      self.idx = (self.idx + 2) % 16
      l.safety_rx_hook(pedal_sensor(0, idx=self.idx))
    self.assertFalse(self.enabled_ok())

  def test_counter_wraps_15_to_0(self):
    self.idx = 13
    self.good(n=40)
    self.engage()
    self.assertTrue(self.enabled_ok())

  def test_state_nibble_does_not_change_the_counter_or_checksum(self):
    self.good(n=10)
    self.engage()
    for st in range(16):
      self.idx = (self.idx + 1) % 16
      self.assertTrue(l.safety_rx_hook(pedal_sensor(0, idx=self.idx, state=st)))
      self.assertTrue(self.enabled_ok(), st)

  def test_wrong_length_is_not_a_pedal_frame(self):
    self.good(n=10)
    self.engage()
    l.safety_rx_hook(libsafety_py.make_CANPacket(0x552, 0, bytes(5)))
    self.assertTrue(self.enabled_ok(), "a 5-byte frame does not match the 0x552 entry and is not read")

  def test_the_other_bus_is_not_checked(self):
    self.good(n=10)
    self.engage()
    for _ in range(10):
      l.safety_rx_hook(pedal_sensor(0, bus=2, idx=3, checksum=0x00))
    self.assertTrue(self.enabled_ok(), "only the latched bus (0) is the pedal")

  def test_gas_press_still_blocks_on_a_valid_frame(self):
    self.good(n=10)
    self.engage()
    self.good(val=700, n=2)
    self.assertFalse(self.enabled_ok())
    self.good(val=0, n=2)
    self.assertTrue(self.enabled_ok())


class TestPedalIntegrityWithoutPedalFlag(PreapCase):
  PARAM = PREAP

  def test_no_pedal_flag_still_never_sends_the_pedal(self):
    for _ in range(10):
      l.safety_rx_hook(pedal_sensor(0))
    self.engage()
    self.assertFalse(self.tx(pedal_cmd(300, True)))


if __name__ == "__main__":
  unittest.main()
