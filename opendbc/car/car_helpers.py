from __future__ import annotations

import os
import time
from types import SimpleNamespace

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.car import gen_empty_fingerprint
from openpilot.selfdrive.car.fw_versions import get_fw_versions_ordered, get_present_ecus, match_fw_to_car
from openpilot.selfdrive.car.fingerprints import eliminate_incompatible_cars, all_legacy_fingerprint_cars
from openpilot.selfdrive.car.vin import VIN_UNKNOWN, get_vin, is_valid_vin
from opendbc.car import structs

FRAME_FINGERPRINT = 100
LAST_CAR_CONFIG: bytes | None = None


def can_fingerprint(can_recv) -> tuple[str | None, dict[int, dict]]:
  finger = gen_empty_fingerprint()
  candidate_cars = {i: all_legacy_fingerprint_cars() for i in [0, 1]}
  global LAST_CAR_CONFIG
  LAST_CAR_CONFIG = None
  from openpilot.selfdrive.car.tesla.preap.detection import GTW_CAR_CONFIG, needs_car_config
  frame = 0
  car_fingerprint = None
  done = False

  while not done:
    can_packets = can_recv(wait_for_one=True)
    for can_packet in can_packets:
      frames = can_packet.can if hasattr(can_packet, "can") else can_packet
      for can in frames:
        if can.src < 128:
          if can.src not in finger:
            finger[can.src] = {}
          finger[can.src][can.address] = len(can.dat)
          if can.src == 0 and can.address == GTW_CAR_CONFIG and LAST_CAR_CONFIG is None:
            LAST_CAR_CONFIG = bytes(can.dat)

        for b in candidate_cars:
          if can.src == b and can.address < 0x800 and can.address not in (0x7df, 0x7e0, 0x7e8):
            candidate_cars[b] = eliminate_incompatible_cars(can, candidate_cars[b])

      for b in candidate_cars:
        if len(candidate_cars[b]) == 1 and frame > FRAME_FINGERPRINT:
          car_fingerprint = candidate_cars[b][0]

      waiting = LAST_CAR_CONFIG is None and needs_car_config(finger)
      failed = (all(len(cc) == 0 for cc in candidate_cars.values()) and frame > FRAME_FINGERPRINT and not waiting) or frame > 200
      succeeded = car_fingerprint is not None
      done = failed or succeeded

      frame += 1

  return car_fingerprint, finger


def legacy_tesla_can_platform(finger, car_fw) -> str | None:
  from openpilot.selfdrive.car.tesla.modelx_fingerprint import detect_ap1_candidate
  from openpilot.selfdrive.car.tesla.preap.detection import detect_preap_candidate
  try:
    candidate = detect_ap1_candidate(finger, car_fw)
    if candidate is None:
      candidate = detect_preap_candidate(finger)
  except Exception:
    return None
  return None if candidate is None else str(candidate)


