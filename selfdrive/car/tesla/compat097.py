"""0.9.7 compatibility names for the legacy Tesla car code ported from the 0.11.2 line.

The 0.11.2 line keeps the legacy Tesla car code in opendbc (opendbc.car.tesla_ap1) and imports a few
helpers from opendbc.car / opendbc.can. On 0.9.7 the same helpers live in openpilot.selfdrive.car,
openpilot.common and opendbc.can.<module>. This module re-exports them under the names the ported
code uses, so the ported modules only need their import lines changed.

Bus: on 0.11.2 the DBC map of a platform is keyed by Bus members, which compare equal to their
string names ("pt", "chassis", "radar"). On 0.9.7 the DBC map is keyed by those strings
(selfdrive/car/__init__.py dbc_dict), so Bus is a str enum with the same names.
"""
from enum import IntFlag, StrEnum
from typing import NamedTuple

from openpilot.common.realtime import DT_CTRL  # noqa: F401
from openpilot.selfdrive.car import (  # noqa: F401
  CarSpecs, DbcDict, PlatformConfig, Platforms, dbc_dict, gen_empty_fingerprint, get_safety_config,
)
from cereal import car as structs  # noqa: F401  (0.11.2 opendbc.car.structs is the cereal car schema)
from opendbc.can.can_define import CANDefine  # noqa: F401


class Bus(StrEnum):
  pt = "pt"
  cam = "cam"
  radar = "radar"
  chassis = "chassis"


class CanData(NamedTuple):
  address: int
  dat: bytes
  src: int


class TeslaSafetyFlags(IntFlag):
  LONG_CONTROL = 1


# Stock opendbc lateral bounds (opendbc car/lateral.py on the 0.11.2 line).
ISO_LATERAL_ACCEL = 3.0             # m/s^2
ACCELERATION_DUE_TO_GRAVITY = 9.81  # m/s^2
AVERAGE_ROAD_ROLL = 0.06            # rad
MAX_LATERAL_ACCEL = ISO_LATERAL_ACCEL + (ACCELERATION_DUE_TO_GRAVITY * AVERAGE_ROAD_ROLL)  # ~3.6 m/s^2
MAX_LATERAL_JERK = 3.0 + (ACCELERATION_DUE_TO_GRAVITY * AVERAGE_ROAD_ROLL)  # ~3.6 m/s^3


def _gen_crc8_table(poly: int) -> list[int]:
  table = []
  for i in range(256):
    crc = i
    for _ in range(8):
      if crc & 0x80:
        crc = ((crc << 1) ^ poly) & 0xFF
      else:
        crc = (crc << 1) & 0xFF
    table.append(crc)
  return table


def mk_crc8_fun(table: list[int], init_crc: int = 0x00, xor_out: int = 0x00):
  init_reg = init_crc ^ xor_out

  def crc(data: bytes) -> int:
    crc = init_reg
    for b in data:
      crc = table[crc ^ b]
    return crc ^ xor_out

  return crc


# --- bogpilot-97-merge Phase 1: 0.9.7 cereal bridge -------------------------------------------
# On the 0.11.2 line the BogPilot car state (AP1 and Pre-AP fields) is the nested struct
# CarState.bogpilot. On 0.9.7 those fields live in the separate frogpilotCarState message
# (custom.FrogPilotCarState), which only has fields @0-@20. Until the Phase 2 cereal change,
# the ported car code writes into BogPilotState: fields that 0.9.7 already publishes go to the
# real FrogPilotCarState, and the newer fields stay in memory on this object. CarStateView adds
# a .bogpilot attribute to a CarState builder/reader so ported code and tests can read them.
import math as _math

from cereal import custom as _custom
from opendbc.can.packer import CANPacker as _CANPacker097

BOGPILOT_STATE_DEFAULTS = {
  "ap1HandsOnLevel": 0, "ap1EacInhibited": False, "ap1DriverYield": False, "ap1OverrideSignal": 0,
  "ap1StalkPullToggle": False, "ap1StalkFwdToggle": False, "ap1StockApActive": False, "ap1StalkFollowS": 0.0,
  "preapLatOnly": False, "preapPedalDetected": False, "preapPedalCalibrated": False, "preapPedalUnavailable": False,
  "preapAolLat": False, "preapPedalFailCause": 0, "ap1SpeedLimitUnknown": False, "preapFsmMode": 0,
  "preapSpeedBlocked": False, "preapSteerLatch": False, "preapPedalNotResponding": False, "ap1BrakePedalState": 3,
  "preapRadarNotReady": False, "preapEpasNotActive": False,
  "ap1FrontMotorTorqueNm": _math.nan, "ap1FrontMotorRpm": _math.nan, "ap1DriveLayout": 0, "ap1PerfRear": 0,
  "ap1RearRpmPerMs": 0.0, "ap1FrontRpmPerMs": _math.nan, "ap1RpmPerMsMeasured": False,
  "bsmWaiting": False, "ap1SteerHandover": False,
}


