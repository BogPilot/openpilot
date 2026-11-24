"""Status row wording for Device Controls, Utilities and Data, ParamStore.put failure reporting, write_blocking, and the
Disable Logging switch settling on the stored value."""
from __future__ import annotations

import errno
import os
import tempfile
import unittest
from pathlib import Path

from openpilot.common.bogpilot_store import ParamStore, SettingWriteError, write_blocking
from openpilot.selfdrive.ui.bogpilot import status_text as st
from openpilot.selfdrive.ui.bogpilot.phase3_device_controls import (
  DeviceControlsMenu, DevicePreferences, MemoryStore, NoLoggingSwitch,
)

UI = Path(__file__).resolve().parents[1]
PANELS = (UI / "bogpilot/phase3_device_controls.py", UI / "bogpilot/phase3_system_utilities_ui.py",
          UI / "layouts/settings/phase3_system_settings_data_ui.py")


class StaleStore(MemoryStore):
  """Accepts the write but reads back something else (a write that never lands)."""

  def raw(self, key):
    return None


class TestWording(unittest.TestCase):
  def test_not_allowed_says_why(self):
    self.assertEqual(st.not_allowed(lambda: True), "Available when parked")
    self.assertEqual(st.not_allowed(lambda: False), "Not supported on this device")
    self.assertEqual(st.not_allowed(lambda: 1 / 0), "Not supported on this device")

  def test_failure_hides_the_exception(self):
    self.assertEqual(st.failure(SettingWriteError("Preference write verification failed"), lambda: True),
                     "Couldn't save, try again")
    self.assertEqual(st.failure(ValueError("x"), lambda: True, st.ACTION_FAILED), "Couldn't finish, try again")
    # a filesystem permission error is a real failure, not "parked"
    self.assertEqual(st.failure(PermissionError(errno.EACCES, "denied"), lambda: True), "Couldn't save, try again")
    self.assertEqual(st.failure(st.NotAllowedHere("x"), lambda: True), "Available when parked")
    self.assertEqual(st.failure(st.NotAllowedHere("x"), lambda: False), "Not supported on this device")

  def test_status_row_is_empty_until_something_changed(self):
    self.assertEqual(st.status_value(""), "")
    self.assertEqual(st.status_value("Saved", lambda s: f"<{s}>"), "<Saved>")

  def test_guard_refusal_is_still_a_permission_error(self):
    prefs = DevicePreferences(MemoryStore(), lambda: False, lambda: True)
    with self.assertRaises(PermissionError):
      prefs.guard("StandbyMode")
    with self.assertRaises(st.NotAllowedHere):
      prefs.guard("StandbyMode")


class TestDeviceControlsStatus(unittest.TestCase):
  def test_starts_empty_then_saved(self):
    menu = DeviceControlsMenu(store=MemoryStore(), offroad=lambda: True, capable=lambda: True)
    self.assertEqual(menu.status, "")
    self.assertTrue(menu.set("StandbyMode", True))
    self.assertEqual(menu.status, "Saved")

  def test_unsupported_device(self):
    menu = DeviceControlsMenu(store=MemoryStore(), offroad=lambda: True, capable=lambda: False)
    self.assertFalse(menu.set("StandbyMode", True))
    self.assertEqual(menu.status, "Not supported on this device")
    self.assertFalse(menu.run_action("start_recording"))
    self.assertEqual(menu.status, "Not supported on this device")

  def test_offroad_only_row_while_driving(self):
    menu = DeviceControlsMenu(store=MemoryStore(), offroad=lambda: False, capable=lambda: True)
    self.assertFalse(menu.set("NoLogging", True))
    self.assertEqual(menu.status, "Available when parked")

  def test_real_failure_has_no_class_name(self):
    menu = DeviceControlsMenu(store=StaleStore(), offroad=lambda: True, capable=lambda: True)
    self.assertFalse(menu.set("StandbyMode", True))
    self.assertEqual(menu.status, "Couldn't save, try again")
    for word in ("Error", "Refused", "claimed", "("):
      self.assertNotIn(word, menu.status)

  def test_store_refusal_is_a_failure(self):
    class Refusing(MemoryStore):
      def put(self, key, value, block=False):
        return False
    menu = DeviceControlsMenu(store=Refusing(), offroad=lambda: True, capable=lambda: True)
    self.assertFalse(menu.set("ScreenTimeout", 15))
    self.assertEqual(menu.status, "Couldn't save, try again")


class TestPanelSources(unittest.TestCase):
  def test_no_developer_wording_or_exception_names_on_screen(self):
    for path in PANELS:
      src = path.read_text()
      with self.subTest(panel=path.name):
        for text in ("no success claimed", "no changes made", "__name__", "Refused ("):
          self.assertNotIn(text, src)
        self.assertIn("status_text.status_value(", src)


