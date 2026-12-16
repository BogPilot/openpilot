"""AP1 Throttle Gate row (AP1ThrottleGate): Gas / Brake page, under Longitudinal Tuning after Adaptive Accel Near Lead, AP1 Model S
and AP1 Model X with openpilot longitudinal only, OFF by default (a new key: fresh installs and upgrades both read the registered
default), help text present, nothing written by showing it."""
from types import SimpleNamespace as NS
import pytest

from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
from openpilot.selfdrive.ui.bogpilot import onroad_policy, toggle_help
from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULT_ROWS
from openpilot.selfdrive.ui.layouts.settings.phase3_long_accel_settings import SettingsController
from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store

KEY = "AP1ThrottleGate"


def controller(platform, op_long=True, can_edit=lambda: True, **values):
  store = Store(LongitudinalTune="1", **values)
  cp = NS(carFingerprint=platform, openpilotLongitudinalControl=op_long)
  return SettingsController("profiles", store, cp=cp, can_edit=can_edit), store


def test_key_is_a_bool_off_by_default_at_standard_level():
  assert BOGPILOT_PARAMS[KEY][:5] == ("PERSISTENT", "BOOL", "0", 2, "0")
  assert (KEY, "0", 2, "0") in DEFAULT_ROWS


@pytest.mark.parametrize("platform,op_long", [("TESLA_AP1_MODELS", True), ("TESLA_AP1_MODELS", False), ("TESLA_AP1_MODELX", True)])
def test_row_shows_after_adaptive_accel_on_the_gate_cars(platform, op_long):
  c, store = controller(platform, op_long)
  keys = [r.key for r in c.rows()]
  assert keys[keys.index("AdaptiveAccelLead") + 1] == KEY and store.writes == []
  assert not store.get_bool(KEY), "off by default, nothing written by showing it"


@pytest.mark.parametrize("platform,op_long", [("TESLA_AP1_MODELX", False), ("TESLA_PREAP_MODELS", True),
                                              ("TOYOTA_COROLLA_TSS2", True), (None, True)])
def test_no_row_where_there_is_no_gate(platform, op_long):
  c, _ = controller(platform, op_long)
  assert KEY not in [r.key for r in c.rows()]


def test_toggle_writes_through_the_guarded_change():
  c, store = controller("TESLA_AP1_MODELS")
  assert c.change(KEY, True) and store.values[KEY] in (True, "1", 1, "true")
  closed, store2 = controller("TESLA_AP1_MODELS", can_edit=lambda: False)
  assert not closed.change(KEY, True) and KEY not in store2.values


def test_row_follows_the_gas_brake_page_class():
  # The planner reads the toggle live (about once a second), so no reboot-class override.
  assert onroad_policy.row_class(KEY, "gas_brake") == onroad_policy.ONROAD
  assert KEY not in onroad_policy.ROW_CLASS


def test_help_text_says_what_it_does_and_the_default():
  entry = toggle_help.HELP[KEY]
  text = " ".join([entry.what, entry.note, entry.when])
  assert "no throttle" in text and "Braking" in text and entry.default == "Off"
