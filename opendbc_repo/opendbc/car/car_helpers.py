import os
import time

from opendbc.car import gen_empty_fingerprint
from opendbc.car.can_definitions import CanRecvCallable, CanSendCallable
from opendbc.car.carlog import carlog
from opendbc.car.structs import CarParams, CarParamsT
from opendbc.car.fingerprints import eliminate_incompatible_cars, all_legacy_fingerprint_cars
from opendbc.car.fw_versions import ObdCallback, get_fw_versions_ordered, get_present_ecus, match_fw_to_car
from opendbc.car.mock.values import CAR as MOCK
from opendbc.car.values import BRANDS
from opendbc.car.vin import get_vin, is_valid_vin, VIN_UNKNOWN

FRAME_FINGERPRINT = 100  # 1s
LAST_CAR_CONFIG: bytes | None = None


def load_interfaces(brand_names):
  ret = {}
  for brand_name in brand_names:
    path = f'opendbc.car.{brand_name}'
    CarInterface = __import__(path + '.interface', fromlist=['CarInterface']).CarInterface
    for model_name in brand_names[brand_name]:
      ret[model_name] = CarInterface
  return ret


def _get_interface_names() -> dict[str, list[str]]:
  # returns a dict of brand name and its respective models
  brand_names = {}
  for brand in BRANDS:
    brand_name = brand.__module__.split('.')[-2]
    brand_names[brand_name] = [model.value for model in brand]

  return brand_names


# imports from directory opendbc/car/<name>/
interface_names = _get_interface_names()
interfaces = load_interfaces(interface_names)


def can_fingerprint(can_recv: CanRecvCallable) -> tuple[str | None, dict[int, dict]]:
  finger = gen_empty_fingerprint()
  candidate_cars = {i: all_legacy_fingerprint_cars() for i in [0, 1]}  # attempt fingerprint on both bus 0 and 1
  # BogPilot: the first Tesla GTW_carConfig payload on bus 0 (Pre-AP no-pedal detection, tesla_ap1/preap/detection.py)
  global LAST_CAR_CONFIG
  LAST_CAR_CONFIG = None
  from opendbc.car.tesla_ap1.preap.detection import GTW_CAR_CONFIG, needs_car_config
  frame = 0
  car_fingerprint = None
  done = False

  while not done:
    # can_recv(wait_for_one=True) may return zero or multiple packets, so we increment frame for each one we receive
    can_packets = can_recv(wait_for_one=True)
    for can_packet in can_packets:
      for can in can_packet:
        # The fingerprint dict is generated for all buses, this way the car interface
        # can use it to detect a (valid) multipanda setup and initialize accordingly
        if can.src < 128:
          if can.src not in finger:
            finger[can.src] = {}
          finger[can.src][can.address] = len(can.dat)
          if can.src == 0 and can.address == GTW_CAR_CONFIG and LAST_CAR_CONFIG is None:
            LAST_CAR_CONFIG = bytes(can.dat)

        for b in candidate_cars:
          # Ignore extended messages and VIN query response.
          if can.src == b and can.address < 0x800 and can.address not in (0x7df, 0x7e0, 0x7e8):
            candidate_cars[b] = eliminate_incompatible_cars(can, candidate_cars[b])

      # if we only have one car choice and the time since we got our first
      # message has elapsed, exit
      for b in candidate_cars:
        if len(candidate_cars[b]) == 1 and frame > FRAME_FINGERPRINT:
          # fingerprint done
          car_fingerprint = candidate_cars[b][0]

      # bail if no cars left or we've been waiting for more than 2s
      # BogPilot: a no-pedal Pre-AP candidate waits for its 1 Hz 0x398 (still capped at 200 frames, about 2 s)
      waiting = LAST_CAR_CONFIG is None and needs_car_config(finger)
      failed = (all(len(cc) == 0 for cc in candidate_cars.values()) and frame > FRAME_FINGERPRINT and not waiting) or frame > 200
      succeeded = car_fingerprint is not None
      done = failed or succeeded

      frame += 1

  return car_fingerprint, finger


