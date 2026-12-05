"""Screen settings changed in Settings apply on the next frame; otherwise Device.update() reads them through the 1 s cache.

Device.update() (ui_state.py) reads the screen settings through bogpilot/device_store.bp_device_store(), a separate
1 s cached ParamStore. The Settings writers (DevicePreferences -> write_blocking, ParamStore.put / remove, DurableStore,
the Utilities defaults reset) call notify_changed(key), which drops that key's cached value and reads it fresh for
BP_DEVICE_FRESH_S. The comma 4 cards press the same 3X rows (row_model.py), so they share these writers.
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openpilot.common import bogpilot_store as bs
from openpilot.selfdrive.ui.bogpilot import device_store as ds
from openpilot.selfdrive.ui.bogpilot.phase3_device_controls import DevicePreferences
from openpilot.selfdrive.ui.bogpilot.phase3_device_controls_runtime import screen_awake, screen_brightness, screen_timeout

FPS = 20


class Clock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t


class FakeParams:
  """Native Params stand-in: typed values, counted reads, optional queued (non-blocking) writes."""

  def __init__(self, values=None, queue_writes=False):
    self.d = dict(values or {})
    self.reads: dict[str, int] = {}
    self.queue_writes = queue_writes
    self.pending: list[tuple[str, object]] = []

  def all_keys(self):
    return [k.encode() for k in bs.BOGPILOT_PARAMS]

  def get(self, key, *a, **k):
    self.reads[key] = self.reads.get(key, 0) + 1
    return self.d.get(key)

  def put(self, key, value, block=False):
    if self.queue_writes and not block:
      self.pending.append((key, value))
    else:
      self.d[key] = value

  def put_bool(self, key, value, block=False):
    self.put(key, bool(value), block=block)

  def remove(self, key):
    self.d.pop(key, None)

  def flush(self):
    for key, value in self.pending:
      self.d[key] = value
    self.pending.clear()


def frame(store, onroad=True):
  """The three reads Device.update() makes per frame (brightness, timeout, wake), via the same runtime consumers."""
  return (screen_brightness(store, onroad, 50.0), screen_timeout(store, onroad, 10),
          screen_awake(store, True, True, False))


class TestInstantScreenSettings(unittest.TestCase):
  def setUp(self):
    self.clock = Clock()
    p = mock.patch("time.monotonic", self.clock)
    p.start()
    self.addCleanup(p.stop)
    self.params = FakeParams({"ScreenManagement": True, "ScreenBrightnessOnroad": 40, "ScreenTimeoutOnroad": 10,
                              "StandbyMode": False})
    self.device = ds.DeviceSettingsStore(self.params)            # what Device.update() reads
    self.settings = bs.ParamStore(self.params)                   # the Settings page's own store (create_device_controls_layout)
    self.prefs = DevicePreferences(self.settings, offroad=lambda: True, capable=lambda: True)

  def step(self, seconds, onroad=True):
    out = None
    for _ in range(int(round(seconds * FPS))):
      out = frame(self.device, onroad)
      self.clock.t += 1.0 / FPS
    return out

  def test_settings_change_applies_on_next_frame(self):
    self.assertEqual(frame(self.device)[0], 40.0)
    self.clock.t += 0.05
    self.prefs.set("ScreenBrightnessOnroad", 70)                 # the Settings row's write path
    self.assertEqual(frame(self.device)[0], 70.0)                # next frame, not up to 1 s later
    self.prefs.set("ScreenTimeoutOnroad", 30)
    self.assertEqual(frame(self.device)[1], 30)
    self.prefs.set("StandbyMode", True)
    self.assertFalse(frame(self.device)[2])                      # standby may now sleep at once
    self.prefs.set("ScreenManagement", False)
    self.assertEqual(frame(self.device), (50.0, 10, True))       # master off -> stock, next frame

  def test_without_the_hook_the_cache_would_hide_the_change(self):
    self.assertEqual(frame(self.device)[0], 40.0)
    self.params.d["ScreenBrightnessOnroad"] = 70                 # another process writes: no notification here
    self.assertEqual(frame(self.device)[0], 40.0)
    self.clock.t += 1.01
    self.assertEqual(frame(self.device)[0], 70.0)                # ...picked up by the 1 s TTL as before

  def test_repeated_steps_track_every_frame(self):
    for value in (41, 42, 43, 44, 45, 50, 45):
      self.prefs.set("ScreenBrightnessOnroad", value)
      self.assertEqual(self.step(0.1)[0], float(value))

  def test_queued_write_landing_late_is_still_seen_in_the_window(self):
    params = FakeParams({"ScreenManagement": True, "ScreenBrightnessOnroad": 40}, queue_writes=True)
    device = ds.DeviceSettingsStore(params)
    self.assertEqual(frame(device)[0], 40.0)
    bs.ParamStore(params).put("ScreenBrightnessOnroad", 80)      # plain put: Params write is queued
    self.assertEqual(frame(device)[0], 40.0)                     # not landed yet
    self.clock.t += 0.05
    params.flush()
    self.assertEqual(frame(device)[0], 80.0)                     # landed: next frame shows it, no 1 s wait

  def test_steady_state_is_one_read_per_key_per_second(self):
    self.step(1.0)
    self.params.reads.clear()
    self.step(10.0)
    for key in ("ScreenManagement", "ScreenBrightnessOnroad", "ScreenTimeoutOnroad", "StandbyMode"):
      self.assertLessEqual(self.params.reads.get(key, 0), 11, key)
      self.assertGreaterEqual(self.params.reads.get(key, 0), 9, key)

  def test_fresh_window_ends_after_two_seconds(self):
    self.step(1.0)
    self.prefs.set("ScreenBrightnessOnroad", 60)
    self.params.reads.clear()
    self.step(ds.BP_DEVICE_FRESH_S)
    in_window = self.params.reads.get("ScreenBrightnessOnroad", 0)
    self.assertGreaterEqual(in_window, ds.BP_DEVICE_FRESH_S * FPS - 1)   # every frame while the window is open
    self.assertLessEqual(self.params.reads.get("ScreenTimeoutOnroad", 0), 3)   # other keys stay cached
    self.params.reads.clear()
    self.step(10.0)
    self.assertLessEqual(self.params.reads.get("ScreenBrightnessOnroad", 0), 11)  # back on the 1 s cache

  def test_unrelated_writes_do_not_open_a_window(self):
    self.step(1.0)
    self.params.reads.clear()
    for _ in range(50):
      self.settings.put("ScreenRecorder", True)
      self.settings.put("NoLogging", False)
      self.step(0.1)
    self.assertLessEqual(self.params.reads.get("ScreenBrightnessOnroad", 0), 6)

  def test_remove_and_reset_notify(self):
    self.assertEqual(frame(self.device)[0], 40.0)
    self.settings.remove("ScreenBrightnessOnroad")               # unset -> 101 (Auto) -> stock 50
    self.assertEqual(frame(self.device)[0], 50.0)
    self.params.d["ScreenTimeoutOnroad"] = 45                    # raw Params writes (Utilities defaults reset)...
    bs.notify_changed(None)                                      # ...then its notify_changed(None)
    self.assertEqual(frame(self.device)[1], 45)

  def test_durable_store_writes_notify(self):
    from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_backend import DurableStore
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"BOGPILOT_PARAMS_DIR": str(Path(tmp).resolve() / "p")}):
      fparams = FakeParams()
      fparams.all_keys = lambda: []                              # older libparams: these keys live as files
      device = ds.DeviceSettingsStore(fparams)
      self.assertEqual(frame(device, onroad=False)[1], 30)       # unset -> 30 s
      DurableStore(bs.ParamStore(fparams)).put("ScreenTimeout", "15")
      self.assertEqual(frame(device, onroad=False)[1], 15)
      DurableStore(bs.ParamStore(fparams)).remove("ScreenTimeout")
      self.assertEqual(frame(device, onroad=False)[1], 30)

  def test_dropped_store_unregisters(self):
    import gc
    before = len(bs._change_listeners)
    s = ds.DeviceSettingsStore(FakeParams())
    self.assertEqual(len(bs._change_listeners), before + 1)
    del s
    gc.collect()
    bs.notify_changed("ScreenBrightness")
    self.assertEqual(len(bs._change_listeners), before)

  def test_ui_state_reads_the_device_store(self):
    src = (Path(__file__).parent.parent / "ui_state.py").read_text()
    self.assertIn("from openpilot.selfdrive.ui.bogpilot.device_store import bp_device_store", src)
    real = ds.DeviceSettingsStore
    with mock.patch.object(ds, "_store", None), mock.patch.object(ds, "DeviceSettingsStore", lambda: real(FakeParams())):
      store = ds.bp_device_store()
      self.assertIsInstance(store, real)
      self.assertEqual(store.cache_ttl, ds.BP_DEVICE_CACHE_TTL)
      self.assertIs(ds.bp_device_store(), store)


if __name__ == "__main__":
  unittest.main()
