"""file_toggles.registered_value checks the Params key registry once per process, then only reads the value."""
from openpilot.selfdrive.ui.onroad.bogpilot import file_toggles as ft


def test_registry_checked_once(monkeypatch):
  made = []

  class FakeParams:
    def __init__(self):
      made.append(self)

    def all_keys(self):
      return [b"BlindSpotPath"]

    def get(self, key):
      return True

  import openpilot.common.params as params_mod
  monkeypatch.setattr(params_mod, "Params", FakeParams)
  monkeypatch.setattr(ft, "_REGISTERED", {})
  for _ in range(10):
    assert ft.registered_value("BlindSpotPath") is True
  assert len(made) == 1
  assert ft.registered_value("RedesignUI") is None


def test_unregistered_key_is_none_without_rechecking(monkeypatch):
  made = []

  class FakeParams:
    def __init__(self):
      made.append(self)

    def all_keys(self):
      return []

  import openpilot.common.params as params_mod
  monkeypatch.setattr(params_mod, "Params", FakeParams)
  monkeypatch.setattr(ft, "_REGISTERED", {})
  for _ in range(5):
    assert ft.registered_value("BlindSpotPath") is None
  assert len(made) == 1
