import unittest
from pathlib import Path
from types import SimpleNamespace

from openpilot.selfdrive.selfdrived.cruise_chimes import (
  BRAND, PARAM_KEY, CruiseChimeRuntime, chimes_allowed, long_only_edge, tesla_ap1_visible)


class TestCruiseChimes(unittest.TestCase):
  def test_param_key_and_default(self):
    self.assertEqual(PARAM_KEY, "CruiseEngageDisengageChimes")
    self.assertTrue(chimes_allowed("toyota"))
    self.assertTrue(chimes_allowed("tesla"))
    self.assertTrue(chimes_allowed(None))
    self.assertTrue(chimes_allowed(BRAND))
    self.assertTrue(chimes_allowed(BRAND, enabled=True))
    self.assertFalse(chimes_allowed(BRAND, enabled=False))
    # other brands ignore the tesla toggle
    self.assertTrue(chimes_allowed("toyota", enabled=False))

  def test_reader_used_only_for_tesla_ap1(self):
    calls = []

    def reader():
      calls.append(1)
      return False

    self.assertFalse(chimes_allowed(BRAND, reader=reader))
    self.assertTrue(chimes_allowed("honda", reader=reader))
    self.assertEqual(len(calls), 1)

  def test_long_only_edges(self):
    # rise: long drops, steering stays
    self.assertEqual(long_only_edge(False, True, True, BRAND, enabled=True), "disengage")
    # fall: long returns
    self.assertEqual(long_only_edge(True, False, True, BRAND, enabled=True), "engage")
    # steady
    self.assertIsNone(long_only_edge(False, False, True, BRAND, enabled=True))
    self.assertIsNone(long_only_edge(True, True, True, BRAND, enabled=True))

  def test_long_only_skipped_when_toggle_off_or_not_tesla(self):
    self.assertIsNone(long_only_edge(False, True, True, BRAND, enabled=False))
    self.assertIsNone(long_only_edge(False, True, True, "toyota", enabled=True))
    self.assertIsNone(long_only_edge(False, True, True, None, enabled=True))

  def test_long_only_skipped_when_openpilot_drops_or_stock_chimes(self):
    # cancel: lat_only falls and cruise is no longer enabled -> stock disengage will sound
    self.assertIsNone(long_only_edge(True, False, False, BRAND, enabled=True))
    self.assertIsNone(long_only_edge(False, True, False, BRAND, enabled=True))
    self.assertIsNone(long_only_edge(False, True, True, BRAND, enabled=True, stock_chime=True))

  def test_runtime_tracks_edges_and_reset(self):
    rt = CruiseChimeRuntime(reader=lambda: True)
    cp = SimpleNamespace(brand=BRAND)

    def cs(enabled, lat_only):
      return SimpleNamespace(cruiseState=SimpleNamespace(enabled=enabled),
                             bogpilot=SimpleNamespace(preapLatOnly=lat_only))

    self.assertIsNone(rt.update(cp, cs(True, False)))
    self.assertEqual(rt.update(cp, cs(True, True)), "disengage")
    self.assertIsNone(rt.update(cp, cs(True, True)))
    self.assertEqual(rt.update(cp, cs(True, False)), "engage")
    # cancel frame: enabled falls with lat_only
    self.assertIsNone(rt.update(cp, cs(False, False), stock_chime=True))
    rt.reset()
    self.assertIsNone(rt.update(cp, cs(True, False)))

  def test_menu_visible_only_for_tesla_ap1(self):
    self.assertFalse(tesla_ap1_visible(None))
    self.assertFalse(tesla_ap1_visible(SimpleNamespace(brand="toyota")))
    self.assertFalse(tesla_ap1_visible(SimpleNamespace(brand="tesla")))
    self.assertTrue(tesla_ap1_visible(SimpleNamespace(brand=BRAND)))


