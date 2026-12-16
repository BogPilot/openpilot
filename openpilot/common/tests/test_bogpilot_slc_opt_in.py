import tempfile
import unittest
from pathlib import Path

from openpilot.common.bogpilot_slc_opt_in import apply_slc_opt_in_once, MARKER_NAME, SLC_KEY, SLC_ACK


class FakeParams:
  def __init__(self, values=None):
    self.values = dict(values or {})

  def put_bool(self, key, value, block=False):
    self.values[key] = bool(value)

  def get(self, key):
    v = self.values.get(key)
    return None if v is None else ("1" if v else "0")


class FakeStore:
  def __init__(self, values):
    self.values = values

  def get_bool(self, key, default=False):
    return bool(self.values.get(key, default))


class TestSlcOptIn(unittest.TestCase):
  def run_once(self, saved, ack):
    with tempfile.TemporaryDirectory() as d:
      params = FakeParams({SLC_KEY: saved})
      store = FakeStore({SLC_ACK: True} if ack else {})
      first = apply_slc_opt_in_once(params, Path(d), store=store)
      self.assertTrue((Path(d) / MARKER_NAME).exists())
      params.values[SLC_KEY] = True if first == "off" else params.values[SLC_KEY]   # the driver switches it on later
      second = apply_slc_opt_in_once(params, Path(d), store=store)
      return first, second, params.values[SLC_KEY]

  def test_upgrade_without_panel_choice_is_switched_off_once(self):
    first, second, after = self.run_once(saved=True, ack=False)
    self.assertEqual((first, second), ("off", "done"))
    self.assertTrue(after)   # a later choice is never undone

  def test_upgrade_with_panel_choice_keeps_saved_value(self):
    self.assertEqual(self.run_once(saved=True, ack=True), ("kept", "done", True))
    self.assertEqual(self.run_once(saved=False, ack=True), ("unchanged", "done", False))

  def test_nothing_saved_or_saved_off_writes_nothing(self):
    for saved in (None, False):
      with tempfile.TemporaryDirectory() as d:
        params = FakeParams({} if saved is None else {SLC_KEY: saved})
        self.assertEqual(apply_slc_opt_in_once(params, Path(d), store=FakeStore({})), "unchanged")
        self.assertEqual(params.values, {} if saved is None else {SLC_KEY: False})

  def test_registered_default_is_off(self):
    from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
    self.assertEqual(BOGPILOT_PARAMS[SLC_KEY][2], "0")
    header = (Path(__file__).resolve().parents[1] / "params_keys_bogpilot.h").read_text()
    self.assertIn('{"SpeedLimitController", {PERSISTENT, BOOL, "0"}},', header)


if __name__ == "__main__":
  unittest.main()
