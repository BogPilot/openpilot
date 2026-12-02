#!/usr/bin/env python3
"""BogPilot AP1 / Pre-AP safety: every steering session starts from the measured wheel.

While openpilot is not steering (NONE frames, or no ANGLE frame for 250 ms) the rate reference follows the measured wheel
(EPAS_sysStatus), as it already did while disengaged. While openpilot is steering it stays on the last command, unchanged.
Raw-wire tests, no DBC.
"""
import unittest

from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_tesla_lateral_limits_stage1 import AP1, PREAP, MPH, Base, epas
from opendbc.safety.tests.test_tesla_lateral_jerk_stage2 import allowance_can

l = libsafety_py.libsafety
T0 = 2_000_000


class SessionStartMixin:
  def start(self, wheel_deg):
    speed = self.setup_car(60 * MPH, wheel_deg)
    a = allowance_can(speed)
    self.assertLess(a, 10)            # at 60 mph one jerk step is under 1 deg, so the cases below are decided by the reference
    return a

  def test_none_frame_leaves_the_reference_on_the_wheel(self):
    self.start(2.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(20, ctype=0))
    self.assertTrue(l.safety_rx_hook(epas(3.0)))        # the driver turned the wheel 1 deg after the NONE frame
    self.assertEqual(l.get_desired_angle_last(), 30)
    l.set_timer(T0 + 20_000)
    self.assertTrue(self.tx(30))                         # first ANGLE frame at the wheel

  def test_none_frame_with_an_older_wheel_angle_does_not_move_the_reference(self):
    # the panda already has the newer EPAS frame when the host NONE frame (built from the older one) arrives
    self.start(2.0)
    self.assertTrue(l.safety_rx_hook(epas(3.0)))
    l.set_timer(T0)
    self.assertTrue(self.tx(20, ctype=0))
    self.assertEqual(l.get_desired_angle_last(), 30)
    l.set_timer(T0 + 20_000)
    self.assertTrue(self.tx(30))

  def test_first_angle_frame_far_from_the_wheel_is_still_refused(self):
    a = self.start(2.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(20, ctype=0))
    l.set_timer(T0 + 20_000)
    self.assertFalse(self.tx(20 + a + 1))

  def test_session_after_a_gap_starts_from_the_wheel(self):
    self.start(5.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(50))                         # last ANGLE frame of the previous session
    l.set_timer(T0 + 300_000)                            # no 0x488 for 300 ms
    self.assertTrue(l.safety_rx_hook(epas(8.0)))
    self.assertEqual(l.get_desired_angle_last(), 80)
    self.assertTrue(self.tx(80))

  def test_while_steering_the_reference_stays_on_the_last_command(self):
    a = self.start(5.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(50))
    l.set_timer(T0 + 20_000)
    self.assertTrue(l.safety_rx_hook(epas(8.0)))         # wheel reported away from the command mid-session
    self.assertEqual(l.get_desired_angle_last(), 50)
    self.assertFalse(self.tx(80))                        # still one jerk step from the last command, not from the wheel
    self.setup_car(60 * MPH, 5.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(50))
    l.set_timer(T0 + 20_000)
    self.assertTrue(l.safety_rx_hook(epas(8.0)))
    self.assertTrue(self.tx(50 + a))

  def test_gap_threshold_is_250_ms(self):
    for gap, resync in ((240_000, False), (260_000, True)):
      self.start(5.0)
      l.set_timer(T0)
      self.assertTrue(self.tx(50))
      l.set_timer(T0 + gap)
      self.assertTrue(l.safety_rx_hook(epas(8.0)))
      self.assertEqual(l.get_desired_angle_last(), 80 if resync else 50, gap)


  def test_first_frame_may_start_from_the_previous_wheel_sample(self):
    # the car side built the frame from the EPAS sample before the latest one the panda has (0x370 is 25 Hz)
    a = self.start(2.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(20, ctype=0))
    self.assertTrue(l.safety_rx_hook(epas(4.0)))         # fast wheel: 2 deg in one EPAS frame
    l.set_timer(T0 + 20_000)
    self.assertTrue(self.tx(20))

  def test_first_frame_two_samples_old_is_refused(self):
    a = self.start(0.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(0, ctype=0))
    self.assertTrue(l.safety_rx_hook(epas(2.0)))
    self.assertTrue(l.safety_rx_hook(epas(4.0)))
    l.set_timer(T0 + 20_000)
    self.assertFalse(self.tx(0))                         # only the latest two samples count
    self.assertLess(a, 20)

  def test_previous_sample_not_used_while_steering(self):
    a = self.start(5.0)
    l.set_timer(T0)
    self.assertTrue(self.tx(50))                         # steering at 5 deg
    self.assertTrue(l.safety_rx_hook(epas(1.0)))
    self.assertTrue(l.safety_rx_hook(epas(9.0)))         # previous sample 1 deg, latest 9 deg
    l.set_timer(T0 + 20_000)
    self.assertEqual(l.get_desired_angle_last(), 50)
    self.assertFalse(self.tx(10))                        # near the previous sample, but mid-session the reference is 5 deg
    self.assertLess(a, 40)

class TestTeslaAp1AngleSessionStart(Base, SessionStartMixin):
  PARAM = AP1


class TestTeslaPreapAngleSessionStart(Base, SessionStartMixin):
  PARAM = PREAP


if __name__ == "__main__":
  unittest.main()