class TestEngagementCallback(unittest.TestCase):
  def _alert(self, brand, kind="engage"):
    from openpilot.selfdrive.selfdrived.events import tesla_engagement_alert, AudibleAlert
    audible = AudibleAlert.engage if kind == "engage" else AudibleAlert.disengage
    cb = tesla_engagement_alert(audible)
    return cb(type("CP", (), {"brand": brand})(), None, None, False, 0, None)

  def test_non_tesla_always_plays(self):
    from openpilot.selfdrive.selfdrived.events import AudibleAlert
    from unittest.mock import patch
    # Even a saved OFF is ignored for other brands (chimes_allowed short-circuits).
    with patch("openpilot.selfdrive.selfdrived.cruise_chimes._read_enabled", return_value=False):
      a = self._alert("toyota", "engage")
      d = self._alert("honda", "disengage")
    self.assertEqual(a.audible_alert, AudibleAlert.engage)
    self.assertEqual(d.audible_alert, AudibleAlert.disengage)

  def test_tesla_ap1_follows_the_toggle(self):
    from openpilot.selfdrive.selfdrived.events import AudibleAlert
    from unittest.mock import patch
    with patch("openpilot.selfdrive.selfdrived.cruise_chimes._read_enabled", return_value=True):
      on = self._alert("tesla_ap1", "engage")
    with patch("openpilot.selfdrive.selfdrived.cruise_chimes._read_enabled", return_value=False):
      off = self._alert("tesla_ap1", "engage")
      off_d = self._alert("tesla_ap1", "disengage")
    self.assertEqual(on.audible_alert, AudibleAlert.engage)
    self.assertEqual(off.audible_alert, AudibleAlert.none)
    self.assertEqual(off_d.audible_alert, AudibleAlert.none)

  def test_events_table_uses_the_callback(self):
    from openpilot.selfdrive.selfdrived.events import EVENTS, EventName, ET
    for ev, et in ((EventName.pcmEnable, ET.ENABLE), (EventName.buttonEnable, ET.ENABLE),
                   (EventName.pcmDisable, ET.USER_DISABLE), (EventName.buttonCancel, ET.USER_DISABLE),
                   (EventName.parkBrake, ET.USER_DISABLE), (EventName.pedalPressed, ET.USER_DISABLE),
                   (EventName.steerDisengage, ET.USER_DISABLE), (EventName.wrongCarMode, ET.USER_DISABLE),
                   (EventName.wrongCruiseMode, ET.USER_DISABLE)):
      self.assertTrue(callable(EVENTS[ev][et]), ev)


