"""Unit tests for Bog to the Future flame-track trigger (no pyray).

Mirrors bogpilot-tesla bsm_flame_tracks.h FlameTrigger: 88 mph, post-BSM window of 2222 ms at or below 68 mph (longer
as the car speed nears 88 mph, up to 5 s), 3 s burn, flame height 0.55, toggle default ON.
"""
from __future__ import annotations
import math
import unittest

from openpilot.selfdrive.ui.onroad.bogpilot.flame_tracks_logic import (
  DURATION_MS,
  FLAME_HEIGHT_SCALE,
  BSM_FLAME_WINDOW_MAX_MS,
  BSM_FLAME_WINDOW_MS,
  MPH_TO_MS,
  TOGGLE_DEFAULT,
  TOGGLE_KEY,
  TRIGGER_SPEED_MS,
  TRIGGER_TOLERANCE_MS,
  FlameSideInput,
  FlameTrigger,
  flame_window_ms,
)

SLOW = 60.0 * MPH_TO_MS   # at or below 68 mph the window is the shortest one, 2222 ms


def _in(red: bool = False, status: bool = False, v: float = 0.0) -> FlameSideInput:
  return FlameSideInput(red_fill_shown=red, lead_status=status, lead_v=v)


class TestFlameConstants(unittest.TestCase):
  def test_trigger_is_88_mph(self):
    self.assertAlmostEqual(TRIGGER_SPEED_MS, 88.0 * 0.44704, places=5)
    self.assertAlmostEqual(MPH_TO_MS, 0.44704, places=5)

  def test_duration_and_window(self):
    self.assertEqual(DURATION_MS, 3000)
    self.assertEqual(BSM_FLAME_WINDOW_MS, 2222)   # shortest window
    self.assertEqual(BSM_FLAME_WINDOW_MAX_MS, 5000)   # longest window

  def test_flame_height_classic(self):
    self.assertAlmostEqual(FLAME_HEIGHT_SCALE, 0.55, places=5)

  def test_toggle_default_on(self):
    self.assertEqual(TOGGLE_KEY, "BSMFlameTracks")
    self.assertTrue(TOGGLE_DEFAULT)


