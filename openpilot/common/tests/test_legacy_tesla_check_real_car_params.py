"""The legacy Tesla check reads the saved car from CarParamsPersistent when CarModel is unset, with the real CarParams schema (no
stand-in for _persistent_fingerprint). Without that read, the one-time Eco+ and Adaptive Accel Near Lead defaults never ran on a device
whose CarModel was empty, and the Park check for Driving Model and map downloads always answered "driving"."""
import pytest
from opendbc.car.structs import car

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.selfdrive.ui.bogpilot import onroad_policy as policy

LEGACY = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS")


def car_params_bytes(fingerprint: str) -> bytes:
  return car.CarParams.new_message(carFingerprint=fingerprint).to_bytes()


class FakeParams:
  def __init__(self, **vals):
    self.vals = {k: v for k, v in vals.items() if v is not None}
    self.puts = []

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    self.vals[key] = value
    self.puts.append(key)

  def invalidate(self):
    pass


@pytest.mark.parametrize("fingerprint", LEGACY)
def test_saved_car_params_identify_every_legacy_tesla(fingerprint):
  p = FakeParams(CarParamsPersistent=car_params_bytes(fingerprint))
  assert P._persistent_fingerprint(p) == fingerprint
  assert P.is_legacy_tesla_platform(p)
  assert P.legacy_tesla_decel_values(p) == {"DecelerationProfile": "2"}


@pytest.mark.parametrize("fingerprint", ("TESLA_MODEL_3", "TOYOTA_RAV4"))
def test_saved_car_params_of_other_cars_are_not_legacy(fingerprint):
  p = FakeParams(CarParamsPersistent=car_params_bytes(fingerprint))
  assert P._persistent_fingerprint(p) == fingerprint
  assert not P.is_legacy_tesla_platform(p) and P.legacy_tesla_decel_values(p) == {}


def test_unreadable_or_missing_car_params_are_not_legacy():
  assert P._persistent_fingerprint(FakeParams()) is None
  assert P._persistent_fingerprint(FakeParams(CarParamsPersistent=b"\x00garbage")) in (None, "")
  assert not P.is_legacy_tesla_platform(FakeParams(CarParamsPersistent=b"\x00garbage"))


def test_eco_moves_to_eco_plus_once_then_the_driver_choice_stays(tmp_path):
  p = FakeParams(CarParamsPersistent=car_params_bytes("TESLA_AP1_MODELS"), DecelerationProfile="1")
  assert P.apply_legacy_tesla_decel_eco_plus_once(p, bogpilot_dir=tmp_path, refresh=False) == ["DecelerationProfile"]
  assert p.vals["DecelerationProfile"] == "2" and P.decel_profile_marker_path(tmp_path).exists()
  p.vals["DecelerationProfile"] = "1"                 # the driver picks Eco again afterwards
  for _ in range(3):
    assert P.apply_legacy_tesla_decel_eco_plus_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.vals["DecelerationProfile"] == "1"


def test_eco_plus_already_chosen_is_left_alone(tmp_path):
  p = FakeParams(CarParamsPersistent=car_params_bytes("TESLA_AP1_MODELS"), DecelerationProfile="2")
  assert P.apply_legacy_tesla_decel_eco_plus_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.puts == [] and p.vals["DecelerationProfile"] == "2" and P.decel_profile_marker_path(tmp_path).exists()


def test_adaptive_lead_turns_on_once_from_saved_car_params(tmp_path):
  p = FakeParams(CarParamsPersistent=car_params_bytes("TESLA_AP1_MODELX"), AdaptiveAccelLead="0")
  assert P.apply_legacy_tesla_adaptive_lead_on_once(p, bogpilot_dir=tmp_path, refresh=False) == ["AdaptiveAccelLead"]
  p.vals["AdaptiveAccelLead"] = "0"
  assert P.apply_legacy_tesla_adaptive_lead_on_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.vals["AdaptiveAccelLead"] == "0"


class _UI:
  def __init__(self, gear):
    self.sm = {"carState": car.CarState.new_message(gearShifter=gear)}


@pytest.mark.parametrize("gear,parked", [("park", True), ("drive", False), ("reverse", False), ("neutral", False)])
def test_park_check_reads_the_real_gear(monkeypatch, gear, parked):
  s = policy.DriveState(started=lambda: True)
  monkeypatch.setattr(policy.DriveState, "_ui", staticmethod(lambda: _UI(gear)))
  assert s.parked() is parked
  assert policy.downloads_allowed(True, s.parked()) is parked