class TestFreshInstallAudible(unittest.TestCase):
  """A fresh tesla_ap1 install must play engage/disengage chimes at a nonzero volume.

  0.9.7 muted EngageVolume/DisengageVolume to 0 in the AP1 profile. This tree
  dropped that mute: the profile never writes volume keys, and shipping
  defaults are controller off / 101 (auto). The toggle defaults to on.
  """

  AMBIENT = 0.3  # representative cabin level; soundd also floors ambient at MIN_VOLUME 0.1

  def setUp(self):
    import os
    import tempfile
    from unittest.mock import patch
    import openpilot.selfdrive.selfdrived.cruise_chimes as cc
    self._tmp = tempfile.TemporaryDirectory()
    self.params_dir = Path(self._tmp.name) / "params_bogpilot"
    self.markers = Path(self._tmp.name) / "markers"
    self.params_dir.mkdir()
    self.markers.mkdir()
    self._env = patch.dict(os.environ, {"BOGPILOT_PARAMS_DIR": str(self.params_dir)})
    self._env.start()
    cc._store = None

  def tearDown(self):
    import openpilot.selfdrive.selfdrived.cruise_chimes as cc
    cc._store = None
    self._env.stop()
    self._tmp.cleanup()

  def _store(self):
    from openpilot.common.bogpilot_store import ParamStore

    class FileOnlyParams:
      def check_key(self, key):
        raise KeyError(key)

      def get(self, key, *a, **k):
        return None

    return ParamStore(FileOnlyParams())

  def _gains(self, store):
    from openpilot.common.bogpilot_alert_volumes import resolve_alert_gain
    control = store.get_bool("AlertVolumeControl", default=False)
    out = {}
    for key in ("EngageVolume", "DisengageVolume"):
      out[key] = resolve_alert_gain(alert_volume_control=control, percent=store.get_int(key),
                                    ambient=self.AMBIENT, key=key)
    return control, out

  def _fresh_applies(self, car_model):
    from openpilot.common.bogpilot_ap1_profile import apply_ap1_defaults_once
    store = self._store()
    store.put("CarModel", car_model)
    written = apply_ap1_defaults_once(store, bogpilot_dir=self.markers, refresh=False)
    return store, written

  def test_fresh_ap1_install_is_audible(self):
    from openpilot.common.bogpilot_ap1_profile import AP1_CAR_MODEL, AP1_PARAM_PROFILE, _NEVER_PROFILE_VOLUME_KEYS
    from openpilot.common.bogpilot_alert_volumes import is_muted_engage_disengage
    from openpilot.selfdrive.selfdrived.cruise_chimes import PARAM_KEY, chimes_allowed

    for key in ("AlertVolumeControl", "EngageVolume", "DisengageVolume", PARAM_KEY):
      self.assertNotIn(key, AP1_PARAM_PROFILE)
    self.assertIn("EngageVolume", _NEVER_PROFILE_VOLUME_KEYS)
    self.assertIn("DisengageVolume", _NEVER_PROFILE_VOLUME_KEYS)

    store, written = self._fresh_applies(AP1_CAR_MODEL)
    self.assertTrue(written, "the AP1 profile should run once on a fresh Model S")
    self.assertNotIn("EngageVolume", written)
    self.assertNotIn("DisengageVolume", written)
    self.assertNotIn("AlertVolumeControl", written)
    self.assertNotIn(PARAM_KEY, written)

    self.assertTrue(store.get_bool(PARAM_KEY, default=True))
    self.assertTrue(chimes_allowed("tesla_ap1", reader=lambda: store.get_bool(PARAM_KEY, default=True)))
    self.assertFalse(store.get_bool("AlertVolumeControl", default=False))
    self.assertEqual(store.get_int("EngageVolume"), 101)
    self.assertEqual(store.get_int("DisengageVolume"), 101)
    self.assertFalse(is_muted_engage_disengage({
      "AlertVolumeControl": "0" if not store.get_bool("AlertVolumeControl") else "1",
      "EngageVolume": str(store.get_int("EngageVolume")),
      "DisengageVolume": str(store.get_int("DisengageVolume")),
    }))

    control, gains = self._gains(store)
    self.assertFalse(control)
    self.assertGreater(gains["EngageVolume"], 0.0)
    self.assertGreater(gains["DisengageVolume"], 0.0)
    self.assertEqual(gains["EngageVolume"], self.AMBIENT)
    self.assertEqual(gains["DisengageVolume"], self.AMBIENT)

  def test_fresh_preap_install_is_audible(self):
    from opendbc.car.tesla_ap1.values import CAR
    from openpilot.selfdrive.selfdrived.cruise_chimes import PARAM_KEY, chimes_allowed

    store, written = self._fresh_applies(str(CAR.TESLA_PREAP_MODELS))
    self.assertEqual(written, [], "Pre-AP does not take the Model S AP1 profile")
    self.assertTrue(store.get_bool(PARAM_KEY, default=True))
    self.assertTrue(chimes_allowed("tesla_ap1", reader=lambda: store.get_bool(PARAM_KEY, default=True)))
    self.assertEqual(store.get_int("EngageVolume"), 101)
    self.assertEqual(store.get_int("DisengageVolume"), 101)
    _, gains = self._gains(store)
    self.assertGreater(gains["EngageVolume"], 0.0)
    self.assertGreater(gains["DisengageVolume"], 0.0)

  def test_saved_volume_zero_is_preserved(self):
    from openpilot.common.bogpilot_ap1_profile import AP1_CAR_MODEL, apply_ap1_defaults_once
    store = self._store()
    store.put("CarModel", AP1_CAR_MODEL)
    store.put("AlertVolumeControl", "1")
    store.put("EngageVolume", "0")
    store.put("DisengageVolume", "0")
    written = apply_ap1_defaults_once(store, bogpilot_dir=self.markers, refresh=False)
    self.assertNotIn("EngageVolume", written)
    self.assertNotIn("DisengageVolume", written)
    self.assertNotIn("AlertVolumeControl", written)
    self.assertTrue(store.get_bool("AlertVolumeControl"))
    self.assertEqual(store.get_int("EngageVolume"), 0)
    self.assertEqual(store.get_int("DisengageVolume"), 0)
    _, gains = self._gains(store)
    self.assertEqual(gains["EngageVolume"], 0.0)
    self.assertEqual(gains["DisengageVolume"], 0.0)

  def test_saved_toggle_off_is_preserved(self):
    from openpilot.common.bogpilot_ap1_profile import AP1_CAR_MODEL, apply_ap1_defaults_once
    from openpilot.selfdrive.selfdrived.cruise_chimes import PARAM_KEY, chimes_allowed
    store = self._store()
    store.put("CarModel", AP1_CAR_MODEL)
    store.put_bool(PARAM_KEY, False)
    written = apply_ap1_defaults_once(store, bogpilot_dir=self.markers, refresh=False)
    self.assertNotIn(PARAM_KEY, written)
    self.assertFalse(store.get_bool(PARAM_KEY, default=True))
    self.assertFalse(chimes_allowed("tesla_ap1", reader=lambda: store.get_bool(PARAM_KEY, default=True)))
    # volumes stay at the audible default; only the toggle silences the chime
    _, gains = self._gains(store)
    self.assertGreater(gains["EngageVolume"], 0.0)


