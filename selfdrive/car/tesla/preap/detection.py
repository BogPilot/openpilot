"""Pre-AP Model S detection.

A Pre-AP Model S has the same chassis messages as an AP1 car on bus 0 but no Autopilot ECU: bus 2 carries none of the
Mobileye frames (0x399 / 0x2B9 / 0x488). Chassis-only evidence is therefore ambiguous (an AP1 car with its camera harness
unplugged looks the same), so automatic detection also requires the Comma Pedal to be talking (GAS_SENSOR 0x552, 6 bytes, on bus 0 or 2).
A Pre-AP car without a pedal (lateral only, stock cruise) is auto-detected only with a second, harness-independent signal:
the gateway's car configuration (GTW_carConfig 0x398, 1 Hz on bus 0). In the logged cars it reads forwardRadarHw 0 and
brakeHwType 0 on both Pre-AP cars and forwardRadarHw 1 / brakeHwType 2 on the AP1 car. The gateway reports the configured
hardware, so an AP1 car with its camera unplugged (or a dead bus 2) still says radar + AP1 brake and is never taken for a
Pre-AP car. If 0x398 is not seen during fingerprinting, nothing is detected (Car Selection is still needed): fail closed.
Sampled on a small set of cars; fail closed when 0x398 is not seen during fingerprinting. Off by default.

Pure functions of the openpilot fingerprint dict (bus -> {address: length}); no CAN, no params.
"""
from openpilot.selfdrive.car.tesla.values import AP1_CHASSIS_SIGNATURE, CANBUS, CAR

MOBILEYE_ADDRS = (0x399, 0x2B9, 0x488)
# Autopilot (DAS / Mobileye) frames seen on an AP1 car on bus 2 and, at a lower rate, on bus 0. None on either Pre-AP car.
DAS_ADDRS = (0x399, 0x2B9, 0x488, 0x309, 0x3A9, 0x239, 0x219)
PEDAL_GAS_SENSOR = (0x552, 6)
GTW_CAR_CONFIG = 0x398
# Auto-detect a Pre-AP Model S without a Comma Pedal. False = the old rule (pedal required). Off by default (safest).
PREAP_NOPEDAL_AUTODETECT = True


def _bus(fp, bus):
  if not isinstance(fp, dict):
    return {}
  b = fp.get(bus, {})
  return b if isinstance(b, dict) else {}


def preap_chassis_signature(fp) -> bool:
  bus0 = _bus(fp, CANBUS.chassis)
  return all(bus0.get(addr) == length for addr, length in AP1_CHASSIS_SIGNATURE.items())


def no_mobileye(fp) -> bool:
  """Stock Autopilot camera traffic is absent on bus 2 (and not on the chassis bus either)."""
  return not any(addr in _bus(fp, CANBUS.autopilot_chassis) for addr in MOBILEYE_ADDRS)


def pedal_present(fp) -> bool:
  addr, length = PEDAL_GAS_SENSOR
  return _bus(fp, CANBUS.chassis).get(addr) == length or _bus(fp, CANBUS.autopilot_chassis).get(addr) == length


def _moto(dat, start: int, size: int) -> int:
  """DBC Motorola (@0) signal: start is the MSB bit position."""
  v, bit = 0, start
  for _ in range(size):
    v = (v << 1) | ((dat[bit // 8] >> (bit % 8)) & 1)
    bit = bit - 1 if bit % 8 else bit + 15
  return v


def car_config(dat) -> dict | None:
  """The GTW_carConfig fields the no-pedal rule reads (tesla_ap1_can.dbc BO_ 920), or None for a bad frame."""
  try:
    dat = bytes(dat)
    if len(dat) != 8:
      return None
    return {"dasHw": _moto(dat, 7, 2), "forwardRadarHw": _moto(dat, 11, 2), "chassisType": _moto(dat, 47, 2),
            "brakeHwType": _moto(dat, 59, 2), "autopilot": _moto(dat, 61, 2)}
  except Exception:
    return None


def no_das_anywhere(fp) -> bool:
  return not any(addr in _bus(fp, bus) for bus in (CANBUS.chassis, CANBUS.autopilot_chassis) for addr in DAS_ADDRS)


def preap_config(cfg) -> bool:
  """Gateway says: no forward radar, the pre-AP brake hardware, no DAS / Autopilot, Model S chassis."""
  return (isinstance(cfg, dict) and cfg.get("forwardRadarHw") == 0 and cfg.get("brakeHwType") == 0
          and cfg.get("dasHw") == 0 and cfg.get("autopilot") == 0 and cfg.get("chassisType") == 0)


def match_preap_no_pedal(fp, cfg) -> bool:
  try:
    return (PREAP_NOPEDAL_AUTODETECT and preap_chassis_signature(fp) and no_das_anywhere(fp) and not pedal_present(fp)
            and preap_config(cfg))
  except Exception:
    return False


def needs_car_config(fp) -> bool:
  """Fingerprinting should wait (up to its 2 s cap) for 0x398: the bus looks like a no-pedal Pre-AP candidate."""
  try:
    return PREAP_NOPEDAL_AUTODETECT and preap_chassis_signature(fp) and no_das_anywhere(fp) and not pedal_present(fp)
  except Exception:
    return False


def match_preap(fp) -> bool:
  try:
    return preap_chassis_signature(fp) and no_mobileye(fp) and pedal_present(fp)
  except Exception:
    return False


def ap1_camera_missing(fp) -> bool:
  """The shared AP1/Pre-AP chassis signature on bus 0 with none of the Mobileye frames (0x399 / 0x2B9 / 0x488) on bus 2.
  A user-fixed AP1 model on such a bus has no Autopilot camera to follow (a Pre-AP car, or an AP1 car with its camera
  harness unplugged), so the AP1 interface runs it as dashcam only. Never selects a platform."""
  try:
    return preap_chassis_signature(fp) and no_mobileye(fp)
  except Exception:
    return False


def detect_preap_candidate(fp, cfg=None):
  """CAR.TESLA_PREAP_MODELS or None. Never returns an AP1 platform; AP1 detection runs first in car_helpers.
  cfg: car_config() of the GTW_carConfig frame seen while fingerprinting (None = not seen: no no-pedal detection)."""
  if match_preap(fp) or match_preap_no_pedal(fp, cfg):
    return CAR.TESLA_PREAP_MODELS
  return None
