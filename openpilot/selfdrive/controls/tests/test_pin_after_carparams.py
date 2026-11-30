"""Runtime order in plannerd and radard main(): CarParams read -> state built -> config_realtime_process(7, CTRL_LOW) -> loop."""
import pytest
from opendbc.car.structs import car

from openpilot.common.realtime import Priority
from openpilot.selfdrive.controls import plannerd, radard


class _Stop(Exception):
  pass


def _cp_bytes():
  cp = car.CarParams.new_message()
  cp.brand = "mock"
  cp.carFingerprint = "MOCK"
  return cp.to_bytes()


def _harness(monkeypatch, mod, events):
  class P:
    def get(self, key, block=False):
      events.append(("params_get", key, block))
      return _cp_bytes()

  class SM(dict):
    def __init__(self, *a, **k):
      events.append(("submaster",))
      self.updated = {}
    def update(self, *a, **k):
      events.append(("loop",))
      raise _Stop

  class PM:
    def __init__(self, *a, **k):
      events.append(("pubmaster",))

  monkeypatch.setattr(mod, "Params", P)
  monkeypatch.setattr(mod.messaging, "SubMaster", SM)
  monkeypatch.setattr(mod.messaging, "PubMaster", PM)
  monkeypatch.setattr(mod, "config_realtime_process", lambda core, prio: events.append(("pin", core, prio)))


def _check(events):
  names = [e[0] for e in events]
  assert names.count("pin") == 1 and names.count("loop") == 1
  pin = names.index("pin")
  assert events[pin][1:] == (7, Priority.CTRL_LOW)
  cp = names.index("params_get")
  assert events[cp][1:] == ("CarParams", True)
  assert cp < names.index("submaster") < pin and names.index("pubmaster") < pin
  assert pin == names.index("loop") - 1                       # nothing runs between the pin and the first loop step


def test_plannerd_pins_after_carparams_and_state(monkeypatch):
  events = []
  _harness(monkeypatch, plannerd, events)
  monkeypatch.setattr(plannerd, "LongitudinalPlanner", lambda CP: events.append(("state",)))
  monkeypatch.setattr(plannerd, "LaneDepartureWarning", lambda: None)
  with pytest.raises(_Stop):
    plannerd.main()
  _check(events)
  assert [e[0] for e in events].index("state") < [e[0] for e in events].index("pin")


def test_radard_pins_after_carparams_and_state(monkeypatch):
  events = []
  _harness(monkeypatch, radard, events)
  monkeypatch.setattr(radard, "RadarD", lambda *a, **k: events.append(("state",)))
  from openpilot.selfdrive.controls.lib import bogpilot_radar
  monkeypatch.setattr(bogpilot_radar, "BogPilotRadar", lambda CP: events.append(("bp_state",)))
  with pytest.raises(_Stop):
    radard.main()
  _check(events)
  names = [e[0] for e in events]
  assert names.index("state") < names.index("pin") and names.index("bp_state") < names.index("pin")
