"""Tesla Autopilot 1 (HW1, Mobileye) and Autopilot 2 / 2.5 Model S and Model X.

Legacy chassis-bus port (BogPilot). Separate brand from opendbc.car.tesla so
the Model 3/Y port stays untouched. Panda safety: SafetyModel.tesla with the AP1 flag.
AP1 Model X is lateral-only. AP2 and AP2.5 Model S and X steer on the same chassis
path; their longitudinal also needs a second panda on the powertrain bus (ap2_gate.py).
AP2 Model S (bus-0 markers or second panda) and 2-panda AP2 Model X auto-detect after AP1 and Pre-AP; CarModel is fallback.
"""
from collections import namedtuple
from dataclasses import dataclass, field
from enum import IntFlag, StrEnum

from opendbc.car import Bus, CarSpecs, DbcDict, PlatformConfig, Platforms
from opendbc.car.docs_definitions import CarDocs, SupportType
from opendbc.car.fw_query_definitions import FwQueryConfig
from opendbc.car.structs import CarParams, CarState
from opendbc.car.tesla.values import TeslaSafetyFlags

Ecu = CarParams.Ecu
ButtonType = CarState.ButtonEvent.Type

Button = namedtuple('Button', ['event_type', 'can_addr', 'can_msg', 'values'])

# 0.9.7 style angle rate limit table: (speed_bp, angle_v), deg per 50 Hz frame.
AngleRateLimit = namedtuple('AngleRateLimit', ['speed_bp', 'angle_v'])


@dataclass
class TeslaAp1PlatformConfig(PlatformConfig):
  dbc_dict: DbcDict = field(default_factory=lambda: {Bus.chassis: 'tesla_ap1_can', Bus.pt: 'tesla_powertrain',
                                                     Bus.radar: 'tesla_radar_bosch_generated'})


class CAR(Platforms):
  TESLA_AP1_MODELS = TeslaAp1PlatformConfig(
    [CarDocs("Tesla Model S (Autopilot 1) 2014-16", "Autopilot", support_type=SupportType.COMMUNITY, support_link="#community")],
    # steerRatio 14.0 is paramsd's starting value only: it is where paramsd settled on real AP1 Model S drives (median 14.06 over
    # 866 km, 14.04 over 220 km on a second device; upstream's 15 sat 6 to 7% high). A saved learned value is kept. The panda and host
    # lateral accel bounds keep their own constant (lateral_limits.LEGACY_S_STEER_RATIO, safety/modes/tesla_ap1.h).
    CarSpecs(wheelbase=2.959, steerRatio=14.0),
  )
  # Pre-AP Model S (no Autopilot ECU, no Mobileye). Same chassis DBC and steering envelope as the AP1 Model S.
  # Selected by CarModel / ForceFingerprint, or by detect_preap_candidate (Comma Pedal + no Mobileye on bus 2).
  # Lateral through the Pre-AP safety flag; longitudinal only through the Comma Pedal (see preap/).
  TESLA_PREAP_MODELS = TeslaAp1PlatformConfig(
    [CarDocs("Tesla Model S (Pre-Autopilot) 2012-14", "Pre-Autopilot", support_type=SupportType.COMMUNITY, support_link="#community")],
    # Same chassis and starting value as the AP1 Model S (14.0); paramsd still learns each car's own ratio.
    CarSpecs(wheelbase=2.959, steerRatio=14.0),
  )
  # Real Model X specs: wheelbase 2.965 m (the Model S is 2.959). steerRatio 16.8 is measured on a real AP1 Model X drive
  # (26 min, lateral engaged): paramsd learned 16.66-16.98 (median 16.78) with tire stiffness 0.99, and a steady-turn fit
  # of wheel angle against yaw rate gave 16.4-17.1. It is only paramsd's starting value; the panda and host lateral-accel
  # bounds keep the Model S numbers. Curb mass for AP1-era 75D/90D is 2400 kg per Tesla's published Model X specifications (75D 2387 kg),
  # plus the standard openpilot cargo allowance (136 kg) = 2536 kg. CarSpecs in 0.11.2 has no mass field and the vehicle model
  # works per unit mass, so nothing reads the mass: it is recorded here only. Tinkla's 2560 + 136 kg is a TODO value, not used.
  # centerToFront is 0.5 * wheelbase via the CarSpecs default centerToFrontRatio.
  TESLA_AP1_MODELX = TeslaAp1PlatformConfig(
    [CarDocs("Tesla Model X (Autopilot 1) 2016", "Autopilot", support_type=SupportType.COMMUNITY, support_link="#community")],
    CarSpecs(wheelbase=2.965, steerRatio=16.8),
  )
  # AP2 and AP2.5 Model S and X (2016.5-2019). Same chassis steering, same specs as AP1. Tinkla's AP2 S and X use
  # the AP1 values. An AP2 tester has confirmed openpilot longitudinal and Experimental Mode on a real AP2 car;
  # AP2 / AP2.5 is still in beta across trims.
  TESLA_AP2_MODELS = TeslaAp1PlatformConfig(
    [CarDocs("Tesla Model S (Autopilot 2 / 2.5) 2016-19", "Autopilot", support_type=SupportType.COMMUNITY, support_link="#community")],
    CarSpecs(wheelbase=2.959, steerRatio=15.0),
  )
  TESLA_AP2_MODELX = TeslaAp1PlatformConfig(
    [CarDocs("Tesla Model X (Autopilot 2 / 2.5) 2016-19", "Autopilot", support_type=SupportType.COMMUNITY, support_link="#community")],
    CarSpecs(wheelbase=2.964, steerRatio=15.0),
  )


