"""Replay of recorded passes through the flame trigger (synthetic values, 20 frames per second).

Each case has the speeds and delays of a pass seen on the road: the red fill on a side turns off, then the radar first sees
the passing car some seconds later, already at 88 mph or faster. Two passes fired with the old fixed 2.222 s window; four did not.
The new speed-dependent window fires all six. No route, time of day or place is stored here.
"""
from __future__ import annotations
import unittest

from openpilot.selfdrive.ui.onroad.bogpilot.flame_tracks_logic import MPH_TO_MS, FlameSideInput, FlameTrigger

FRAME_MS = 50.0
FILL_OFF_MS = 1000.0

# (name, own speed mph, passing car mph, seconds from fill off to the radar first seeing the car)
FIRED_BEFORE = (
  ("fast pass, left, 97 mph", 76.8, 96.8, 2.04),
  ("fast pass, car already at 88 mph or faster when the fill turns off", 77.3, 96.6, 0.0),
)
MISSED_BEFORE = (
  ("left, 90 mph, 0.04 s after the old window closed", 77.3, 90.4, 2.26),
  ("right, 88 mph, about 1 s after the old window closed", 77.4, 88.1, 3.20),
  ("left, 88 mph, 3.6 s after the fill", 77.0, 88.1, 3.57),
  ("left, 89 mph, 0.2 s after the old window closed", 75.3, 89.0, 2.40),
)


def replay(ego_mph: float, lead_mph: float, lag_s: float, use_speed: bool, side: int = 0) -> bool:
  """True if a flame starts on `side` at any frame."""
  trig = FlameTrigger()
  ego = ego_mph * MPH_TO_MS if use_speed else None
  seen_at = FILL_OFF_MS + lag_s * 1000.0
  started = False
  t = 0.0
  while t <= FILL_OFF_MS + 7000.0:
    red = t < FILL_OFF_MS
    lead = t >= seen_at
    inp = [FlameSideInput(), FlameSideInput()]
    inp[side] = FlameSideInput(red_fill_shown=red, lead_status=lead, lead_v=lead_mph * MPH_TO_MS if lead else 0.0)
    trig.update(t, True, inp, ego)
    started = started or trig.active(side)
    t += FRAME_MS
  return started


class TestFlameWindowReplay(unittest.TestCase):
  def test_passes_that_fired_still_fire(self):
    for name, ego, lead, lag in FIRED_BEFORE:
      for side in (0, 1):
        self.assertTrue(replay(ego, lead, lag, use_speed=False, side=side), name)   # old fixed window
        self.assertTrue(replay(ego, lead, lag, use_speed=True, side=side), name)    # new window

  def test_passes_that_were_missed_did_not_fire_with_the_fixed_window(self):
    for name, ego, lead, lag in MISSED_BEFORE:
      self.assertFalse(replay(ego, lead, lag, use_speed=False), name)

  def test_passes_that_were_missed_now_fire(self):
    for name, ego, lead, lag in MISSED_BEFORE:
      for side in (0, 1):
        self.assertTrue(replay(ego, lead, lag, use_speed=True, side=side), name)

  def test_no_new_flames_where_there_was_no_pass(self):
    # Car at 88 mph or faster first seen far too long after the fill turned off: still no flame.
    self.assertFalse(replay(77.3, 90.4, 5.5, use_speed=True))
    # 28 mph street driving: a fast car long after the fill is not a flame.
    self.assertFalse(replay(28.0, 95.0, 2.6, use_speed=True))
    # Below 88 mph: no flame at any delay.
    self.assertFalse(replay(77.3, 87.0, 2.0, use_speed=True))
    self.assertFalse(replay(77.3, 80.0, 1.0, use_speed=True))

  def test_exactly_88_mph_pass_fires(self):
    self.assertTrue(replay(77.3, 88.0, 2.0, use_speed=True))
    self.assertTrue(replay(77.3, 88.0, 3.5, use_speed=True))

  def test_own_speed_at_or_above_88_uses_the_longest_window(self):
    self.assertTrue(replay(88.0, 95.0, 4.9, use_speed=True))
    self.assertFalse(replay(88.0, 95.0, 5.2, use_speed=True))
    self.assertTrue(replay(92.0, 95.0, 4.9, use_speed=True))

  def test_slow_own_speed_keeps_the_old_window(self):
    # At 60 mph a pass at 88 mph or faster closes fast; a late arrival 2.4 s after the fill is still not a flame.
    self.assertFalse(replay(60.0, 90.0, 2.4, use_speed=True))
    self.assertTrue(replay(60.0, 90.0, 2.1, use_speed=True))


if __name__ == "__main__":
  unittest.main()