class TestFlameTrigger(unittest.TestCase):
  def setUp(self):
    self.t = FlameTrigger()

  def test_no_fire_while_fill_shown(self):
    fast = 89.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_fires_on_fill_off_with_fast_lead(self):
    fast = 89.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, fast), _in()])
    self.t.update(100, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))
    self.assertFalse(self.t.active(1))
    self.assertAlmostEqual(self.t.progress(0, 100), 0.0, places=5)

  def test_fires_at_exactly_88(self):
    # 88 mph or faster, as in the film
    exact = 88.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, exact), _in()])
    self.t.update(100, True, [_in(False, True, exact), _in()])
    self.assertTrue(self.t.active(0))

  def test_fires_at_88_after_float32_rounding(self):
    import struct
    f32 = struct.unpack("f", struct.pack("f", 88.0 * MPH_TO_MS))[0]   # radar speeds arrive as float32
    for v in (f32, 87.99 * MPH_TO_MS):
      t = FlameTrigger()
      t.update(0, True, [_in(True, True, v), _in()])
      t.update(100, True, [_in(False, True, v), _in()])
      self.assertTrue(t.active(0), v)

  def test_no_fire_below_88(self):
    for mph in (87.0, 87.5, 87.95):
      t = FlameTrigger()
      t.update(0, True, [_in(True, True, mph * MPH_TO_MS), _in()])
      t.update(100, True, [_in(False, True, mph * MPH_TO_MS), _in()])
      self.assertFalse(t.any_active(), mph)

  def test_tolerance_is_tiny(self):
    self.assertAlmostEqual(TRIGGER_TOLERANCE_MS, 0.02 * MPH_TO_MS, places=9)

  def test_no_fire_without_lead_status(self):
    fast = 100.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, False, fast), _in()])
    self.t.update(100, True, [_in(False, False, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_grace_window_allows_late_speed(self):
    slow = 50.0 * MPH_TO_MS
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, slow), _in()], ego_v=SLOW)  # arm, but slow
    self.assertFalse(self.t.any_active())
    self.t.update(400, True, [_in(False, True, fast), _in()])  # well within BSM_FLAME_WINDOW_MS
    self.assertTrue(self.t.active(0))

  def test_window_expires(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)  # arm
    self.t.update(100 + BSM_FLAME_WINDOW_MS + 1, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_window_allows_2s_late_lead(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)
    self.t.update(100 + 2000, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))
    self.assertFalse(self.t.active(1))

  def test_window_rejects_2_4s_late_lead(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)
    self.t.update(100 + 2400, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_window_inclusive_at_2222_ms(self):
    # At or below 68 mph. now_ms <= arm_until_ms, so a lead at exactly 2222 ms after the falling edge still fires.
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)
    self.t.update(100 + 2222, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))

  def test_window_closed_at_2223_ms(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)
    self.t.update(100 + 2223, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_window_covers_2105_ms_event(self):
    # Recorded delay from left BSM falling edge to the first 88 mph or faster same-side lead.
    fast = 89.954 * MPH_TO_MS
    self.t.update(0, True, [_in(True), _in()])
    self.t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=SLOW)
    self.t.update(100 + 2105.903, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))
    self.assertFalse(self.t.active(1))

  def test_burn_ends_after_duration(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, fast), _in()])
    self.t.update(50, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))
    self.assertAlmostEqual(self.t.progress(0, 50 + 1500), 0.5, places=5)
    self.t.update(50 + DURATION_MS, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.active(0))
    self.assertEqual(self.t.progress(0, 50 + DURATION_MS), -1.0)

  def test_disabled_clears(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, fast), _in()])
    self.t.update(50, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))
    self.t.update(60, False, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())

  def test_right_side_independent(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(), _in(True, True, fast)])
    self.t.update(50, True, [_in(), _in(False, True, fast)])
    self.assertFalse(self.t.active(0))
    self.assertTrue(self.t.active(1))

  def test_rearm_requires_new_off_edge(self):
    fast = 90.0 * MPH_TO_MS
    self.t.update(0, True, [_in(True, True, fast), _in()])
    self.t.update(50, True, [_in(False, True, fast), _in()])
    self.t.update(50 + DURATION_MS, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())
    # still off + fast: no second burn without a new on->off edge
    self.t.update(50 + DURATION_MS + 100, True, [_in(False, True, fast), _in()])
    self.assertFalse(self.t.any_active())
    # new fill then off
    self.t.update(4000, True, [_in(True, True, fast), _in()])
    self.t.update(4100, True, [_in(False, True, fast), _in()])
    self.assertTrue(self.t.active(0))


MPH = MPH_TO_MS


