#!/usr/bin/env python3
"""BogPilot AP1 / Pre-AP safety, lateral stage 2: lateral-jerk bound on the change between ANGLE commands, and the real-time
message count at 50 Hz. Raw-wire tests, no DBC.

The bound is the stock lateral-jerk limit (3.0 m/s^3 + 9.81 * 0.06) through the legacy Model S vehicle model (steer ratio 15,
wheelbase 2.959, slip factor -0.0005666), at 1 m/s below the slowest recent speed, floored at 1 m/s, divided by 50 Hz, plus one
CAN count, the same in both directions. Expected values are computed here, independently of the C code (in float32 and float64;
the speeds used are ones where both agree).
"""
import math
import re
import unittest
from pathlib import Path

import numpy as np

from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_lateral_limits_stage1 import AP1, PREAP, MPH, Base

l = libsafety_py.libsafety
MAX_LAT_JERK = 3.0 + 9.81 * 0.06
SLIP, RATIO, WB = -0.0005666, 15.0, 2.959
HZ = 50
MODES = Path(__file__).resolve().parents[1] / "modes"


def allowance_can(speed, dtype=float):
  """Largest change (1/10 deg) from the last ANGLE command the jerk bound accepts at this decoded speed."""
  f = dtype
  fs = max(f(speed) - f(1.0), f(1.0))
  cf = f(1.0) / (f(1.0) - f(SLIP) * fs * fs) / f(WB)
  rate = f(MAX_LAT_JERK) / (fs * fs) * f(RATIO) / cf * f(57.29577951308232)
  return int(f(rate) / f(HZ) * f(10) + f(1.0))


def angle_deg_per_s(speed):
  fs = max(speed - 1.0, 1.0)
  cf = 1. / (1. - SLIP * fs * fs) / WB
  return math.degrees(MAX_LAT_JERK / (fs * fs) * RATIO / cf)


class JerkMixin:
  def start(self, mph, wheel_deg=0.0):
    speed = self.setup_car(mph * MPH, wheel_deg)
    a64, a32 = allowance_can(speed), allowance_can(speed, np.float32)
    if a64 != a32:
      self.skipTest(f"float32/float64 edge at {mph} mph")
    return speed, a64

  def test_known_ceilings(self):
    # deg/s at the panda's fudged speed, before the one-count allowance: about 51 / 21 / 13 at 15 / 25 / 35 m/s
    for v, expect in ((15.0, 51.7), (25.0, 21.0), (35.0, 13.1)):
      self.assertAlmostEqual(angle_deg_per_s(v), expect, delta=0.2)

  def test_step_up_to_the_allowance_passes_one_more_fails(self):
    for mph in (34, 45, 56, 67, 78):
      for sign in (1, -1):
        for direction in (1, -1):       # away from centre and back toward it: the bound is symmetric
          _, a = self.start(mph, sign * 5.0)
          ref = sign * 50
          l.set_desired_angle_last(ref)
          self.assertTrue(self.tx(ref + direction * sign * a), (mph, sign, direction, a))
          _, a = self.start(mph, sign * 5.0)
          l.set_desired_angle_last(ref)
          self.assertFalse(self.tx(ref + direction * sign * (a + 1)), (mph, sign, direction, a))

  def test_bound_is_tighter_than_the_tables_at_speed(self):
    # tables at >= 17 m/s allow 2.5 deg up / 4.5 deg down per frame (26 / 46 counts); the jerk bound allows a few counts
    for mph in (40, 60, 75):
      _, a = self.start(mph, 5.0)
      self.assertLess(a, 26)
      l.set_desired_angle_last(50)
      self.assertFalse(self.tx(50 + 20))

  def test_tables_still_bind_at_low_speed(self):
    # at 5 mph the jerk bound allows far more than the 8 deg up table; a 12 deg step is still refused by the table
    _, a = self.start(5, 0.0)
    self.assertGreater(a, 120)
    l.set_desired_angle_last(0)
    self.assertFalse(self.tx(120))

  def test_violation_puts_the_reference_back_on_the_wheel(self):
    _, a = self.start(60, 3.0)
    l.set_desired_angle_last(100)
    self.assertFalse(self.tx(100 + a + 5))
    self.assertEqual(l.get_desired_angle_last(), 30)

  def test_steady_50hz_stream_passes_and_a_flood_is_refused(self):
    self.start(60, 2.0)
    t0 = 1_000_000
    for i in range(150):              # 3 s at 50 Hz, constant angle
      l.set_timer(t0 + i * 20_000)
      self.assertTrue(self.tx(20), i)
    t = t0 + 150 * 20_000 + 300_000
    l.set_timer(t)
    results = [self.tx(20) for _ in range(30)]   # 30 frames in the same instant
    self.assertTrue(all(results[:17]))
    self.assertFalse(all(results))

  def test_none_frames_are_not_rate_checked(self):
    self.start(75, 40.0)
    l.set_desired_angle_last(0)
    self.assertTrue(self.tx(400, ctype=0))

  def test_frequency_is_50hz_in_both_modes(self):
    for name in ("tesla_ap1.h", "tesla_preap.h"):
      txt = (MODES / name).read_text()
      self.assertIsNotNone(re.search(r"\.frequency = 50U", txt), name)
      self.assertIsNone(re.search(r"\.frequency = 20U", txt), name)


class TestTeslaAp1LateralJerk(Base, JerkMixin):
  PARAM = AP1


class TestTeslaPreapLateralJerk(Base, JerkMixin):
  PARAM = PREAP


if __name__ == "__main__":
  unittest.main()