def fingerprint(can_recv, can_send, set_obd_multiplexing, cached_params):
  fixed_fingerprint = os.environ.get("FINGERPRINT", "")
  skip_fw_query = os.environ.get("SKIP_FW_QUERY", False)
  disable_fw_cache = os.environ.get("DISABLE_FW_CACHE", False)
  ecu_rx_addrs = set()

  start_time = time.monotonic()
  early_can = None
  if not skip_fw_query:
    use_cache = (
      cached_params is not None
      and getattr(cached_params, "brand", "") != "mock"
      and getattr(cached_params, "carName", "") != "mock"
      and len(cached_params.carFw) > 0
      and (cached_params.carVin != VIN_UNKNOWN or os.environ.get("REPLAY"))
      and not disable_fw_cache
    )
    if (
      not use_cache
      and not disable_fw_cache
      and cached_params is not None
      and getattr(cached_params, "brand", "") == "tesla_ap1"
      and len(cached_params.carFw) > 0
    ):
      set_obd_multiplexing(False)
      can_recv()
      early_can = can_fingerprint(can_recv)
      live_platform = legacy_tesla_can_platform(early_can[1], cached_params.carFw)
      use_cache = live_platform is not None and live_platform == cached_params.carFingerprint
      if not use_cache:
        early_can = None

    if use_cache:
      cloudlog.warning("Using cached CarParams")
      vin_rx_addr, vin_rx_bus, vin = -1, -1, cached_params.carVin
      car_fw = list(cached_params.carFw)
      cached = True
    else:
      set_obd_multiplexing(True)
      vin_rx_addr, vin_rx_bus, vin = get_vin(can_recv, can_send, (0, 1))
      ecu_rx_addrs = get_present_ecus(can_recv, can_send, set_obd_multiplexing)
      car_fw = get_fw_versions_ordered(can_recv, can_send, set_obd_multiplexing, vin, ecu_rx_addrs)
      cached = False

    exact_fw_match, fw_candidates = match_fw_to_car(car_fw, vin)
  else:
    vin_rx_addr, vin_rx_bus, vin = -1, -1, VIN_UNKNOWN
    exact_fw_match, fw_candidates, car_fw = True, set(), []
    cached = False

  if not is_valid_vin(vin):
    vin = VIN_UNKNOWN

  set_obd_multiplexing(False)

  if early_can is not None:
    car_fingerprint, finger = early_can
  else:
    can_recv()
    car_fingerprint, finger = can_fingerprint(can_recv)

  exact_match = True
  source = structs.CarParams.FingerprintSource.can

  if len(fw_candidates) == 1:
    car_fingerprint = list(fw_candidates)[0]
    source = structs.CarParams.FingerprintSource.fw
    exact_match = exact_fw_match

  if fixed_fingerprint:
    car_fingerprint = fixed_fingerprint
    source = structs.CarParams.FingerprintSource.fixed

  return car_fingerprint, finger, vin, car_fw, source, exact_match


def get_car(can_recv, can_send, set_obd_multiplexing, alpha_long_allowed: bool, is_release: bool,
            cached_params=None, fingerprint_override=None, frogpilot_toggles=None):
  candidate, fingerprints, vin, car_fw, source, exact_match = fingerprint(
    can_recv, can_send, set_obd_multiplexing, cached_params
  )

  if candidate is None:
    from openpilot.selfdrive.car.tesla.modelx_fingerprint import detect_ap1_candidate
    detected_ap1 = detect_ap1_candidate(fingerprints, car_fw)
    if detected_ap1 is None:
      from openpilot.selfdrive.car.tesla.preap.detection import car_config, detect_preap_candidate
      detected_ap1 = detect_preap_candidate(fingerprints, car_config(LAST_CAR_CONFIG) if LAST_CAR_CONFIG else None)
    if detected_ap1 is not None:
      candidate = detected_ap1
      source = structs.CarParams.FingerprintSource.can

  if fingerprint_override is not None:
    candidate, used_saved = fingerprint_override(candidate)
    if used_saved:
      source = structs.CarParams.FingerprintSource.fixed

  if candidate is None:
    candidate = "MOCK"

  from openpilot.selfdrive.car.car_helpers import interfaces
  from openpilot.selfdrive.car.tesla.values import ForcedFingerprint, is_ap1_family

  params_fingerprint = fingerprints
  if source == structs.CarParams.FingerprintSource.fixed and is_ap1_family(candidate):
    params_fingerprint = ForcedFingerprint(fingerprints)

  CarInterface, CarController, CarState = interfaces[candidate]
  CP = CarInterface.get_params(candidate, params_fingerprint, car_fw, alpha_long_allowed,
                               frogpilot_toggles or SimpleNamespace(), docs=False)
  CP.carVin = vin
  CP.carFw = car_fw
  CP.fingerprintSource = source
  CP.fuzzyFingerprint = not exact_match
  if not getattr(CP, "brand", ""):
    CP.brand = "tesla_ap1" if is_ap1_family(candidate) else CP.carName

  return CarInterface(CP, None, CarController, CarState)


def __getattr__(name):
  if name == "interfaces":
    from openpilot.selfdrive.car.car_helpers import interfaces as _ifaces
    return {k: v[0] for k, v in _ifaces.items()}
  raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
