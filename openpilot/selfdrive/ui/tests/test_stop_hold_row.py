"""0.35 s Stop Hold row (StopHold): Gas / Brake page, under Longitudinal Tuning right after AP1 Throttle Gate, on the legacy Teslas,
OFF by default (a new key: fresh installs and upgrades both read the registered default), help text present, nothing written
by showing it."""
from types import SimpleNamespace as NS
import pytest

from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
from openpilot.selfdrive.ui.bogpilot import onroad_policy, toggle_help
from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULT_ROWS
from openpilot.selfdrive.ui.layouts.settings.phase3_long_accel_settings import SettingsController
from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store

KEY = "StopHold"


def controller(platform, op_long=True, can_edit=lambda: True, **values):
  store = Store(LongitudinalTune="1", **values)
  cp = NS(carFingerprint=platform, openpilotLongitudinalControl=op_long)
  return SettingsController("profiles", store, cp=cp, can_edit=can_edit), store


def test_key_is_a_bool_off_by_default_at_standard_level():
  assert BOGPILOT_PARAMS[KEY][:5] == ("PERSISTENT", "BOOL", "0", 2, "0")
  assert (KEY, "0", 2, "0") in DEFAULT_ROWS


@pytest.mark.parametrize("platform,op_long", [("TESLA_AP1_MODELS", True), ("TESLA_AP1_MODELS", False), ("TESLA_AP1_MODELX", True),
                                              ("TESLA_PREAP_MODELS", True)])
def test_row_shows_right_after_the_throttle_gate_slot(platform, op_long):
  c, store = controller(platform, op_long)
  keys = [r.key for r in c.rows()]
  assert keys[-1] == KEY and store.writes == []
  if "AP1ThrottleGate" in keys:
    assert keys[keys.index("AP1ThrottleGate") + 1] == KEY
  assert [r.title for r in c.rows() if r.key == KEY] == ["0.35 s Stop Hold"]
  assert not store.get_bool(KEY), "off by default, nothing written by showing it"


def test_toggle_writes_through_the_guarded_change():
  c, store = controller("TESLA_AP1_MODELS")
  assert c.change(KEY, True) and store.values[KEY] in (True, "1", 1, "true")
  closed, store2 = controller("TESLA_AP1_MODELS", can_edit=lambda: False)
  assert not closed.change(KEY, True) and KEY not in store2.values


def test_row_follows_the_gas_brake_page_class():
  assert onroad_policy.row_class(KEY, "gas_brake") == onroad_policy.ONROAD
  assert KEY not in onroad_policy.ROW_CLASS


def test_help_text_says_what_it_does_and_the_default():
  entry = toggle_help.HELP[KEY]
  text = " ".join([entry.what, entry.note, entry.when])
  assert entry.title == "0.35 s Stop Hold" if hasattr(entry, "title") else True
  assert "0.35 s" in text and "hunting" in text and entry.default == "Off"
