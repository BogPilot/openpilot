"""Settings write -> read-back race (Device Controls, System Settings preferences, Utilities Debug Mode).

Params.put / put_bool queue the write to a background thread unless block=True (params_c.cc params_put ->
Params::putNonBlocking). A read-back right after a queued write sees the OLD value, so a panel that verifies its write
that way reports a failure for a setting that lands a moment later. DelayedParams models that queue: a non-blocking
write only lands on flush(). These tests use only APIs that existed before the fix, so they fail on the old code.
"""
from __future__ import annotations

import os
import tempfile
import unittest

from openpilot.common.bogpilot_store import ParamStore
from openpilot.selfdrive.ui.bogpilot.phase3_device_controls import DeviceControlsMenu, DevicePreferences, RANGES
from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_backend import SystemPreferences
from openpilot.selfdrive.ui.bogpilot.phase3_system_utilities import UtilitiesActions

DEVICE_BOOL_KEYS = ("DeviceManagement", "ScreenManagement", "StandbyMode", "ScreenRecorder", "NoLogging")
KEYS = set(DEVICE_BOOL_KEYS) | set(RANGES) | {"DebugMode", "BogPilotStats"}


class DelayedParams:
  """Params stand-in with the real write semantics: block=False queues, block=True writes now."""

  def __init__(self):
    self.values = {}
    self.pending = []

  def all_keys(self):
    return [k.encode() for k in KEYS]

  def check_key(self, key):
    if key not in KEYS:
      raise KeyError(key)
    return key

  def get(self, key, block=False, return_default=False):
    return self.values.get(key)

  def get_bool(self, key, block=False):
    return bool(self.values.get(key))

  def _write(self, key, value, block):
    if block:
      self.values[key] = value
    else:
      self.pending.append((key, value))

  def put(self, key, value, block=False):
    self._write(key, value, block)

  def put_bool(self, key, value, block=False):
    self._write(key, bool(value), block)

  def flush(self):
    for key, value in self.pending:
      self.values[key] = value
    self.pending.clear()


class _Env(unittest.TestCase):
  def setUp(self):
    self._tmp = tempfile.TemporaryDirectory()
    self._old_dir = os.environ.get("BOGPILOT_PARAMS_DIR")
    os.environ["BOGPILOT_PARAMS_DIR"] = self._tmp.name   # file fallback stays inside the test dir
    self.params = DelayedParams()
    self.store = ParamStore(self.params)

  def tearDown(self):
    if self._old_dir is None:
      os.environ.pop("BOGPILOT_PARAMS_DIR", None)
    else:
      os.environ["BOGPILOT_PARAMS_DIR"] = self._old_dir
    self._tmp.cleanup()


class TestDeviceControlsReadBack(_Env):
  def test_bool_rows_save_and_read_back_on_the_first_try(self):
    prefs = DevicePreferences(self.store, lambda: True, lambda: True)
    for key in DEVICE_BOOL_KEYS:
      for value in (True, False):
        with self.subTest(key=key, value=value):
          self.assertIs(prefs.set(key, value), value)
          self.assertEqual(self.store.raw(key), "1" if value else "0")
    self.assertEqual(self.params.pending, [])

  def test_number_rows_save_and_read_back_on_the_first_try(self):
    prefs = DevicePreferences(self.store, lambda: True, lambda: True)
    for key, value in (("DeviceShutdown", 12), ("LowVoltageShutdown", 12.1), ("ScreenBrightness", 40),
                       ("ScreenBrightnessOnroad", 0), ("ScreenTimeout", 45), ("ScreenTimeoutOnroad", 20)):
      with self.subTest(key=key):
        self.assertAlmostEqual(float(prefs.set(key, value)), float(value))
        self.assertAlmostEqual(float(self.store.raw(key)), float(value))

  def test_menu_status_is_a_success_not_a_refusal(self):
    menu = DeviceControlsMenu(store=self.store, offroad=lambda: True, capable=lambda: True)
    self.assertTrue(menu.set("StandbyMode", True))
    self.assertTrue(menu.set("ScreenTimeout", 15))
    self.assertNotIn("Refused", menu.status)
    self.assertNotIn("Error", menu.status)


class TestSystemPreferencesReadBack(_Env):
  def test_set_reads_back_the_new_value(self):
    prefs = SystemPreferences(self.store, lambda: True, lambda: True)
    prefs.set("StandbyMode", True)
    prefs.set("ScreenTimeout", 25)
    self.assertEqual(self.store.raw("StandbyMode"), "1")
    self.assertEqual(self.store.raw("ScreenTimeout"), "25")


class TestUtilitiesDebugModeReadBack(_Env):
  def test_debug_mode_store_path_reads_back(self):
    actions = UtilitiesActions(lambda: True, lambda: True, store=self.store)
    self.assertIn("enabled", actions.set_debug_mode(True))
    self.assertTrue(self.store.get_bool("DebugMode", False))


class TestRealParamsLibrary(unittest.TestCase):
  """The real params library and its background writer, when it can load on this machine."""

  def test_device_controls_writes_read_back_with_real_params(self):
    try:
      from openpilot.common.params import Params
    except Exception as exc:  # the library is built per machine (device .so / macOS .dylib)
      self.skipTest(f"params library unavailable: {type(exc).__name__}")
    with tempfile.TemporaryDirectory() as d:
      try:
        params = Params(os.path.join(d, "params"))
        params.check_key("StandbyMode")
      except Exception as exc:
        self.skipTest(f"params library unusable here: {type(exc).__name__}")
      prefs = DevicePreferences(ParamStore(params), lambda: True, lambda: True)
      for i in range(40):
        self.assertIs(prefs.set("StandbyMode", bool(i % 2)), bool(i % 2))
        self.assertEqual(prefs.set("ScreenTimeout", 5 + 5 * (i % 12)), 5 + 5 * (i % 12))


if __name__ == "__main__":
  unittest.main()