def legacy_tesla_can_platform(finger, car_fw) -> str | None:
  """Platform name the live CAN fingerprint selects for a legacy Tesla, the same order get_car uses: AP1 Model X/S
  (car_fw only adds Model X EPS evidence), then Pre-AP Model S, then AP2 Model S/X. None when none matches."""
  from opendbc.car.tesla_ap1.ap2_fingerprint import detect_ap2_candidate
  from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
  from opendbc.car.tesla_ap1.preap.detection import car_config, detect_preap_candidate
  try:
    candidate = detect_ap1_candidate(finger, car_fw)
    if candidate is None:
      # same gateway car configuration (0x398) as the full fingerprinting path in get_car, so a no-pedal Pre-AP
      # Model S is recognised here too and its cached CarParams can be reused
      candidate = detect_preap_candidate(finger, car_config(LAST_CAR_CONFIG) if LAST_CAR_CONFIG else None)
    if candidate is None:
      candidate = detect_ap2_candidate(finger, car_fw)
  except Exception:
    return None
  return None if candidate is None else str(candidate)


# **** for use live only ****
def fingerprint(can_recv: CanRecvCallable, can_send: CanSendCallable, set_obd_multiplexing: ObdCallback,
                cached_params: CarParamsT | None) -> tuple[str | None, dict, str, list[CarParams.CarFw], CarParams.FingerprintSource, bool]:
  fixed_fingerprint = os.environ.get('FINGERPRINT', "")
  skip_fw_query = os.environ.get('SKIP_FW_QUERY', False)
  disable_fw_cache = os.environ.get('DISABLE_FW_CACHE', False)
  ecu_rx_addrs = set()

  start_time = time.monotonic()
  early_can = None
  if not skip_fw_query:
    use_cache = cached_params is not None and cached_params.brand != "mock" and len(cached_params.carFw) > 0 and \
                (cached_params.carVin != VIN_UNKNOWN or os.environ.get("REPLAY")) and not disable_fw_cache
    if not use_cache and not disable_fw_cache and cached_params is not None and cached_params.brand == "tesla_ap1" and \
       len(cached_params.carFw) > 0:
      # Legacy Tesla (AP1 / Pre-AP) never answers the VIN query, so the check above never reuses the cache and every
      # onroad start pays the full VIN + FW query (about 5 s). CarParamsCache is cleared at each manager start, so this
      # only applies to a later onroad start in the same boot. Reuse it only when this start's live CAN gives the same
      # platform as the cached one; otherwise (a different car) run the full query.
      set_obd_multiplexing(False)
      can_recv()
      early_can = can_fingerprint(can_recv)
      live_platform = legacy_tesla_can_platform(early_can[1], cached_params.carFw)
      use_cache = live_platform is not None and live_platform == cached_params.carFingerprint
      carlog.warning({"event": "legacy tesla cache check", "live": str(live_platform),
                      "cached": str(cached_params.carFingerprint), "reuse": use_cache})
      if not use_cache:
        early_can = None
    if use_cache:
      carlog.warning("Using cached CarParams")
      vin_rx_addr, vin_rx_bus, vin = -1, -1, cached_params.carVin
      car_fw = list(cached_params.carFw)
      cached = True
    else:
      carlog.warning("Getting VIN & FW versions")
      # enable OBD multiplexing for VIN query
      # NOTE: this takes ~0.1s and is relied on to allow sendcan subscriber to connect in time
      set_obd_multiplexing(True)
      # VIN query only reliably works through OBDII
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
    carlog.error({"event": "Malformed VIN", "vin": vin})
    vin = VIN_UNKNOWN
  carlog.warning("VIN %s", vin)

  # disable OBD multiplexing for CAN fingerprinting and potential ECU knockouts
  set_obd_multiplexing(False)

  fw_query_time = time.monotonic() - start_time

  # CAN fingerprint
  if early_can is not None:
    # already taken by the legacy Tesla cache check above, with OBD multiplexing off
    car_fingerprint, finger = early_can
  else:
    # drain CAN socket so we get the latest messages
    can_recv()
    car_fingerprint, finger = can_fingerprint(can_recv)

  exact_match = True
  source = CarParams.FingerprintSource.can

  # If FW query returns exactly 1 candidate, use it
  if len(fw_candidates) == 1:
    car_fingerprint = list(fw_candidates)[0]
    source = CarParams.FingerprintSource.fw
    exact_match = exact_fw_match

  if fixed_fingerprint:
    car_fingerprint = fixed_fingerprint
    source = CarParams.FingerprintSource.fixed

  carlog.error({"event": "fingerprinted", "car_fingerprint": str(car_fingerprint), "source": source, "fuzzy": not exact_match,
                "cached": cached, "fw_count": len(car_fw), "ecu_responses": list(ecu_rx_addrs), "vin_rx_addr": vin_rx_addr,
                "vin_rx_bus": vin_rx_bus, "fingerprints": repr(finger), "fw_query_time": fw_query_time})

  return car_fingerprint, finger, vin, car_fw, source, exact_match