# Per-car actuator delays (s). The menus quote these same constants, so a help text can never drift from the car code.
# longitudinalActuatorDelay: AP1 Model S and Model X 0.35 (was 0.5 through build 4), Pre-AP 0.4.
AP1_LONG_ACTUATOR_DELAY = 0.35
PREAP_LONG_ACTUATOR_DELAY = 0.4
# steerActuatorDelay: Model X measured by lagd on a real drive, Model S unchanged, Pre-AP its own.
AP1_S_STEER_ACTUATOR_DELAY = 0.25
AP1_X_STEER_ACTUATOR_DELAY = 0.15
PREAP_STEER_ACTUATOR_DELAY = 0.1


class TeslaPlatform(StrEnum):
  """Early-Tesla platforms. Recognition only; actuation is a later layer."""
  preap = "preap"
  ap1_s = "ap1_s"
  ap1_x = "ap1_x"
  ap2 = "ap2"


# AP1 is selected by its chassis CAN signature (match_ap1_chassis), not FW.
# No AP1-specific UDS requests: the upstream tesla queries already log these
# ECUs, and duplicate requests would only lengthen fingerprinting for all cars.
FW_QUERY_CONFIG = FwQueryConfig(
  requests=[],
  fw_version_regex=rb'.*',
)


class CANBUS:
  # Lateral harness
  chassis = 0
  radar = 1
  autopilot_chassis = 2

  # Longitudinal harness (second panda; AP2 and AP2.5 only)
  powertrain = 4
  private = 5
  autopilot_powertrain = 6


GEAR_MAP = {
  "DI_GEAR_INVALID": CarState.GearShifter.unknown,
  "DI_GEAR_P": CarState.GearShifter.park,
  "DI_GEAR_R": CarState.GearShifter.reverse,
  "DI_GEAR_N": CarState.GearShifter.neutral,
  "DI_GEAR_D": CarState.GearShifter.drive,
  "DI_GEAR_SNA": CarState.GearShifter.unknown,
}

DOORS = ["DOOR_STATE_FL", "DOOR_STATE_FR", "DOOR_STATE_RL", "DOOR_STATE_RR", "DOOR_STATE_FrontTrunk", "BOOT_STATE"]

# Make sure the message and addr is also in the CAN parser!
BUTTONS = [
  Button(ButtonType.leftBlinker, "STW_ACTN_RQ", "TurnIndLvr_Stat", [1]),
  Button(ButtonType.rightBlinker, "STW_ACTN_RQ", "TurnIndLvr_Stat", [2]),
  Button(ButtonType.accelCruise, "STW_ACTN_RQ", "SpdCtrlLvr_Stat", [4, 16]),
  Button(ButtonType.decelCruise, "STW_ACTN_RQ", "SpdCtrlLvr_Stat", [8, 32]),
  Button(ButtonType.cancel, "STW_ACTN_RQ", "SpdCtrlLvr_Stat", [1]),
  Button(ButtonType.resumeCruise, "STW_ACTN_RQ", "SpdCtrlLvr_Stat", [2]),
]