class _FailingParams:
  def all_keys(self):
    return [b"StandbyMode"]

  def get(self, key, block=False, return_default=False):
    return None

  def put(self, key, value, block=False):
    raise RuntimeError("write failed")

  def put_bool(self, key, value, block=False):
    raise RuntimeError("write failed")


class _OkParams(_FailingParams):
  def __init__(self):
    self.calls = []

  def put(self, key, value, block=False):
    self.calls.append((key, value, block))

  def put_bool(self, key, value, block=False):
    self.calls.append((key, value, block))


class TestParamStorePutResult(unittest.TestCase):
  def setUp(self):
    self._old = os.environ.get("BOGPILOT_PARAMS_DIR")
    self._tmp = tempfile.TemporaryDirectory()

  def tearDown(self):
    if self._old is None:
      os.environ.pop("BOGPILOT_PARAMS_DIR", None)
    else:
      os.environ["BOGPILOT_PARAMS_DIR"] = self._old
    self._tmp.cleanup()

  def test_native_write_reports_true_and_passes_block(self):
    os.environ["BOGPILOT_PARAMS_DIR"] = self._tmp.name
    params = _OkParams()
    store = ParamStore(params)
    self.assertIs(store.put_bool("StandbyMode", True, block=True), True)
    self.assertEqual(params.calls, [("StandbyMode", True, True)])

  def test_file_fallback_reports_true(self):
    os.environ["BOGPILOT_PARAMS_DIR"] = self._tmp.name
    store = ParamStore(_FailingParams())
    self.assertIs(store.put("StandbyMode", "1"), True)            # native failed, file took it
    self.assertEqual(store.raw("NotACompiledKey"), None)
    self.assertIs(store.put("NotACompiledKey", "x"), True)        # file-only key
    self.assertEqual(store.raw("NotACompiledKey"), "x")

  def test_both_failing_reports_false(self):
    blocker = Path(self._tmp.name) / "a_file"
    blocker.write_text("")
    os.environ["BOGPILOT_PARAMS_DIR"] = str(blocker / "params")   # mkdir under a regular file fails
    store = ParamStore(_FailingParams())
    self.assertIs(store.put("StandbyMode", "1"), False)
    self.assertIs(store.put_bool("StandbyMode", True), False)


class TestWriteBlocking(unittest.TestCase):
  def test_block_is_passed_when_supported_and_cache_dropped(self):
    seen = {}

    class Store:
      def put(self, key, value, *, block=False):
        seen["block"] = block
        return True

      def invalidate(self, key=None):
        seen["invalidated"] = key

    self.assertTrue(write_blocking(Store(), "ScreenTimeout", "15"))
    self.assertEqual(seen, {"block": True, "invalidated": "ScreenTimeout"})

  def test_synchronous_store_without_block_argument(self):
    store = MemoryStore()
    self.assertTrue(write_blocking(store, "StandbyMode", True))
    self.assertEqual(store.writes, [("StandbyMode", "1")])

  def test_reported_failure(self):
    class Store:
      def put(self, key, value, block=False):
        return False

      def invalidate(self):
        pass
    self.assertFalse(write_blocking(Store(), "ScreenTimeout", "15"))


class TestNoLoggingSwitch(unittest.TestCase):
  def run_switch(self, confirmed, saved, stored):
    resets = []
    switch = NoLoggingSwitch(lambda _html, done: done(confirmed), lambda _v: saved, lambda: resets.append(1),
                             stored=None if stored is None else (lambda: stored))
    switch.toggled(True)
    return bool(resets)

  def test_stays_on_when_the_stored_value_is_on_even_if_the_save_reported_a_failure(self):
    self.assertFalse(self.run_switch(confirmed=True, saved=False, stored=True))

  def test_goes_off_when_the_stored_value_is_off(self):
    self.assertTrue(self.run_switch(confirmed=True, saved=False, stored=False))
    self.assertTrue(self.run_switch(confirmed=True, saved=True, stored=False))

  def test_cancel_goes_off(self):
    self.assertTrue(self.run_switch(confirmed=False, saved=False, stored=False))

  def test_saved_and_stored_on_stays_on(self):
    self.assertFalse(self.run_switch(confirmed=True, saved=True, stored=True))

  def test_without_a_reader_the_old_rule_applies(self):
    self.assertTrue(self.run_switch(confirmed=True, saved=False, stored=None))
    self.assertFalse(self.run_switch(confirmed=True, saved=True, stored=None))


if __name__ == "__main__":
  unittest.main()