class TestDuplicateHumanChimes(unittest.TestCase):
  """One engage or disengage sound per human act, on AP1 and Pre-AP; openpilot's own disengage sounds are never muted.

  The window and the "human" sets are in cruise_chimes.py (DUPLICATE_WINDOW_S, HUMAN_STOCK_EVENTS, long_only_is_human).
  """

  def setUp(self):
    from unittest.mock import patch
    self._p = patch("openpilot.selfdrive.selfdrived.cruise_chimes._read_enabled", return_value=True)
    self._p.start()
    from openpilot.selfdrive.selfdrived import events as ev
    import openpilot.selfdrive.selfdrived.cruise_chimes as cc
    self.ev, self.cc = ev, cc
    self.rt = CruiseChimeRuntime()
    self.cp = SimpleNamespace(brand=BRAND)
    self.frame = 1000

  def tearDown(self):
    self._p.stop()

  def _stock(self, name, et, frame, cp=None):
    """The alerts selfdrived builds for one event of one type on this frame, after the duplicate filter."""
    events = self.ev.Events()
    events.add(getattr(self.ev.EventName, name))
    alerts = events.create_alerts([self.ev.ET.PERMANENT, et], [cp or self.cp, SimpleNamespace(), None, False, 0, None])
    return self.cc.filter_duplicate_stock_chimes(self.rt, alerts, cp or self.cp, frame)

  def _sounds(self, alerts):
    return [a.audible_alert for a in alerts if a.audible_alert != self.ev.AudibleAlert.none]

  def _long_only(self, lat_only, frame, speed_blocked=False, brand=BRAND, event=None):
    """Run dispatch_long_only_chime for one frame (event: a stock event raised on that frame). Returns the alerts it added."""
    added = []
    am = SimpleNamespace(add_many=lambda f, a: added.extend(a))
    events = self.ev.Events()
    if event:
      events.add(getattr(self.ev.EventName, event))
    cs = SimpleNamespace(cruiseState=SimpleNamespace(enabled=True),
                         bogpilot=SimpleNamespace(preapLatOnly=lat_only, preapSpeedBlocked=speed_blocked))
    self.cc.dispatch_long_only_chime(self.rt, am, events, SimpleNamespace(brand=brand), cs, frame)
    return added

  # ---- Pre-AP ----
  def test_preap_double_pull_gives_one_engage_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    # first pull: the stock enable sounds, lat_only rises on the same frame and the long-only chime stays out of it
    self.assertEqual(self._sounds(self._stock("buttonEnable", ET.ENABLE, self.frame)), [A.engage])
    self.assertEqual(self._long_only(True, self.frame, event="buttonEnable"), [])
    # second pull 0.8 s later: long returns, this used to add a second engage sound
    self.assertEqual(self._long_only(False, self.frame + 80), [])

  def test_preap_brake_then_session_end_gives_one_disengage_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self._long_only(False, self.frame - 1)
    added = self._long_only(True, self.frame)                            # brake press: long drops, the one sound
    self.assertEqual([a.audible_alert for a in added], [A.disengage])
    for name in ("pedalPressed", "buttonCancel", "pcmDisable"):          # 1.9 s later the session ends by a human act
      self.rt.note("disengage", self.frame)
      self.assertEqual(self._sounds(self._stock(name, ET.USER_DISABLE, self.frame + 190)), [], name)

  def test_preap_alone_still_chimes(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    # a single stalk cancel, a lone long drop, a lone long return (re-pull or tip): the one sound plays
    self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame)), [A.disengage])
    self.rt.reset()
    self.assertEqual([a.audible_alert for a in self._long_only(True, self.frame)], [A.disengage])
    self.assertEqual([a.audible_alert for a in self._long_only(False, self.frame + 500)], [A.engage])

  def test_preap_different_kind_is_not_a_duplicate(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self._stock("buttonEnable", ET.ENABLE, self.frame)
    added = self._long_only(True, self.frame + 50)                       # engage, then a disengage half a second later: both sound
    self.assertEqual([a.audible_alert for a in added], [A.disengage])

  def test_preap_sound_returns_after_the_window(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self._stock("buttonEnable", ET.ENABLE, self.frame)
    self._long_only(True, self.frame, event="buttonEnable")   # first pull: lat_only rises with the stock enable, skipped
    later = self.frame + self.cc.DUPLICATE_WINDOW_FRAMES
    self.assertEqual([a.audible_alert for a in self._long_only(False, later)], [A.engage])

  def test_preap_openpilot_dropped_long_keeps_its_sound(self):
    A = self.ev.AudibleAlert
    self._long_only(False, self.frame - 1)
    self.assertEqual([a.audible_alert for a in self._long_only(True, self.frame)], [A.disengage])   # brake: first sound
    self._long_only(False, self.frame + 20)                                                         # (long back)
    # speed control refused or dropped by openpilot (blocked pedal frame): same kind within the window, still sounds
    self.rt.note("disengage", self.frame + 20)   # a disengage sound has just played
    self.assertEqual([a.audible_alert for a in self._long_only(True, self.frame + 40, speed_blocked=True)], [A.disengage])

  def test_preap_openpilot_initiated_stock_disengages_keep_their_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    for name in ("steerDisengage", "parkBrake", "wrongCarMode", "wrongCruiseMode"):
      self.rt.reset()
      self.rt.note("disengage", self.frame)
      self.assertEqual(self._sounds(self._stock(name, ET.USER_DISABLE, self.frame + 60)), [A.disengage], name)

  def test_faults_never_touched(self):
    ET = self.ev.ET
    self.rt.note("disengage", self.frame)
    for name, et in (("canError", ET.IMMEDIATE_DISABLE), ("steerUnavailable", ET.IMMEDIATE_DISABLE),
                     ("steerTempUnavailable", ET.SOFT_DISABLE)):
      events = self.ev.Events()
      events.add(getattr(self.ev.EventName, name))
      alerts = events.create_alerts([ET.PERMANENT, et], [self.cp, SimpleNamespace(), None, False, 0, None])
      self.assertTrue(alerts, name)
      out = self.cc.filter_duplicate_stock_chimes(self.rt, alerts, self.cp, self.frame + 10)
      self.assertEqual([a.audible_alert for a in out], [a.audible_alert for a in alerts], name)
      self.assertIs(out[0], alerts[0], name)

  # ---- AP1 (Model S and X): no long-only edges, the stock alerts only ----
  def test_ap1_two_human_disengage_alerts_give_one_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self.assertEqual(self._sounds(self._stock("pedalPressed", ET.USER_DISABLE, self.frame)), [A.disengage])
    self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame + 15)), [])
    self.assertEqual(self._sounds(self._stock("pcmDisable", ET.USER_DISABLE, self.frame + 250)), [])

  def test_ap1_two_human_engage_alerts_give_one_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self.assertEqual(self._sounds(self._stock("buttonEnable", ET.ENABLE, self.frame)), [A.engage])
    self.assertEqual(self._sounds(self._stock("pcmEnable", ET.ENABLE, self.frame + 30)), [])

  def test_ap1_human_disengage_after_openpilot_disengage_is_quiet_but_first_sound_kept(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self.assertEqual(self._sounds(self._stock("wrongCarMode", ET.USER_DISABLE, self.frame)), [A.disengage])
    self.assertEqual(self._sounds(self._stock("wrongCruiseMode", ET.USER_DISABLE, self.frame + 10)), [A.disengage])

  def test_ap1_engage_then_cancel_both_sound(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    self.assertEqual(self._sounds(self._stock("buttonEnable", ET.ENABLE, self.frame)), [A.engage])
    self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame + 100)), [A.disengage])

  # ---- switches ----
  def test_toggle_off_is_silent_and_records_nothing(self):
    from unittest.mock import patch
    ET = self.ev.ET
    with patch("openpilot.selfdrive.selfdrived.cruise_chimes._read_enabled", return_value=False):
      self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame)), [])
    self.assertIsNone(self.rt.last_kind)

  def test_other_brands_untouched(self):
    ET, A = self.ev.ET, self.ev.AudibleAlert
    cp = SimpleNamespace(brand="toyota")
    self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame, cp)), [A.disengage])
    self.assertEqual(self._sounds(self._stock("pedalPressed", ET.USER_DISABLE, self.frame + 1, cp)), [A.disengage])

  def test_constant_off_restores_both_sounds(self):
    from unittest.mock import patch
    ET, A = self.ev.ET, self.ev.AudibleAlert
    with patch("openpilot.selfdrive.selfdrived.cruise_chimes.MUTE_DUPLICATE_HUMAN_CHIMES", False):
      self.assertEqual(self._sounds(self._stock("pedalPressed", ET.USER_DISABLE, self.frame)), [A.disengage])
      self.assertEqual(self._sounds(self._stock("buttonCancel", ET.USER_DISABLE, self.frame + 5)), [A.disengage])

  def test_muted_alert_keeps_type_and_event_type(self):
    ET = self.ev.ET
    self._stock("pedalPressed", ET.USER_DISABLE, self.frame)
    out = self._stock("buttonCancel", ET.USER_DISABLE, self.frame + 5)
    self.assertEqual(out[0].alert_type, "buttonCancel/userDisable")
    self.assertEqual(out[0].event_type, ET.USER_DISABLE)

  def test_long_only_is_human(self):
    from openpilot.selfdrive.selfdrived.cruise_chimes import long_only_is_human
    self.assertTrue(long_only_is_human("engage", SimpleNamespace(preapSpeedBlocked=True)))
    self.assertTrue(long_only_is_human("disengage", SimpleNamespace(preapSpeedBlocked=False)))
    self.assertFalse(long_only_is_human("disengage", SimpleNamespace(preapSpeedBlocked=True)))
    self.assertTrue(long_only_is_human("disengage", None))


if __name__ == "__main__":
  unittest.main()
