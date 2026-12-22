"""AP2 / AP2.5 longitudinal gate: second panda and powertrain traffic.

openpilot longitudinal on AP2 sends DAS_control (0x2bf) on the powertrain bus
through a second panda. pandad forwards that panda's frames as buses 4 to 6, so
frames on those buses are the only proof, from the host side, that the second
panda is present and wired. AP2 / AP2.5 needs the second panda on the powertrain
bus; if it is missing at startup, the car is steering only and keeps its own
cruise control (stock TACC).

Evidence required, all at the lengths in tesla_powertrain.dbc:
  bus 4 (powertrain): DI_torque1 0x106, DI_torque2 0x116, BrakeMessage 0x1f8, DI_state 0x256
  bus 6 (Autopilot-side powertrain): the stock DAS_control 0x2bf
Those are the messages the powertrain safety mode checks (tesla_ap2_pt.h).
"""
from opendbc.car.tesla_ap1.values import CANBUS

PT_BUS_REQUIRED = {0x106: 8, 0x116: 6, 0x1F8: 8, 0x256: 8}
AP_PT_BUS_REQUIRED = {0x2BF: 8}


def _has(fp, bus, required) -> bool:
  try:
    seen = fp.get(bus)
    if not isinstance(seen, dict):
      return False
    return all(seen.get(addr) == length for addr, length in required.items())
  except Exception:
    return False


def ap2_powertrain_present(fp) -> bool:
  """True when the fingerprint shows the second panda's powertrain traffic."""
  return _has(fp, CANBUS.powertrain, PT_BUS_REQUIRED) and _has(fp, CANBUS.autopilot_powertrain, AP_PT_BUS_REQUIRED)