class CarControllerParams:
  # Turn-in (away from centre), deg per 50 Hz frame. Still capped inside the limiter by the panda table and the lateral-jerk step.
  ANGLE_RATE_LIMIT_UP = AngleRateLimit(speed_bp=[0., 5., 10., 15., 20.], angle_v=[10., 3.0, 1.9, 0.9, 0.6])
  ANGLE_RATE_LIMIT_DOWN = AngleRateLimit(speed_bp=[0., 5., 15.], angle_v=[10., 7.0, 0.8])
  JERK_LIMIT_MAX = 8
  JERK_LIMIT_MIN = -8
  ACCEL_TO_SPEED_MULTIPLIER = 3

  def __init__(self, CP):
    pass


class TeslaAp1SafetyFlags(IntFlag):
  # opendbc/safety/modes/tesla_ap1.h
  LONG_CONTROL = TeslaSafetyFlags.LONG_CONTROL.value
  AP1 = 8
  STANDSTILL = 16
  # Pre-AP (opendbc/safety/modes/tesla_preap.h). PREAP selects the Pre-AP hooks; they never run with AP1 (8) set.
  PREAP = 32
  PREAP_PEDAL = 64
  # Bosch radar GTW on Pre-AP only. Matches NAP TeslaSafetyFlags on SafetyModel.tesla
  # (opendbc cc39c7fa values.py FLAG_RADAR_BEHIND_NOSECONE / FLAG_RADAR_EMULATION).
  PREAP_RADAR_BEHIND_NOSECONE = 128
  PREAP_RADAR_EMULATION = 256
  # Pre-AP Tinkla Buddy display frames on chassis bus 0 (tesla_preap.h TESLA_FLAG_PREAP_TINKLA_BUDDY). Pre-AP only, set at car
  # start only while the Pre-AP Tinkla Buddy toggle (/data/params_bogpilot/EnableTinklaBuddy) is on. Default off.
  PREAP_TINKLA_BUDDY = 8192
  # Auto Height, Park (car/tesla_ap1/ride_height.py, tesla_ap1.h; was Lower on Park): AP1 only, set at car start while it is on.
  AP1_RIDE_HEIGHT = 1024
  # Auto Height, Drive at standstill: AP1 only, set while Auto Height is on with a Drive height (not None), once the panda has the rule.
  AP1_RIDE_HEIGHT_DRIVE = 2048
  # Auto Height Very Low (0x308 byte 0 = 0x47): AP1 Model X only, set at car start with the Park or Drive bit.
  AP1_RIDE_HEIGHT_VERY_LOW = 4096
  # Second panda on the AP2 powertrain bus (opendbc/safety/modes/tesla_ap2_pt.h). Set together with AP1, only in the second
  # safety config. 512 is the first bit no other mode uses (256 is the Pre-AP radar emulation bit).
  AP2_POWERTRAIN = 512


class TeslaAp1Flags(IntFlag):
  # CarParams.flags (not safety). PREAP_NO_PEDAL: pedal longitudinal was wanted (DisableOpenpilotLongitudinal off) but no Comma
  # Pedal (GAS_SENSOR 0x552) was on the bus at car start, so this drive runs the no-pedal mode: steering only on a pull, stock
  # cruise on the second pull. selfdrived uses it to say so.
  PREAP_NO_PEDAL = 1
  # AP1_NO_CAMERA: an AP1 model was fixed by the user (saved CarModel or FINGERPRINT) but the car-start fingerprint has the
  # chassis signature and no Mobileye frame on bus 2 (preap/detection.py ap1_camera_missing). The drive is dashcam only and
  # selfdrived says why.
  AP1_NO_CAMERA = 2


# Chassis-only recognition is insufficient: Pre-AP shares these messages.
# Require stock Mobileye traffic on bus 2 as well. This fallback is considered
# only after upstream selection failed and cannot replace a stock Model 3/Y match.
AP1_CHASSIS_SIGNATURE = {0x45: 8, 0x118: 6, 0x370: 8, 0x20A: 8}


class ForcedFingerprint(dict):
  """Live CAN fingerprint of a car whose model was fixed by the user (CarModel with ForceFingerprint, or FINGERPRINT).
  A fixed model is taken as given and never re-checked against the live bus, as in 0.9.7."""


