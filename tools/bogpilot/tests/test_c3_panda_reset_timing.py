"""reset_internal_panda() and recover_internal_panda() in openpilot/common/hardware/comma/hardware.py.

Host-only: GPIO calls and time.sleep are recorded, so no pin is touched and nothing waits.
"""
import pytest

from openpilot.common.hardware.comma import hardware as hw
from openpilot.common.hardware.comma.pins import GPIO


class Recorder:
  def __init__(self):
    self.events = []

  def gpio_init(self, pin, output):
    self.events.append(("init", pin, output))

  def gpio_set(self, pin, value):
    self.events.append(("set", pin, bool(value)))

  def sleep(self, seconds):
    self.events.append(("sleep", seconds))


@pytest.fixture
def rec(monkeypatch):
  r = Recorder()
  monkeypatch.setattr(hw, "gpio_init", r.gpio_init)
  monkeypatch.setattr(hw, "gpio_set", r.gpio_set)
  monkeypatch.setattr(hw.time, "sleep", r.sleep)
  return r


def _hardware(monkeypatch, device):
  h = hw.HardwareComma.__new__(hw.HardwareComma)
  monkeypatch.setattr(h, "get_device_type", lambda: device)
  return h


RST, BOOT0 = GPIO.STM_RST_N, GPIO.STM_BOOT0


@pytest.mark.parametrize("device, hold", [("tici", 1.0), ("tizi", 0.01), ("mici", 0.01)])
def test_reset_sequence_and_hold(rec, monkeypatch, device, hold):
  _hardware(monkeypatch, device).reset_internal_panda()
  assert rec.events == [
    ("init", RST, True), ("init", BOOT0, True),
    ("set", RST, True), ("set", BOOT0, False),
    ("sleep", hold),
    ("set", RST, False),
  ]


@pytest.mark.parametrize("device, hold", [("tici", 0.5), ("tizi", 0.01), ("mici", 0.01)])
def test_recover_sequence_and_holds(rec, monkeypatch, device, hold):
  _hardware(monkeypatch, device).recover_internal_panda()
  assert rec.events == [
    ("init", RST, True), ("init", BOOT0, True),
    ("set", RST, True), ("set", BOOT0, True),
    ("sleep", hold),
    ("set", RST, False),
    ("sleep", hold),
    ("set", BOOT0, False),
  ]


def test_comma_3_holds_match_the_comma_3_release(rec, monkeypatch):
  h = _hardware(monkeypatch, "tici")
  h.reset_internal_panda()
  assert [e[1] for e in rec.events if e[0] == "sleep"] == [1.0]
  rec.events.clear()
  h.recover_internal_panda()
  assert [e[1] for e in rec.events if e[0] == "sleep"] == [0.5, 0.5]
  # BOOT0 stays high from before reset is released until after it, so the panda comes up in DFU
  names = rec.events
  assert names.index(("set", BOOT0, True)) < names.index(("set", RST, False)) < names.index(("set", BOOT0, False))
