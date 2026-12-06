"""The crash-log marker is looked for once a second, not on every alert frame; the alert itself is unchanged."""
from types import SimpleNamespace
import unittest

from openpilot.selfdrive.ui.tests.test_phase2_driver_alerts import m, FakeStore, FakePlanSM, cs

CRASH = "openpilot.system.bogpilot.crash_log"


class FakeCrashLog:
  def __init__(self):
    self.present = False
    self.calls = 0
    self.raises = False

  def error_log_present(self):
    self.calls += 1
    if self.raises:
      raise OSError("disk")
    return self.present


def crashed(requests):
  return ("OpenpilotCrashed", None) in requests


class TestErrorLogPoll(unittest.TestCase):
  def setUp(self):
    self.fake = FakeCrashLog()
    self._old = m._MODULES.get(CRASH)
    m._MODULES[CRASH] = self.fake
    self.rt = m.DriverAlertRuntime(None, FakeStore(), FakePlanSM())

  def tearDown(self):
    if self._old is None:
      m._MODULES.pop(CRASH, None)
    else:
      m._MODULES[CRASH] = self._old

  def frame(self, now, **kw):
    return self.rt.update(cs(), now, True, **kw)

  def test_first_frame_reads_the_file_at_once(self):
    self.fake.present = True
    self.assertTrue(crashed(self.frame(10.0)))
    self.assertEqual(self.fake.calls, 1)

  def test_twenty_hz_for_ten_seconds_reads_about_once_a_second(self):
    for i in range(200):
      self.frame(10.0 + i * 0.05)
    self.assertLessEqual(self.fake.calls, 11)
    self.assertGreaterEqual(self.fake.calls, 9)

  def test_crash_marker_is_seen_within_one_poll_period_and_stays(self):
    self.frame(10.0)
    self.fake.present = True
    seen_at = None
    for i in range(1, 60):
      now = 10.0 + i * 0.05
      if crashed(self.frame(now)):
        seen_at = now - 10.0
        break
    self.assertIsNotNone(seen_at)
    self.assertLessEqual(seen_at, m.ERROR_LOG_POLL_S + 1e-9)
    for i in range(20):
      self.assertTrue(crashed(self.frame(11.5 + i * 0.05)))

  def test_marker_removed_clears_within_one_poll_period(self):
    self.fake.present = True
    self.assertTrue(crashed(self.frame(10.0)))
    self.fake.present = False
    self.assertFalse(crashed(self.frame(10.0 + m.ERROR_LOG_POLL_S)))

  def test_a_down_process_alerts_at_once_without_the_file(self):
    self.frame(10.0)
    self.assertTrue(crashed(self.frame(10.05, not_running=True)))

  def test_explicit_value_is_never_cached_and_does_not_touch_the_file(self):
    self.assertTrue(crashed(self.frame(10.0, error_log=True)))
    self.assertFalse(crashed(self.frame(10.05, error_log=False)))
    self.assertEqual(self.fake.calls, 0)

  def test_clock_stepping_back_reads_again(self):
    self.frame(100.0)
    self.fake.present = True
    self.assertTrue(crashed(self.frame(5.0)))
    self.assertEqual(self.fake.calls, 2)

  def test_read_error_means_no_crash_and_retries_next_period(self):
    self.fake.raises = True
    self.assertFalse(crashed(self.frame(10.0)))
    self.fake.raises = False
    self.fake.present = True
    self.assertFalse(crashed(self.frame(10.5)))
    self.assertTrue(crashed(self.frame(11.0)))


if __name__ == "__main__":
  unittest.main()
