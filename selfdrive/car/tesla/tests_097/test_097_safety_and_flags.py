"""0.9.7 legacy Tesla safety headers, flags, and Panda compatibility tests."""
from __future__ import annotations

from pathlib import Path

from panda import Panda
from openpilot.selfdrive.car.tesla.compat097 import gen_empty_fingerprint
from openpilot.selfdrive.car.tesla.interface import CarInterface
from openpilot.selfdrive.car.tesla.safety_flags import TeslaAp1SafetyFlags
from openpilot.selfdrive.car.tesla.values import AP1_CHASSIS_SIGNATURE, CAR

ROOT = Path(__file__).resolve().parents[4]
SAFETY_DIR = ROOT / "panda/board/safety"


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


def test_legacy_tesla_safety_headers_present_and_wired():
  for name in ("safety_tesla.h", "tesla_ap1.h", "tesla_preap.h", "tesla_preap_radar.h", "tesla_safety_compat.h"):
    assert (SAFETY_DIR / name).is_file(), f"missing {name}"

  safety_h = (ROOT / "panda/board/safety.h").read_text()
  assert "bool safety_disable_forwarding = false;" in safety_h
  assert "const bool safety_allowed = whitelisted && current_hooks->tx(to_send);" in safety_h

  preap_h = (SAFETY_DIR / "tesla_preap.h").read_text()
  assert "safety_disable_forwarding = true;" in preap_h


def test_panda_flag_tesla_long_control_matches_0112():
  assert Panda.FLAG_TESLA_LONG_CONTROL == 1
  assert int(TeslaAp1SafetyFlags.LONG_CONTROL) == 1
  assert int(TeslaAp1SafetyFlags.AP1) == 8
  assert int(TeslaAp1SafetyFlags.PREAP) == 32


def test_ap1_models_and_modelx_safety_params():
  for cand in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX):
    cp = CarInterface.get_params(cand, _ap1_fp(), [], True, None, docs=False)
    assert cp.carName == "tesla"
    assert cp.brand == "tesla_ap1"
    assert not cp.dashcamOnly
    assert str(cp.safetyConfigs[0].safetyModel) == "tesla"
    param = int(cp.safetyConfigs[0].safetyParam)
    assert param & int(TeslaAp1SafetyFlags.AP1)
    assert not (param & int(TeslaAp1SafetyFlags.PREAP))


def test_preap_models_safety_params():
  cp = CarInterface.get_params(CAR.TESLA_PREAP_MODELS, _preap_fp(), [], True, None, docs=False)
  assert cp.carName == "tesla"
  assert cp.brand == "tesla_ap1"
  assert not cp.dashcamOnly
  assert str(cp.safetyConfigs[0].safetyModel) == "tesla"
  param = int(cp.safetyConfigs[0].safetyParam)
  assert param & int(TeslaAp1SafetyFlags.PREAP)
  assert not (param & int(TeslaAp1SafetyFlags.AP1))


def test_tinkla_symbols_and_files_preserved():
  assert "Tinkla" in (ROOT / "selfdrive/car/tesla/values.py").read_text() or "Tinkla" in (ROOT / "selfdrive/car/tesla/carstate.py").read_text()
  assert not (ROOT / "selfdrive/car/tesla/upstream_legacy_modelx_data.py").exists()
