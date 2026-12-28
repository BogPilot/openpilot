"""No-GPS chime: trigger logic, the UI request file, and soundd playback that never disturbs driving alerts."""
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_chime as C


class TestTrigger(unittest.TestCase):
  def feed(self, chime, steps, drive_start=0.0, onroad=True):
    return [t for t, shown in steps if chime.update(shown, onroad, t, drive_start)]

  def test_silent_when_icon_appears_in_first_minute(self):
    ch = C.NoGpsChime()
    fired = self.feed(ch, [(t / 10, t >= 20) for t in range(0, 3000)])   # appears at 2 s, stays up (GPS never locks)
    self.assertEqual(fired, [])

  def test_chimes_once_when_icon_appears_after_60s(self):
    ch = C.NoGpsChime()
    fired = self.feed(ch, [(t / 10, t >= 900) for t in range(0, 1500)])  # appears at 90 s
    self.assertEqual(fired, [90.0])

  def test_exactly_60s_is_silent_just_after_chimes(self):
    ch = C.NoGpsChime()
    self.assertEqual(self.feed(ch, [(59.0, False), (60.0, True)]), [])
    ch = C.NoGpsChime()
    self.assertEqual(self.feed(ch, [(59.0, False), (60.1, True)]), [60.1])

  def test_once_per_dropout(self):
    ch = C.NoGpsChime()
    steps = []
    for t in range(0, 3000):
      tt = t / 10
      shown = (100 <= tt < 120) or (200 <= tt < 230) or (30 <= tt < 40)
      steps.append((tt, shown))
    self.assertEqual(self.feed(ch, steps), [100.0, 200.0])   # early dropout silent, two later dropouts chime once each

  def test_drive_start_offset_and_new_drive(self):
    ch = C.NoGpsChime()
    # drive started at t=500: icon at 550 is 50 s in -> silent
    self.assertEqual(self.feed(ch, [(540.0, False), (550.0, True), (700.0, True)], drive_start=500.0), [])
    # next drive starts at 800: icon still shown from before is not a new appearance
    self.assertEqual(self.feed(ch, [(800.0, False), (870.0, True)], drive_start=800.0), [870.0])

  def test_offroad_resets(self):
    ch = C.NoGpsChime()
    ch.update(True, True, 100.0, 0.0)
    self.assertFalse(ch.update(True, False, 101.0, 0.0))
    self.assertFalse(ch.update(False, True, 102.0, 0.0))


class TestRequestFile(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.env = mock.patch.dict(os.environ, {"BOGPILOT_PARAMS_DIR": self.tmp.name})
    self.env.start()

  def tearDown(self):
    self.env.stop()
    self.tmp.cleanup()

  def test_counter_increments(self):
    self.assertEqual(C.read_request(), 0)
    C.request_chime()
    C.request_chime()
    self.assertEqual(C.read_request(), 2)


class TestSoundd(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.env = mock.patch.dict(os.environ, {"BOGPILOT_PARAMS_DIR": self.tmp.name})
    self.env.start()
    from openpilot.selfdrive.ui import soundd
    self.sd = soundd
    self.s = soundd.Soundd()

  def tearDown(self):
    self.env.stop()
    self.tmp.cleanup()

  def chime_samples(self, frames=4096):
    return self.s.get_sound_data(frames)

  def test_request_plays_pre_alert_once_when_idle(self):
    A = self.sd.AudibleAlert
    self.assertFalse(np.any(self.chime_samples()))
    C.request_chime()
    self.s._bp_update_chime(10.0)
    self.assertTrue(self.s._bp_chime_active)
    out = []
    for _ in range(200):
      out.append(self.chime_samples())
      if not self.s._bp_chime_active:
        break
    played = np.concatenate(out)
    ref = self.s.loaded_sounds[A.preAlert] * self.s._bp_ambient_volume
    np.testing.assert_allclose(played[:len(ref)], ref, rtol=1e-6)
    self.assertFalse(np.any(played[len(ref):]))
    self.assertFalse(np.any(self.chime_samples()))          # plays once, no repeat
    self.assertEqual(self.s.current_alert, A.none)

  def test_never_interrupts_a_driving_alert(self):
    A = self.sd.AudibleAlert
    self.s.update_alert(A.warningSoft)
    before = (self.s.current_alert, self.s.current_sound_frame)
    C.request_chime()
    self.s._bp_update_chime(10.0)
    self.assertFalse(self.s._bp_chime_active)
    self.assertTrue(self.s._bp_chime_pending)
    self.assertEqual((self.s.current_alert, self.s.current_sound_frame), before)
    alert_out = self.s.get_sound_data(4096)
    self.assertTrue(np.any(alert_out))
    self.assertEqual(self.s.current_alert, A.warningSoft)
    # alert ends -> the pending chime plays afterwards
    self.s.update_alert(A.none)
    for _ in range(50):
      self.s.get_sound_data(4096)
      if self.s.current_alert == A.none:
        break
    self.s._bp_update_chime(20.0)
    self.assertTrue(self.s._bp_chime_active)

  def test_driving_alert_cuts_the_chime_not_vice_versa(self):
    A = self.sd.AudibleAlert
    C.request_chime()
    self.s._bp_update_chime(10.0)
    self.chime_samples(100)
    self.s.update_alert(A.engage)
    self.assertFalse(self.s._bp_chime_active)
    self.assertEqual(self.s.current_alert, A.engage)
    self.assertEqual(self.s.current_sound_frame, 0)

  def test_volume_row_controls_chime_only(self):
    A = self.sd.AudibleAlert
    d = self.tmp.name
    open(os.path.join(d, "AlertVolumeControl"), "w").write("1")
    open(os.path.join(d, "NoGpsChimeVolume"), "w").write("0")
    self.s._bp_reload_volumes()
    self.assertEqual(self.s._bp_chime_volume(), 0.0)
    C.request_chime()
    self.s._bp_update_chime(10.0)
    self.assertFalse(self.s._bp_chime_active)               # muted
    open(os.path.join(d, "NoGpsChimeVolume"), "w").write("50")
    self.s._bp_reload_volumes()
    self.assertAlmostEqual(self.s._bp_chime_volume(), 0.5)
    # regular preAlert keeps its own volume path (ambient here, unchanged by NoGpsChimeVolume)
    self.s.update_alert(A.preAlert)
    self.assertEqual(self.s.current_alert, A.preAlert)
    self.assertNotIn(A.preAlert, self.s._VOLUME_ALERT_KEYS if hasattr(self.s, "_VOLUME_ALERT_KEYS") else {})
    self.assertNotIn(A.preAlert, self.sd._VOLUME_ALERT_KEYS)

  def test_old_request_not_replayed_at_soundd_start(self):
    C.request_chime()
    s2 = self.sd.Soundd()
    s2._bp_update_chime(10.0)
    self.assertFalse(s2._bp_chime_active)


if __name__ == "__main__":
  unittest.main()
