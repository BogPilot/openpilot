"""Screen Brightness: a manual value is the real backlight level. 0% onroad ("screen off while driving") turns the backlight
off, with no software dim, as before openpilot 1.0. Auto keeps openpilot 1.0's floor and dim."""
from types import SimpleNamespace

import openpilot.selfdrive.ui.ui_state as us


class Store:
  def __init__(self, **vals):
    self.vals = {"DeviceManagement": "1", "ScreenManagement": "1", **vals}

  def get_bool(self, key, default=False):
    v = self.vals.get(key)
    return default if v is None else str(v) in ("1", "True", "true")

  def get(self, key, default=None):
    return self.vals.get(key, default)

  def raw(self, key):
    return self.vals.get(key)

  def get_float(self, key, default=0.0):
    v = self.vals.get(key)
    return default if v is None else float(v)

  def get_int(self, key, default=0):
    v = self.vals.get(key)
    return default if v is None else int(float(v))


class Filter:
  def update(self, x):
    return x


def run(monkeypatch, store, started=True, light=50.0):
  dims = []
  monkeypatch.setattr(us, "bp_device_store", lambda: store)
  monkeypatch.setattr(us, "ui_state", SimpleNamespace(started=started, light_sensor=light))
  monkeypatch.setattr(us.gui_app, "set_dim", dims.append)
  dev = object.__new__(us.Device)
  dev._offroad_brightness, dev._brightness_filter, dev._awake = 50, Filter(), True
  dev._last_brightness, dev._brightness_target = -1, -1
  dev._brightness_event = SimpleNamespace(set=lambda: None)
  dev._bp_attention = lambda: False
  dev._update_brightness()
  return dev._brightness_target, dims[-1]


def test_manual_zero_onroad_turns_the_backlight_off(monkeypatch):
  from openpilot.selfdrive.ui.bogpilot import phase3_device_controls_runtime as rt
  store = Store(ScreenBrightnessOnroad="0")
  assert rt.screen_enabled(store) and rt.manual_brightness(store, True)
  assert run(monkeypatch, store) == (0, 0.0)


def test_manual_low_value_is_used_as_is(monkeypatch):
  from openpilot.selfdrive.ui.bogpilot import phase3_device_controls_runtime as rt
  store = Store(ScreenBrightnessOnroad="10")
  assert rt.screen_enabled(store) and rt.manual_brightness(store, True)
  assert run(monkeypatch, store) == (10, 0.0)


def test_auto_keeps_the_1_0_floor(monkeypatch):
  target, dim = run(monkeypatch, Store(ScreenBrightnessOnroad="101"), light=0.0)
  assert target == us.BACKLIGHT_MIN and dim >= 0.0
