"""Pre-AP Model S without a Comma Pedal is auto-detected from the chassis bus + no DAS frames + the gateway car
configuration (0x398). Every unsure case falls back to the old result (not detected, Car Selection needed)."""
from types import SimpleNamespace as NS

import pytest

from opendbc.can.packer import CANPacker
from opendbc.car import car_helpers
from opendbc.car.tesla_ap1.preap import detection as det
from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
from opendbc.car.tesla_ap1.values import AP1_CHASSIS_SIGNATURE, CAR, CANBUS

PREAP_CFG = dict(GTW_dasHw=0, GTW_forwardRadarHw=0, GTW_brakeHwType=0, GTW_autopilot=0, GTW_chassisType=0, GTW_airSuspensionInstalled=1)
AP1_CFG = dict(GTW_dasHw=0, GTW_forwardRadarHw=1, GTW_brakeHwType=2, GTW_autopilot=0, GTW_chassisType=0, GTW_airSuspensionInstalled=1)
DAS_BUS2 = {0x399: 8, 0x2B9: 8, 0x488: 4, 0x309: 8, 0x3A9: 8, 0x239: 8, 0x219: 3}


def payload(vals):
  _, dat, _ = CANPacker("tesla_ap1_can").make_can_msg("GTW_carConfig", 0, vals)
  return bytes(dat)


def cfg(vals):
  return det.car_config(payload(vals))


def fp(bus0_extra=None, bus2=None):
  bus0 = dict(AP1_CHASSIS_SIGNATURE)
  bus0[0x398] = 8
  bus0.update(bus0_extra or {})
  return {CANBUS.chassis: bus0, CANBUS.autopilot_chassis: dict(bus2 or {})}



@pytest.fixture
def autodetect_on(monkeypatch):
  monkeypatch.setattr(det, "PREAP_NOPEDAL_AUTODETECT", True)


def test_autodetect_is_on_by_default():
  assert det.PREAP_NOPEDAL_AUTODETECT is True
  assert det.detect_preap_candidate(fp(), cfg(PREAP_CFG)) == CAR.TESLA_PREAP_MODELS
  assert det.needs_car_config(fp())

def test_decoder_matches_the_dbc():
  c = cfg(dict(GTW_dasHw=2, GTW_forwardRadarHw=1, GTW_brakeHwType=2, GTW_autopilot=3, GTW_chassisType=1))
  assert c == {"dasHw": 2, "forwardRadarHw": 1, "chassisType": 1, "brakeHwType": 2, "autopilot": 3}
  assert det.car_config(b"\x00" * 7) is None and det.car_config(None) is None


def test_no_pedal_preap_is_detected_with_the_gateway_config(autodetect_on):
  f = fp()
  assert detect_ap1_candidate(f) is None
  assert det.detect_preap_candidate(f, cfg(PREAP_CFG)) == CAR.TESLA_PREAP_MODELS


def test_no_config_seen_is_not_detected(autodetect_on):
  assert det.detect_preap_candidate(fp(), None) is None


def test_ap1_with_camera_unplugged_is_never_preap(autodetect_on):
  # bus 2 silent and no DAS frames on bus 0: only the gateway config tells it apart
  assert det.detect_preap_candidate(fp(), cfg(AP1_CFG)) is None
  for k, v in (("GTW_forwardRadarHw", 1), ("GTW_brakeHwType", 2), ("GTW_brakeHwType", 1), ("GTW_dasHw", 1),
               ("GTW_autopilot", 1), ("GTW_chassisType", 1)):
    assert det.detect_preap_candidate(fp(), cfg({**PREAP_CFG, k: v})) is None, k


def test_any_das_frame_blocks_it(autodetect_on):
  for addr, length in DAS_BUS2.items():
    assert det.detect_preap_candidate(fp(bus2={addr: length}), cfg(PREAP_CFG)) is None, hex(addr)
    assert det.detect_preap_candidate(fp(bus0_extra={addr: length}), cfg(PREAP_CFG)) is None, hex(addr)


def test_pedal_cars_unchanged():
  assert det.detect_preap_candidate(fp(bus2={0x552: 6})) == CAR.TESLA_PREAP_MODELS
  assert det.detect_preap_candidate(fp(bus2={0x552: 6}), cfg(AP1_CFG)) == CAR.TESLA_PREAP_MODELS   # old rule, as before


def test_wrong_chassis_is_not_detected(autodetect_on):
  f = fp(); f[CANBUS.chassis].pop(0x370)
  assert det.detect_preap_candidate(f, cfg(PREAP_CFG)) is None


def test_switch_off_restores_the_old_rule(monkeypatch):
  monkeypatch.setattr(det, "PREAP_NOPEDAL_AUTODETECT", False)
  assert det.detect_preap_candidate(fp(), cfg(PREAP_CFG)) is None
  assert not det.needs_car_config(fp())


def _feed(frames_per_packet, n_packets, cfg_at=None, cfg_dat=None, chassis=True):
  sent = {"k": 0}
  base = [NS(src=0, address=a, dat=b"\x00" * l) for a, l in AP1_CHASSIS_SIGNATURE.items()] if chassis else \
         [NS(src=0, address=0x123, dat=b"\x00" * 8)]
  # also put them on bus 1, so the legacy fingerprint candidates on both buses run out as on a real car
  base = base + [NS(src=1, address=m.address, dat=m.dat) for m in base]
  def can_recv(wait_for_one=False):
    k = sent["k"]; sent["k"] += 1
    pkt = list(base)
    if cfg_at is not None and k == cfg_at:
      pkt.append(NS(src=0, address=0x398, dat=cfg_dat))
    return [pkt]
  return can_recv, sent