def match_ap1_chassis(fingerprint) -> bool:
  """AP1 chassis AND stock Mobileye bus-2 signature (0x2B9, 0x488). Pre-AP chassis alone is insufficient.
  0x399 (about 2 Hz) is not required: it can arrive after the fingerprint window closes."""
  bus0 = fingerprint.get(CANBUS.chassis, {}) if isinstance(fingerprint, dict) else {}
  camera = fingerprint.get(CANBUS.autopilot_chassis, {}) if isinstance(fingerprint, dict) else {}
  mobileye = {0x2B9: 8, 0x488: 4}
  return (all(bus0.get(addr) == length for addr, length in AP1_CHASSIS_SIGNATURE.items()) and
          all(camera.get(addr) == length for addr, length in mobileye.items()))


def is_preap(candidate) -> bool:
  """True for the Pre-AP Model S platform. Accepts a CAR member or its name."""
  if candidate is None or isinstance(candidate, bool):
    return False
  try:
    return str(candidate) == str(CAR.TESLA_PREAP_MODELS)
  except Exception:
    return False


_AP2 = frozenset((str(CAR.TESLA_AP2_MODELS), str(CAR.TESLA_AP2_MODELX)))
_MODEL_X = frozenset((str(CAR.TESLA_AP1_MODELX), str(CAR.TESLA_AP2_MODELX)))
# Platforms whose chassis path is the AP1 Mobileye-era one: hands pause, EAC handling, engage ramp, steer counter sync.
_AP1_FAMILY = frozenset((str(CAR.TESLA_AP1_MODELS), str(CAR.TESLA_AP1_MODELX))) | _AP2


def _in(candidate, names) -> bool:
  if candidate is None or isinstance(candidate, bool):
    return False
  try:
    return str(candidate) in names
  except Exception:
    return False


def bsm_wired(CP) -> bool:
  """True when this car's carstate fills carState.leftBlindspot / rightBlindspot from a real blind spot source.

  0.11.2 moved CarParams.enableBsm into the deprecated group, so nothing sets it. This is the capability the
  BogPilot BSM UI (half border, lane fill, flames, Loud Blindspot Alert row) and the onroad toggles read:
  - AP1 Model S and Model X: tesla_ap1 carstate reads the stock 0x399 fields on bus 2 (blindspot.py); not AP2 or AP2.5,
  - brand "tesla": the stock tesla carstate reads DAS_status on every car it drives.
  Pre-AP (no Autopilot ECU) and every other car: False. No CarParams: False.
  """
  if CP is None:
    return False
  fp = str(getattr(CP, "carFingerprint", "") or "")
  # AP1 and AP2 / AP2.5 Model S and Model X: carstate reads stock 0x399 blind-spot fields on bus 2 (blindspot.py).
  if is_ap1_family(fp):
    return True
  return str(getattr(CP, "brand", "") or "") == "tesla"


# AP1 Bosch radarTracks publish at the radar's own cycle, measured 7.4-12.6 Hz
# depending on track count (about 12 Hz below 10 tracks, 7.4-7.8 Hz at 28-30
# tracks). The slowest 20-sample FrequencyTracker average measured on 14 days of
# AP1 drives was 6.996 Hz, about 0.31 Hz above 6.69 Hz. FrequencyTracker stays
# valid while either its 200-sample or its 20-sample average is in range, and the
# higher of the two, at its worst while engaged, leaves about 1.25 Hz. The stock
# FrequencyTracker floor is 8.0 Hz (0.8 x half of the 20 Hz service). radard
# applies this lower-only override on AP1 Model S and Model X.
AP1_RADARTRACKS_MIN_FREQ_HZ = 6.69


def is_ap1_family(candidate) -> bool:
  """True for AP1 Model S and X and for AP2 Model S and X: one chassis steering path. Accepts a CAR member or its name."""
  return _in(candidate, _AP1_FAMILY)


def is_ap2(candidate) -> bool:
  """True for the AP2 / AP2.5 Model S and Model X platforms."""
  return _in(candidate, _AP2)


def is_model_x(candidate) -> bool:
  """True for Model X on AP1 or AP2 (X-only CAN: RCM_status seatbelt, no SDM1)."""
  return _in(candidate, _MODEL_X)


DBC = CAR.create_dbc_map()
