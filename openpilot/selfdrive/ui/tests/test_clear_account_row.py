"""Device page row for Clear saved comma account (comma 3X tici UI and comma 4 mici UI): visibility, dialog, no per-frame reads."""
from types import SimpleNamespace

import pytest

from openpilot.system.bogpilot import clear_account as ca
from openpilot.system.ui.lib.application import gui_app


class CountingParams:
  def __init__(self, values):
    self.values = dict(values)
    self.gets = 0
    self.removed = []

  def get(self, key, *a, **k):
    self.gets += 1
    return self.values.get(key)

  def check_key(self, key):
    pass

  def remove(self, key):
    self.removed.append(key)
    self.values.pop(key, None)


FAKE = {"PairingEmail": "person@example.invalid", "PairingProvider": "example.invalid", "PrimeType": 1, "DongleId": "0000000000000000"}


@pytest.fixture(autouse=True, scope="module")
def _window():
  gui_app.init_window("clear account row test")
  yield


def _tici(params):
  from openpilot.selfdrive.ui.layouts.settings.device import DeviceLayout
  layout = DeviceLayout()
  layout._params = params
  return layout


def _mici(params, monkeypatch):
  from openpilot.selfdrive.ui.mici.layouts.settings.device.device_layout import DeviceLayoutMici
  from openpilot.selfdrive.ui import ui_state as ui_state_mod
  monkeypatch.setattr(ui_state_mod.ui_state, "params", params, raising=False)
  return DeviceLayoutMici()


def _both(monkeypatch):
  return [("tici", lambda p: _tici(p)), ("mici", lambda p: _mici(p, monkeypatch))]


@pytest.mark.parametrize("ui", ["tici", "mici"])
def test_row_hidden_then_shown_by_show_event(ui, monkeypatch):
  make = dict(_both(monkeypatch))[ui]
  params = CountingParams({"DongleId": "0000000000000000"})
  layout = make(params)
  layout.show_event()
  assert layout._clear_account_btn.is_visible is False
  params.values.update(FAKE)
  assert layout._clear_account_btn.is_visible is False       # nothing re-reads by itself
  layout.show_event()
  assert layout._clear_account_btn.is_visible is True


@pytest.mark.parametrize("ui", ["tici", "mici"])
def test_visibility_check_reads_params_only_on_show_not_per_frame(ui, monkeypatch):
  make = dict(_both(monkeypatch))[ui]
  params = CountingParams(FAKE)
  layout = make(params)
  layout.show_event()
  reads = params.gets
  for _ in range(500):
    layout._clear_account_btn.is_visible
  assert params.gets == reads


@pytest.mark.parametrize("ui", ["tici", "mici"])
def test_cloud_build_never_shows_the_row(ui, monkeypatch):
  make = dict(_both(monkeypatch))[ui]
  monkeypatch.setattr(ca, "is_cloud_free", lambda: False)
  layout = make(CountingParams(FAKE))
  layout.show_event()
  assert layout._clear_account_btn.is_visible is False


def test_tici_confirm_clears_and_cancel_keeps(monkeypatch):
  params = CountingParams(FAKE)
  layout = _tici(params)
  layout.show_event()
  base = len(gui_app._nav_stack)
  layout._clear_account_prompt()
  dialog = gui_app._nav_stack[-1]
  assert len(gui_app._nav_stack) == base + 1
  dialog._cancel_button_callback()
  assert params.removed == [] and layout._clear_account_btn.is_visible is True
  layout._clear_account_prompt()
  gui_app._nav_stack[-1]._confirm_button_callback()
  assert "PairingEmail" in params.removed and "DongleId" not in params.removed
  assert layout._clear_account_btn.is_visible is False


def test_tici_dialog_text_is_plain_driver_text():
  from openpilot.selfdrive.ui.layouts.settings.device import CLEAR_ACCOUNT_PROMPT
  assert "comma connect account" in CLEAR_ACCOUNT_PROMPT and "Your settings and drives stay" in CLEAR_ACCOUNT_PROMPT


def test_mici_confirm_clears(monkeypatch):
  params = CountingParams(FAKE)
  layout = _mici(params, monkeypatch)
  layout.show_event()
  assert layout._clear_account_btn.is_visible is True
  layout._clear_account_prompt()
  dialog = gui_app._nav_stack[-1]
  dialog._confirm_callback()          # what Clear does after the dialog closes
  assert "PairingProvider" in params.removed and "DongleId" not in params.removed
  assert layout._clear_account_btn.is_visible is False