class TestFlameWindowBySpeed(unittest.TestCase):
  """The arm window after the red fill turns off is 65 ft divided by (88 mph minus own speed), 2222 ms to 5000 ms."""

  def test_window_values_by_speed(self):
    for mph, want_ms in ((70, 2462.0), (72, 2770.0), (75, 3409.0), (77, 4029.0)):
      self.assertAlmostEqual(flame_window_ms(mph * MPH), want_ms, delta=2.0, msg=mph)

  def test_window_at_or_below_68_mph_is_unchanged(self):
    for mph in (0, 30, 55, 60, 65, 68):
      self.assertEqual(flame_window_ms(mph * MPH), 2222.0, mph)

  def test_window_unknown_speed_is_shortest(self):
    self.assertEqual(flame_window_ms(None), 2222.0)
    self.assertEqual(flame_window_ms(float("nan")), 2222.0)
    self.assertEqual(flame_window_ms(float("inf")), 2222.0)

  def test_window_clamps_at_5_s(self):
    for mph in (80, 85, 87.9, 88, 95, 120):
      self.assertEqual(flame_window_ms(mph * MPH), 5000.0, mph)
    self.assertEqual(flame_window_ms(88 * MPH - 1e-9), 5000.0)   # a hair under 88: huge, clamped
    self.assertLess(flame_window_ms(79 * MPH), 5000.0)   # just under the clamp
    self.assertGreater(flame_window_ms(79 * MPH), 4800.0)

  def test_window_never_shrinks_with_speed(self):
    ws = [flame_window_ms(m * MPH) for m in range(0, 100)]
    self.assertEqual(ws, sorted(ws))

  def _arm_at(self, ego_mph, late_ms, lead_mph=90.0):
    t = FlameTrigger()
    t.update(0, True, [_in(True), _in()], ego_v=ego_mph * MPH)
    t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=ego_mph * MPH)
    t.update(100 + late_ms, True, [_in(False, True, lead_mph * MPH), _in()], ego_v=ego_mph * MPH)
    return t.active(0)

  def test_70_mph_window(self):
    self.assertTrue(self._arm_at(70, 2400))
    self.assertFalse(self._arm_at(70, 2500))

  def test_75_mph_window(self):
    self.assertTrue(self._arm_at(75, 3400))
    self.assertFalse(self._arm_at(75, 3450))

  def test_77_mph_window(self):
    self.assertTrue(self._arm_at(77, 4000))
    self.assertFalse(self._arm_at(77, 4100))

  def test_68_mph_and_below_no_change(self):
    for mph in (68, 60, 40):
      self.assertTrue(self._arm_at(mph, 2222), mph)
      self.assertFalse(self._arm_at(mph, 2223), mph)

  def test_5_s_clamp_in_trigger(self):
    for mph in (80, 85, 90):
      self.assertTrue(self._arm_at(mph, 5000, lead_mph=95.0), mph)
      self.assertFalse(self._arm_at(mph, 5001, lead_mph=95.0), mph)

  def test_speed_read_when_fill_turns_off(self):
    # Speed at the off edge sets the window; speed later does not change it.
    t = FlameTrigger()
    t.update(0, True, [_in(True), _in()], ego_v=77 * MPH)
    t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=77 * MPH)
    t.update(100 + 3000, True, [_in(False, True, 90.0 * MPH), _in()], ego_v=50 * MPH)
    self.assertTrue(t.active(0))
    t = FlameTrigger()
    t.update(0, True, [_in(True), _in()], ego_v=60 * MPH)
    t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=60 * MPH)
    t.update(100 + 3000, True, [_in(False, True, 90.0 * MPH), _in()], ego_v=77 * MPH)
    self.assertFalse(t.active(0))

  def test_unknown_speed_uses_shortest_window(self):
    t = FlameTrigger()
    t.update(0, True, [_in(True), _in()])
    t.update(100, True, [_in(False, True, 0.0), _in()])
    t.update(100 + 2300, True, [_in(False, True, 90.0 * MPH), _in()])
    self.assertFalse(t.active(0))

  def test_still_needs_88_or_faster_and_a_new_fill_off_edge(self):
    self.assertTrue(self._arm_at(77, 3000, lead_mph=88.0))
    self.assertFalse(self._arm_at(77, 3000, lead_mph=87.0))
    t = FlameTrigger()
    t.update(0, True, [_in(False, True, 90.0 * MPH), _in()], ego_v=77 * MPH)   # fast lead but no fill edge
    t.update(3000, True, [_in(False, True, 90.0 * MPH), _in()], ego_v=77 * MPH)
    self.assertFalse(t.any_active())

  def test_new_fill_cancels_longer_window(self):
    t = FlameTrigger()
    t.update(0, True, [_in(True), _in()], ego_v=77 * MPH)
    t.update(100, True, [_in(False, True, 0.0), _in()], ego_v=77 * MPH)
    t.update(1000, True, [_in(True, True, 0.0), _in()], ego_v=77 * MPH)    # fill returns: disarmed
    t.update(3000, True, [_in(True, True, 90.0 * MPH), _in()], ego_v=77 * MPH)
    self.assertFalse(t.any_active())


if __name__ == "__main__":
  unittest.main()