class BogPilotState:
  """Stand-in for CarState.bogpilot on 0.9.7 (see note above)."""
  __slots__ = ("_fp", "_extra")

  def __init__(self, fp=None):
    object.__setattr__(self, "_fp", _custom.FrogPilotCarState.new_message() if fp is None else fp)
    object.__setattr__(self, "_extra", dict(BOGPILOT_STATE_DEFAULTS))

  @property
  def frogpilot_car_state(self):
    return object.__getattribute__(self, "_fp")

  def __getattr__(self, name):
    fp = object.__getattribute__(self, "_fp")
    if name in fp.schema.fields:
      return getattr(fp, name)
    try:
      return object.__getattribute__(self, "_extra")[name]
    except KeyError:
      raise AttributeError(name) from None

  def __setattr__(self, name, value):
    fp = object.__getattribute__(self, "_fp")
    if name in fp.schema.fields:
      setattr(fp, name, value)
    else:
      object.__getattribute__(self, "_extra")[name] = value


class CarStateView:
  """A CarState builder/reader plus the .bogpilot stand-in."""
  __slots__ = ("_cs", "bogpilot", "steeringDisengage", "blockPcmEnable")

  def __init__(self, cs, bp):
    object.__setattr__(self, "_cs", cs)
    object.__setattr__(self, "bogpilot", bp)
    object.__setattr__(self, "steeringDisengage", False)
    object.__setattr__(self, "blockPcmEnable", False)

  @property
  def car_state(self):
    return object.__getattribute__(self, "_cs")

  @property
  def deprecated(self):
    return _DeprecatedSlots(object.__getattribute__(self, "_cs"))

  def __getattr__(self, name):
    return getattr(object.__getattribute__(self, "_cs"), name)

  def __setattr__(self, name, value):
    if name in ("_cs", "bogpilot", "steeringDisengage", "blockPcmEnable"):
      object.__setattr__(self, name, value)
    else:
      setattr(object.__getattribute__(self, "_cs"), name, value)


def bogpilot_of(cs):
  """The BogPilot state behind a CarState (view), or a fresh default one."""
  return getattr(cs, "bogpilot", None) or BogPilotState()


class CANPacker:
  """0.9.7 make_can_msg returns [addr, 0, dat, bus]; the ported code expects the 0.11 (addr, dat, bus).

  The packer class is looked up when a packer is created, so 0.9.7 tests that swap in a stand-in
  opendbc.can.packer module still get their stand-in (which returns the same 4-element list)."""
  def __new__(cls, *args, **kwargs):
    import sys as _sys
    import opendbc.can.packer  # noqa: F401  (loads the real module when no test stand-in is installed)
    _packer_mod = _sys.modules["opendbc.can.packer"]
    base = _packer_mod.CANPacker

    class _Bound(base):
      def make_can_msg(self, name_or_addr, bus, values):
        addr, _src, dat, bus = base.make_can_msg(self, name_or_addr, bus, values)
        return addr, dat, bus

    return _Bound(*args, **kwargs)


class _DeprecatedSlots:
  """0.11.2 CarState.deprecated.{gas,brake} -> 0.9.7 CarState.{gas,brake}."""
  __slots__ = ("_cs",)

  def __init__(self, cs):
    object.__setattr__(self, "_cs", cs)

  def __getattr__(self, name):
    return getattr(object.__getattribute__(self, "_cs"), name)

  def __setattr__(self, name, value):
    setattr(object.__getattribute__(self, "_cs"), name, value)


# --- 0.9.7 CAN parser bridge ------------------------------------------
# The ported code and its tests use the 0.11.2 Python CANParser API (.update with (nanos, frames)
# tuples, .bus, .message_states, .can_invalid_cnt, ._last_update_nanos). can_parser097.py is that
# parser, reading the 0.9.7 DBC files and accepting the capnp can bytes that card and radard pass.
from openpilot.selfdrive.car.tesla.can_parser097 import CANParser  # noqa: F401


class RadarErrors097(list):
  """0.9.7 RadarData.errors is a list of error names; the 0.11.2 tests read errors.canError / errors.radarFault
  on a struct and call errors.to_dict(). This list keeps the 0.9.7 form (radard does len() and list()) and
  offers the 0.11.2 struct reads."""
  @property
  def canError(self):
    return "canError" in self

  @property
  def radarFault(self):
    return "fault" in self

  @property
  def wrongConfig(self):
    return "wrongConfig" in self

  @property
  def radarUnavailableTemporary(self):
    return False

  def to_dict(self):
    return {"canError": self.canError, "radarFault": self.radarFault, "wrongConfig": self.wrongConfig,
            "radarUnavailableTemporary": False}


class RadarDataView097:
  """Read view over a 0.9.7 RadarData message. radard reads .points and .errors (a list of error names);
  the 0.11.2 radar tests read .errors.canError / .errors.radarFault and call .errors.to_dict(). The view
  returns the list wrapped as RadarErrors097 for reading and passes everything else through."""
  __slots__ = ("_rd",)

  def __init__(self, rd):
    object.__setattr__(self, "_rd", rd)

  @property
  def errors(self):
    return RadarErrors097(self._rd.errors)

  def __getattr__(self, name):
    return getattr(self._rd, name)


from opendbc.car import scale_tire_stiffness_per_mass  # noqa: E402,F401
from opendbc.car.lateral import AngleSteeringLimitsVM, get_max_angle_vm, get_max_angle_delta_vm  # noqa: E402,F401

# 0.11.2 tests reach fingerprinting through opendbc.car.car_helpers (callback-based wrapper over 0.9.7 interfaces).
def __getattr__(name):
  if name == "car_helpers":
    from opendbc.car import car_helpers
    return car_helpers
  raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
