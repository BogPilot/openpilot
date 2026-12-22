"""BogPilot 1.0 leaves the saved ExperimentalMode param alone on the comma 4 Toggles panel and the onroad tap.

comma 4 Settings -> Toggles no longer shows an Experimental Mode toggle or its confirmation page, and never writes or
removes ExperimentalMode (for example when the car has no openpilot longitudinal control). The onroad Experimental Mode
tap (ExpButton and the steering-arc ArcTapButton) writes nothing while Automatic Speed is active. The saved value stays
as it was for anyone switching back to 0.11.2.
"""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

UI = Path(__file__).resolve().parents[1]
MICI_TOGGLES = UI / "mici" / "layouts" / "settings" / "toggles.py"


def _fake_device_type():
  # The AGNOS build environment has no device tree; report the comma 3X so the UI modules import.
  if not os.path.exists("/sys/firmware/devicetree/base/model"):
    import openpilot.common.hardware.comma.hardware as comma_hw
    comma_hw.get_device_type = lambda: "tizi"


_fake_device_type()


class TestMiciTogglesSource:
  def test_no_experimental_mode_toggle_or_writes(self):
    src = MICI_TOGGLES.read_text()
    code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    for needle in ("ExperimentalMode", "_experimental_btn", "_on_experimental_mode", "ExperimentalModeConfirmPage"):
      assert needle not in code, needle
    assert "experimental mode" not in code.lower()

  def test_3x_toggles_panel_also_has_no_experimental_mode_toggle(self):
    assert "ExperimentalMode" not in (UI / "layouts" / "settings" / "toggles.py").read_text()


def _mici_layout(monkeypatch, longitudinal):
  from openpilot.selfdrive.ui.mici.layouts.settings import toggles
  params = MagicMock()
  params.get_bool.return_value = False
  state = SimpleNamespace(params=params, CP=SimpleNamespace(openpilotLongitudinalControl=longitudinal),
                          has_longitudinal_control=longitudinal, update_params=lambda: None)
  monkeypatch.setattr(toggles, "ui_state", state)
  obj = toggles.TogglesLayoutMici.__new__(toggles.TogglesLayoutMici)
  obj._personality_toggle = MagicMock()
  items = []
  for key in ("DisengageOnAccelerator", "IsMetric", "IsLdwEnabled", "AlwaysOnDM", "RecordFront", "RecordAudio",
              "OpenpilotEnabledToggle"):
    items.append((key, MagicMock()))
  obj._refresh_toggles = tuple(items)
  return obj, params


@pytest.mark.parametrize("longitudinal", [True, False])
def test_mici_toggles_refresh_never_touches_experimental_mode(monkeypatch, longitudinal):
  obj, params = _mici_layout(monkeypatch, longitudinal)
  obj._update_toggles()
  obj._personality_toggle.set_visible.assert_called_once_with(longitudinal)
  params.remove.assert_not_called()
  params.put_bool.assert_not_called()
  params.put.assert_not_called()
  assert "ExperimentalMode" not in [c.args[0] for c in params.get_bool.call_args_list]


def _tap_button(cls, monkeypatch, module, cp_long, confirmed=True, has_long=True, experimental=False):
  b = cls.__new__(cls)
  b._params = MagicMock()
  b._params.get_bool.return_value = confirmed
  b._experimental_mode = experimental
  b._held_mode, b._hold_end_time, b._hold_duration = None, None, 2.0
  monkeypatch.setattr(module, "ui_state", SimpleNamespace(CP=SimpleNamespace(openpilotLongitudinalControl=cp_long),
                                                          has_longitudinal_control=has_long))
  monkeypatch.setattr(module.Widget, "_handle_mouse_release", lambda self, _: None)
  return b


@pytest.mark.parametrize("experimental", [False, True])
def test_onroad_tap_writes_nothing_while_automatic_speed_is_active(monkeypatch, experimental):
  from openpilot.selfdrive.ui.onroad import exp_button as m
  from openpilot.selfdrive.ui.onroad.bogpilot.bogpilot_hud import ArcTapButton
  for cls in (m.ExpButton, ArcTapButton):
    b = _tap_button(cls, monkeypatch, m, cp_long=True, experimental=experimental)
    assert b.enabled if cls is ArcTapButton else True
    b._handle_mouse_release(None)
    b._params.put_bool.assert_not_called()
    b._params.put.assert_not_called()
    b._params.remove.assert_not_called()
    assert b._hold_end_time is None


def test_onroad_tap_keeps_pre_automatic_speed_behaviour_without_it(monkeypatch):
  # AUTOMATIC_SPEED off (or a car without openpilot longitudinal control) keeps the old toggle path.
  from openpilot.common import bogpilot_autospeed
  from openpilot.selfdrive.ui.onroad import exp_button as m
  monkeypatch.setattr(bogpilot_autospeed, "AUTOMATIC_SPEED", False)
  b = _tap_button(m.ExpButton, monkeypatch, m, cp_long=True, experimental=False)
  b._handle_mouse_release(None)
  b._params.put_bool.assert_called_once_with("ExperimentalMode", True)