def get_car(can_recv: CanRecvCallable, can_send: CanSendCallable, set_obd_multiplexing: ObdCallback, alpha_long_allowed: bool,
            is_release: bool, cached_params: CarParamsT | None = None, fingerprint_override=None):
  candidate, fingerprints, vin, car_fw, source, exact_match = fingerprint(can_recv, can_send, set_obd_multiplexing, cached_params)

  if candidate is None:
    # Startup detection order: AP1 by CAN -> Pre-AP by CAN -> AP2 by CAN.
    from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
    detected_ap1 = detect_ap1_candidate(fingerprints, car_fw)
    if detected_ap1 is None:
      # Pre-AP Model S: AP1 detection first; only a positive Comma Pedal + no-Mobileye signature selects it.
      from opendbc.car.tesla_ap1.preap.detection import car_config, detect_preap_candidate
      detected_ap1 = detect_preap_candidate(fingerprints, car_config(LAST_CAR_CONFIG) if LAST_CAR_CONFIG else None)
    if detected_ap1 is None:
      # AP2 / AP2.5 Model S and X: bus-0 AP2-S markers or second-panda powertrain traffic (buses 4 and 6).
      from opendbc.car.tesla_ap1.ap2_fingerprint import detect_ap2_candidate
      detected_ap1 = detect_ap2_candidate(fingerprints, car_fw)
    if detected_ap1 is not None:
      candidate = detected_ap1
      source = CarParams.FingerprintSource.can

  # BogPilot Car Selection (568fea rule): saved CarModel is used when detection failed
  # or ForceFingerprint is on. fingerprint_override returns (candidate, used_saved).
  if fingerprint_override is not None:
    candidate, used_saved = fingerprint_override(candidate)
    if used_saved:
      source = CarParams.FingerprintSource.fixed
      carlog.error({"event": "using saved fingerprint", "candidate": str(candidate)})

  if candidate is None:
    carlog.error({"event": "car doesn't match any fingerprints", "fingerprints": repr(fingerprints)})
    candidate = "MOCK"

  params_fingerprint = fingerprints
  if source == CarParams.FingerprintSource.fixed:
    from opendbc.car.tesla_ap1.values import ForcedFingerprint, is_ap1_family
    if is_ap1_family(candidate):
      params_fingerprint = ForcedFingerprint(fingerprints)

  CarInterface = interfaces[candidate]
  CP: CarParams = CarInterface.get_params(candidate, params_fingerprint, car_fw, alpha_long_allowed, is_release, docs=False)
  CP.carVin = vin
  CP.carFw = car_fw
  CP.fingerprintSource = source
  CP.fuzzyFingerprint = not exact_match

  return interfaces[CP.carFingerprint](CP)


def get_demo_car_params():
  platform = MOCK.MOCK
  CarInterface = interfaces[platform]
  CP = CarInterface.get_non_essential_params(platform)
  return CP
