"""0.9.7 car_helpers auto-detect order, Car Selection fallback, brand, and BSM tests."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from openpilot.selfdrive.car import car_helpers as ch097
from openpilot.selfdrive.car.tesla.compat097 import gen_empty_fingerprint, structs
from openpilot.selfdrive.car.tesla.interface import CarInterface
from openpilot.selfdrive.car.tesla.values import AP1_CHASSIS_SIGNATURE, CAR, ForcedFingerprint
from opendbc.car import car_helpers as ch_compat
from opendbc.car.vin import VIN_UNKNOWN

ROOT = Path(__file__).resolve().parents[4]


def _ap1_fp():
  fp = gen_empty_fingerprint()
  fp[0] = dict(AP1_CHASSIS_SIGNATURE)
  fp[2] = {0x2B9: 8, 0x488: 4, 0x399: 8}
  return fp


def _preap_fp():
  fp = gen_empty_fingerprint()
  fp[0] = dict(AP1_CHASSIS_SIGNATURE)
  fp[2] = {0x552: 6}
  return fp


def test_enable_bsm_enabled_for_ap1_s_and_x_only():
  cp_s = CarInterface.get_params(CAR.TESLA_AP1_MODELS, _ap1_fp(), [], True, SimpleNamespace(), docs=False)
  cp_x = CarInterface.get_params(CAR.TESLA_AP1_MODELX, _ap1_fp(), [], True, SimpleNamespace(), docs=False)
  cp_preap = CarInterface.get_params(CAR.TESLA_PREAP_MODELS, _preap_fp(), [], True, SimpleNamespace(), docs=False)

  assert cp_s.enableBsm is True
  assert cp_x.enableBsm is True
  assert cp_preap.enableBsm is False


def test_097_car_helpers_wires_preap_wait_cache_autodetect_and_brand():
  src = (ROOT / "selfdrive/car/car_helpers.py").read_text()
  assert "LAST_CAR_CONFIG" in src
  assert "needs_car_config" in src
  assert "legacy_tesla_can_platform" in src
  assert "detect_ap1_candidate(fingerprints, car_fw)" in src
  assert "detect_preap_candidate(" in src
  assert "ForcedFingerprint(fingerprints)" in src
  assert 'CP.brand = "tesla_ap1" if is_ap1_family(candidate) else CP.carName' in src


def test_autodetect_beats_saved_car_selection_fallback(monkeypatch):
  fp = _ap1_fp()
  monkeypatch.setattr(ch_compat, "fingerprint",
                      lambda *a: (None, fp, VIN_UNKNOWN, [], structs.CarParams.FingerprintSource.can, True))
  ci = ch_compat.get_car(
    lambda *a: [], lambda *a: None, lambda *a: None, True, False,
    cached_params=None,
    fingerprint_override=lambda detected: (detected or CAR.TESLA_PREAP_MODELS, detected is None),
  )
  assert ci.CP.carFingerprint == CAR.TESLA_AP1_MODELS
  assert ci.CP.brand == "tesla_ap1"
  assert ci.CP.fingerprintSource == structs.CarParams.FingerprintSource.can


def test_forced_fingerprint_wraps_legacy_tesla_and_sets_brand(monkeypatch):
  fp = _preap_fp()
  monkeypatch.setattr(ch_compat, "fingerprint",
                      lambda *a: (None, fp, VIN_UNKNOWN, [], structs.CarParams.FingerprintSource.can, True))
  ci = ch_compat.get_car(
    lambda *a: [], lambda *a: None, lambda *a: None, True, False,
    cached_params=None,
    fingerprint_override=lambda detected: (CAR.TESLA_AP1_MODELS, True),
  )
  assert ci.CP.dashcamOnly is True
  assert ci.CP.brand == "tesla_ap1"
  assert ci.CP.fingerprintSource == structs.CarParams.FingerprintSource.fixed


def test_097_legacy_tesla_can_platform_order():
  assert ch097.legacy_tesla_can_platform(_ap1_fp()) == CAR.TESLA_AP1_MODELS
  assert ch097.legacy_tesla_can_platform(_preap_fp()) == CAR.TESLA_PREAP_MODELS
  assert isinstance(ForcedFingerprint(_ap1_fp()), dict)
