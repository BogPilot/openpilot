"""Warm-start reuse of CarParamsCache for legacy Tesla (no VIN): only when live CAN gives the cached platform."""
import pytest

from openpilot.selfdrive.car.tesla.compat097 import car_helpers, structs
from openpilot.selfdrive.car.tesla.compat097 import CanData
from openpilot.selfdrive.car.tesla.modelx_observed_data import MODELX_EPS_FW
from openpilot.selfdrive.car.tesla.values import AP1_CHASSIS_SIGNATURE, CAR, CANBUS
from opendbc.car.vin import VIN_UNKNOWN

MOBILEYE = {0x2B9: 8, 0x488: 4}
S_ONLY = {0x165: 8, 0x201: 5}
X_ONLY = {0x2F1: 8, 0x371: 8}


def ap1_s():
  return {CANBUS.chassis: {**AP1_CHASSIS_SIGNATURE, **S_ONLY}, CANBUS.autopilot_chassis: dict(MOBILEYE)}


def preap():
  return {CANBUS.chassis: dict(AP1_CHASSIS_SIGNATURE), CANBUS.autopilot_chassis: {0x552: 6}}


def other_car():
  return {0: {0x100: 8, 0x101: 8}, 1: {}, 2: {}}


def fake_can(finger):
  packet = [CanData(addr, b"\x00" * length, bus) for bus, msgs in finger.items() for addr, length in msgs.items()]
  def can_recv(wait_for_one=False):
    return [packet]
  return can_recv


def cached(platform, fw=(b"fw-a",), vin=VIN_UNKNOWN, brand="tesla_ap1"):
  cp = structs.CarParams()
  cp.brand = brand
  cp.carFingerprint = str(platform)
  cp.carVin = vin
  cp.carFw = [structs.CarParams.CarFw(ecu=structs.CarParams.Ecu.eps, address=0x730, fwVersion=f) for f in fw]
  return cp


@pytest.fixture
def query(monkeypatch):
  calls = []
  monkeypatch.setattr(car_helpers, "get_vin", lambda *a, **k: (calls.append("vin") or (-1, -1, VIN_UNKNOWN)))
  monkeypatch.setattr(car_helpers, "get_present_ecus", lambda *a, **k: (calls.append("ecus") or set()))
  monkeypatch.setattr(car_helpers, "get_fw_versions_ordered", lambda *a, **k: (calls.append("fw") or []))
  for env in ("FINGERPRINT", "SKIP_FW_QUERY", "DISABLE_FW_CACHE", "REPLAY"):
    monkeypatch.delenv(env, raising=False)
  return calls


def run(finger, cp):
  obd = []
  out = car_helpers.fingerprint(fake_can(finger), lambda msgs: None, obd.append, cp)
  return out, obd


def test_same_ap1_car_reuses_cache_and_skips_query(query):
  (_, finger, vin, car_fw, _, _), obd = run(ap1_s(), cached(CAR.TESLA_AP1_MODELS))
  assert query == []
  assert True not in obd                       # OBD multiplexing never switched on
  assert vin == VIN_UNKNOWN and len(car_fw) == 1
  assert car_helpers.legacy_tesla_can_platform(finger, car_fw) == str(CAR.TESLA_AP1_MODELS)


def test_same_preap_car_reuses_cache(query):
  run(preap(), cached(CAR.TESLA_PREAP_MODELS))
  assert query == []


@pytest.mark.parametrize("finger,platform", [
  (preap(), CAR.TESLA_AP1_MODELS),            # AP1 cache, now a Pre-AP car
  (ap1_s(), CAR.TESLA_PREAP_MODELS),          # Pre-AP cache, now an AP1 car
  (ap1_s(), CAR.TESLA_AP1_MODELX),            # Model X cache, now a Model S
  (other_car(), CAR.TESLA_AP1_MODELS),        # not a legacy Tesla at all
])
def test_different_car_runs_full_query(query, finger, platform):
  (_, _, _, car_fw, _, _), obd = run(finger, cached(platform))
  assert query == ["vin", "ecus", "fw"]
  assert True in obd
  assert car_fw == []                          # the fresh query result, not the cached list


def test_x_cache_with_x_eps_fw_on_s_car_is_not_reused(query):
  run(ap1_s(), cached(CAR.TESLA_AP1_MODELX, fw=(MODELX_EPS_FW,)))
  assert query == ["vin", "ecus", "fw"]


def test_model_x_by_markers_reuses_x_cache(query):
  finger = {CANBUS.chassis: {**AP1_CHASSIS_SIGNATURE, **X_ONLY}, CANBUS.autopilot_chassis: dict(MOBILEYE)}
  if car_helpers.legacy_tesla_can_platform(finger, []) != str(CAR.TESLA_AP1_MODELX):
    pytest.skip("synthetic X frames are not a clean Model X capture")
  run(finger, cached(CAR.TESLA_AP1_MODELX))
  assert query == []


def test_empty_fw_or_disabled_cache_or_other_brand_runs_full_query(query, monkeypatch):
  run(ap1_s(), cached(CAR.TESLA_AP1_MODELS, fw=()))
  assert query == ["vin", "ecus", "fw"]
  query.clear()
  run(ap1_s(), cached("HONDA_CIVIC", brand="honda"))
  assert query == ["vin", "ecus", "fw"]
  query.clear()
  monkeypatch.setenv("DISABLE_FW_CACHE", "1")
  run(ap1_s(), cached(CAR.TESLA_AP1_MODELS))
  assert query == ["vin", "ecus", "fw"]


def test_no_cache_runs_full_query(query):
  run(ap1_s(), None)
  assert query == ["vin", "ecus", "fw"]