def test_fingerprinting_waits_for_the_1hz_config_on_a_candidate_bus(autodetect_on):
  can_recv, sent = _feed(1, 300, cfg_at=150, cfg_dat=payload(PREAP_CFG))
  _, finger = car_helpers.can_fingerprint(can_recv)
  assert car_helpers.LAST_CAR_CONFIG == payload(PREAP_CFG)
  assert sent["k"] <= 160


def test_fingerprinting_still_caps_at_2s_without_config(autodetect_on):
  can_recv, sent = _feed(1, 400)
  car_helpers.can_fingerprint(can_recv)
  assert car_helpers.LAST_CAR_CONFIG is None and sent["k"] <= 205


def test_other_cars_do_not_wait():
  can_recv, sent = _feed(1, 400, chassis=False)
  car_helpers.can_fingerprint(can_recv)
  assert sent["k"] <= 105


# --- cached CarParams on a later onroad start (legacy_tesla_can_platform in the legacy Tesla cache check) ---

from opendbc.car import structs  # noqa: E402
from opendbc.car.can_definitions import CanData  # noqa: E402
from opendbc.car.vin import VIN_UNKNOWN  # noqa: E402


def _live_can(finger, cfg_dat=None):
  """Every frame in finger on every packet; 0x398 carries cfg_dat when given."""
  packet = [CanData(addr, cfg_dat if (addr == 0x398 and cfg_dat is not None) else b"\x00" * length, bus)
            for bus, msgs in finger.items() for addr, length in msgs.items()]
  def can_recv(wait_for_one=False):
    return [packet]
  return can_recv


def _cached(platform):
  cp = structs.CarParams()
  cp.brand = "tesla_ap1"
  cp.carFingerprint = str(platform)
  cp.carVin = VIN_UNKNOWN
  cp.carFw = [structs.CarParams.CarFw(ecu=structs.CarParams.Ecu.eps, address=0x730, fwVersion=b"fw-a")]
  return cp


@pytest.fixture
def fw_query(monkeypatch):
  calls = []
  monkeypatch.setattr(car_helpers, "get_vin", lambda *a, **k: (calls.append("vin") or (-1, -1, VIN_UNKNOWN)))
  monkeypatch.setattr(car_helpers, "get_present_ecus", lambda *a, **k: (calls.append("ecus") or set()))
  monkeypatch.setattr(car_helpers, "get_fw_versions_ordered", lambda *a, **k: (calls.append("fw") or []))
  for env in ("FINGERPRINT", "SKIP_FW_QUERY", "DISABLE_FW_CACHE", "REPLAY"):
    monkeypatch.delenv(env, raising=False)
  return calls


def _cached_boot(finger, cfg_dat, cp):
  obd = []
  out = car_helpers.fingerprint(_live_can(finger, cfg_dat), lambda msgs: None, obd.append, cp)
  return out, obd


def _nopedal_fp():
  f = fp()
  f[1] = dict(f[CANBUS.chassis])  # bus 1 carries the same chassis frames, as on the car
  return f


def test_cached_boot_reuses_carparams_on_a_no_pedal_preap_with_0x398(autodetect_on, fw_query):
  (candidate, finger, _, _, _, _), obd = _cached_boot(_nopedal_fp(), payload(PREAP_CFG), _cached(CAR.TESLA_PREAP_MODELS))
  assert fw_query == []                       # cache hit: no VIN / FW query
  assert True not in obd                      # OBD multiplexing never switched on
  assert car_helpers.LAST_CAR_CONFIG == payload(PREAP_CFG)
  assert car_helpers.legacy_tesla_can_platform(finger, []) == str(CAR.TESLA_PREAP_MODELS)


def test_cached_boot_without_0x398_does_not_reuse_the_preap_cache(autodetect_on, fw_query):
  f = _nopedal_fp()
  for bus in f.values():
    bus.pop(0x398, None)
  (_, finger, _, _, _, _), _ = _cached_boot(f, None, _cached(CAR.TESLA_PREAP_MODELS))
  assert car_helpers.LAST_CAR_CONFIG is None
  assert car_helpers.legacy_tesla_can_platform(finger, []) is None
  assert fw_query == ["vin", "ecus", "fw"]    # full query, as before


def test_cached_boot_with_an_ap1_gateway_config_is_not_taken_for_preap(autodetect_on, fw_query):
  # an AP1 car with its camera unplugged: same chassis frames, but 0x398 says radar + AP1 brake
  (_, finger, _, _, _, _), _ = _cached_boot(_nopedal_fp(), payload(AP1_CFG), _cached(CAR.TESLA_PREAP_MODELS))
  assert car_helpers.legacy_tesla_can_platform(finger, []) is None
  assert fw_query == ["vin", "ecus", "fw"]


def test_cached_boot_with_das_frames_is_not_taken_for_preap(autodetect_on, fw_query):
  (_, finger, _, _, _, _), _ = _cached_boot(fp(bus2=DAS_BUS2), payload(PREAP_CFG), _cached(CAR.TESLA_PREAP_MODELS))
  # DAS frames make it an AP1 car, never Pre-AP, so the Pre-AP cache is not reused
  assert car_helpers.legacy_tesla_can_platform(finger, []) != str(CAR.TESLA_PREAP_MODELS)
  assert fw_query == ["vin", "ecus", "fw"]


def test_cached_boot_pedal_preap_and_ap1_still_reuse_cache(fw_query):
  pedal = {CANBUS.chassis: dict(AP1_CHASSIS_SIGNATURE), CANBUS.autopilot_chassis: {0x552: 6}}
  _cached_boot(pedal, None, _cached(CAR.TESLA_PREAP_MODELS))
  assert fw_query == []
