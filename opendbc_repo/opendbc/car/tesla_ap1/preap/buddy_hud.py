"""Pre-AP Tinkla Buddy instrument-cluster frames (MCU1 cars with a Tinkla Buddy). Display only.

Behavior reference: Tinkla (BogGyver) openpilot tesla_unity_dev
501c7de91b59c70510e9dc1585acfde9b7102c93, selfdrive/car/tesla/HUD_module.py and teslacan.py
(create_das_status, create_das_status2, create_lane_message, create_telemetry_road_info,
create_lead_car_object_message, create_das_warningMatrix0/1/3, create_fake_DAS_msg), with the frame
layouts of Tinkla opendbc tesla_can.dbc (copied into opendbc/dbc/tesla_preap_buddy.dbc, including the
0x389 DAS_accSpeedLimit factor 0.2 and the Tinkla 0x399 bit layout). This file is BogPilot's own code.

A Pre-AP car has no Autopilot ECU, so nothing on chassis bus 0 carries the DAS display frames. With the
Pre-AP Tinkla Buddy toggle on, openpilot sends them itself so the Tinkla Buddy can paint the MCU1
instrument cluster:

  0x399 DAS_status          2 Hz (+ once on disengage), counter + checksum
  0x389 DAS_status2         2 Hz (+ once on disengage), counter + checksum
  0x239 DAS_lanes           10 Hz, counter
  0x3A9 DAS_telemetry       10 Hz (mux 0)
  0x309 DAS_object          10 Hz (mux 0: lead 1 and lead 2)
  0x659 Tinkla fake DAS     10 Hz
  0x329 / 0x369 / 0x349     DAS_warningMatrix0/1/3, 1 Hz each

Not sent: 0x2B9 DAS_control (a longitudinal control frame; the beta tester's MCU1 showed the basic
cluster info without it) and 0x3E9 DAS_bodyControls (turn / hazard / light / wiper requests).

The panda only passes these frames on bus 0 when the Pre-AP safety param carries
FLAG_TESLA_PREAP_TINKLA_BUDDY (tesla_preap.h), and it rejects display frames that claim an active
Autopilot state while controls are not allowed or that carry steering / pedal bits in 0x659.

Lane path: BogPilot's ic_lanes.py lane-center fit in the cluster's own units (unscaled; never Tinkla's
IC_LANE_SCALE = 0.5 doubling), else the model path, else the actuator curvature.

Nothing here feeds steering, longitudinal control or the AP1 cluster (cluster.py is not imported for
packing and not changed).

Not a product, no warranty, driver remains responsible, comply with local law.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from opendbc.can import CANPacker
from opendbc.car import structs
from opendbc.car.tesla_ap1.ic_lanes import corrected_lane_poly

BUDDY_DBC = "tesla_preap_buddy"
BUDDY_BUS = 0

DAS_STATUS = 0x399
DAS_STATUS2 = 0x389
DAS_LANES = 0x239
DAS_OBJECT = 0x309
DAS_TELEMETRY = 0x3A9
DAS_WARNING_MATRIX0 = 0x329
DAS_WARNING_MATRIX1 = 0x369
DAS_WARNING_MATRIX3 = 0x349
FAKE_DAS = 0x659
BUDDY_ADDRS = (DAS_STATUS, DAS_STATUS2, DAS_LANES, DAS_OBJECT, DAS_TELEMETRY,
               DAS_WARNING_MATRIX0, DAS_WARNING_MATRIX1, DAS_WARNING_MATRIX3, FAKE_DAS)

# Toggle: file-backed under /data/params_bogpilot (the compiled params library has no such key), default OFF, Pre-AP only.
# Read once when the car starts (interface.py sets the panda flag, the Pre-AP CarController builds the frames).
TINKLA_BUDDY_KEY = "EnableTinklaBuddy"
TINKLA_BUDDY_PATH = Path("/data/params_bogpilot") / TINKLA_BUDDY_KEY
_tinkla_buddy_path = TINKLA_BUDDY_PATH
PREAP = "TESLA_PREAP_MODELS"

CONTROL_HZ = 100
RATE_10HZ = 10      # frames
RATE_2HZ = 50
RATE_1HZ = 100

MS_TO_KPH = 3.6
MS_TO_MPH = 2.2369362920544
KPH_TO_MPH = 0.621371192237334

# DAS_autopilotState (Tinkla HUD_module: 5 engaged, 2 available, 1 unavailable)
OP_STATUS_UNAVAILABLE = 1
OP_STATUS_AVAILABLE = 2
OP_STATUS_ACTIVE_NAV = 5
# DAS_csaState on 0x389 (2 enabled, 1 available, 0 unavailable)
CSA_ENABLE, CSA_AVAILABLE, CSA_UNAVAILABLE = 2, 1, 0
# DAS_autopilotHandsOnState
HANDS_ON_NOT_DETECTED, HANDS_ON_VISUAL, HANDS_ON_CHIME_2 = 2, 3, 5
HANDS_ON_LEVEL_PRESSED = 3   # hso.AP1_HANDS_ON_LEVEL: the driver is steering
# DAS_autoLaneChangeState
ALC_NO_LANES, ALC_ONLY_L, ALC_ONLY_R, ALC_BOTH = 1, 6, 7, 8
ALC_IN_PROGRESS_L, ALC_IN_PROGRESS_R = 9, 10
LDW_LEFT, LDW_RIGHT = 1, 2
FLEET_SPEED_ACTIVE, FLEET_SPEED_UNAVAILABLE = 2, 0

LANE_PROB_MIN = 0.45          # Tinkla HUD_module lLine / rLine
LANE_QUALITY_PROB_MIN = 0.25  # Tinkla HUD_module leftLaneQuality / rightLaneQuality
LEFT_NEAR, RIGHT_NEAR = 1, 2  # modelV2 laneLines: ego-lane left / right (ic_lanes.py)
LANE_VIEW_RANGE_M = 50        # Tinkla always sends 50
LEAD_PROB_MIN = 0.5
LEAD_DX_RANGE = (0.0, 126.0)
LEAD_DY_RANGE = (-22.05, 22.4)
LEAD_VX_RANGE = (-30, 26)
LEAD_TYPE_CAR = 2

VisualAlert = structs.CarControl.HUDControl.VisualAlert
AudibleAlert = structs.CarControl.HUDControl.AudibleAlert
GearShifter = structs.CarState.GearShifter


def tinkla_buddy_enabled(fingerprint, stored: str | bytes | None = None, path=None) -> bool:
  """True only on the Pre-AP Model S with /data/params_bogpilot/EnableTinklaBuddy = 1 / true / on. Missing file = off."""
  if str(fingerprint or "") != PREAP:
    return False
  if stored is None:
    p = Path(path) if path is not None else _tinkla_buddy_path
    try:
      stored = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    except OSError:
      stored = ""
  if isinstance(stored, bytes):
    stored = stored.decode(errors="replace")
  return stored.strip().lower() in ("1", "true", "on")


def set_tinkla_buddy(enabled: bool, path=None) -> None:
  p = Path(path) if path is not None else _tinkla_buddy_path
  p.parent.mkdir(parents=True, exist_ok=True)
  p.write_text("1" if enabled else "0")


def tesla_checksum(addr: int, dat) -> int:
  return ((addr & 0xFF) + ((addr >> 8) & 0xFF) + sum(bytes(dat)[:7])) & 0xFF


def _clip(v, lo, hi):
  return max(lo, min(hi, v))


def _finite(v, default=0.0):
  try:
    f = float(v)
  except (TypeError, ValueError):
    return default
  return f if np.isfinite(f) else default


@dataclass
class BuddyInputs:
  """Everything the Buddy frames read, built by the Pre-AP CarController each step."""
  enabled: bool = False              # openpilot engaged (CC.enabled)
  engageable: bool = True            # selfdriveState.engageable (Tinkla controls_state.engageable)
  long_active: bool = False          # openpilot speed control active (CC.longActive)
  long_override: bool = False        # driver on the accelerator while speed control is on
  lat_active: bool = False           # openpilot steering active this step
  fcw: bool = False
  steer_required: bool = False
  audible: bool = False
  human_steering: bool = False
  left_lane_depart: bool = False
  right_lane_depart: bool = False
  left_blinker: bool = False
  right_blinker: bool = False
  left_blindspot: bool = False
  right_blindspot: bool = False
  in_drive: bool = True
  v_ego_ms: float = 0.0
  cruise_speed_ms: float = 0.0       # carState.cruiseState.speed
  set_speed_ms: float | None = None  # hudControl.setSpeed (openpilot cruise target)
  speed_limit_ms: float = 0.0        # posted limit (carState.bogpilot.dashboardSpeedLimit)
  metric: bool = False               # car shows km/h
  curvature: float = 0.0
  lane_width: float = 3.0
  model_v2: object = None
  leads: object = None               # radarState, or None
  adaptive_cruise: bool = False      # openpilot speed control available on this car (Tinkla CS.adaptive_cruise)
  pcc_available: bool = False        # Tinkla CS.pcc_available


class BuddyHud:
  """Builds the Buddy display frames. One instance per drive; call update() every 100 Hz control step."""

  def __init__(self, packer=None):
    self.packer = packer if packer is not None else CANPacker(BUDDY_DBC)
    self.frame = 0
    self.prev_enabled = False
    self.cnt_status = 0
    self.cnt_status2 = 0
    self.cnt_lanes = 0
    self._fit_model = None
    self._fit = None

  # ---- helpers ----
  def _msg(self, name, values):
    addr, dat, _ = self.packer.make_can_msg(name, BUDDY_BUS, values)
    return addr, bytes(dat)

  def _checked(self, name, values, counter_sig, checksum_sig, counter):
    values = dict(values)
    values[counter_sig] = counter & 0x0F
    values[checksum_sig] = 0
    addr, dat = self._msg(name, values)
    d = bytearray(dat)
    d[7] = tesla_checksum(addr, d)
    return addr, bytes(d)

  def _lane_probs(self, model):
    try:
      probs = list(model.laneLineProbs)
      return float(probs[LEFT_NEAR]), float(probs[RIGHT_NEAR])
    except Exception:
      return 0.0, 0.0

  def _lane_poly(self, b: BuddyInputs):
    model = b.model_v2
    if model is not self._fit_model or model is None:
      self._fit_model = model
      self._fit = None
    if model is not None and self._fit is None:
      try:
        self._fit = corrected_lane_poly(model, float(b.curvature))[0]
      except Exception:
        self._fit = None
    if self._fit is not None:
      return self._fit
    try:
      return corrected_lane_poly(None, float(b.curvature))[0]
    except Exception:
      return None

  # ---- frames ----
  def op_status(self, b: BuddyInputs) -> int:
    if not b.engageable:
      return OP_STATUS_UNAVAILABLE
    return OP_STATUS_ACTIVE_NAV if b.enabled else OP_STATUS_AVAILABLE

  def csa_state(self, b: BuddyInputs) -> int:
    if not b.engageable:
      return CSA_UNAVAILABLE
    return CSA_ENABLE if b.enabled else CSA_AVAILABLE

  @staticmethod
  def hands_on_state(b: BuddyInputs) -> int:
    state = HANDS_ON_NOT_DETECTED
    if b.steer_required:
      state = HANDS_ON_CHIME_2 if b.audible else HANDS_ON_VISUAL
    if b.enabled and b.human_steering:
      state = HANDS_ON_VISUAL
    return state

  @staticmethod
  def alc_state(b: BuddyInputs, l_quality: bool, r_quality: bool) -> int:
    if b.left_blinker:
      return ALC_IN_PROGRESS_L
    if b.right_blinker:
      return ALC_IN_PROGRESS_R
    if l_quality and r_quality:
      return ALC_BOTH
    if l_quality:
      return ALC_ONLY_L
    if r_quality:
      return ALC_ONLY_R
    return ALC_NO_LANES

  def speed_limit_uom(self, b: BuddyInputs) -> int:
    """Posted limit in the car's units, rounded, as Tinkla's DAS_fusedSpeedLimit conversion (0 = none)."""
    ms = _finite(b.speed_limit_ms)
    if ms <= 0.0:
      return 0
    return int(ms * MS_TO_KPH * (1.0 if b.metric else KPH_TO_MPH) + 0.5)

  def das_status(self, b: BuddyInputs, l_quality: bool, r_quality: bool):
    limit = self.speed_limit_uom(b)
    ldw = 0
    if b.left_lane_depart:
      ldw = LDW_LEFT
    elif b.right_lane_depart:
      ldw = LDW_RIGHT
    values = {
      "DAS_autopilotState": self.op_status(b),
      "DAS_blindSpotRearLeft": 1 if b.left_blindspot else 0,
      "DAS_blindSpotRearRight": 1 if b.right_blindspot else 0,
      "DAS_fusedSpeedLimit": limit,
      "DAS_visionOnlySpeedLimit": limit,
      "DAS_forwardCollisionWarning": 1 if b.fcw else 0,
      "DAS_laneDepartureWarning": ldw,
      "DAS_fleetSpeedState": FLEET_SPEED_ACTIVE if limit > 1 else FLEET_SPEED_UNAVAILABLE,
      "DAS_autopilotHandsOnState": self.hands_on_state(b),
      "DAS_autoLaneChangeState": self.alc_state(b, l_quality, r_quality),
    }
    out = self._checked("DAS_status", values, "DAS_statusCounter", "DAS_statusChecksum", self.cnt_status)
    self.cnt_status = (self.cnt_status + 1) & 0x0F
    return out

  def cruise_set_uom(self, b: BuddyInputs) -> float:
    """Tinkla cruise_speed (mph) for 0x389 DAS_accSpeedLimit: the openpilot set while engaged, else cruiseState.speed;
    10 mph when engageable, not engaged and the set is 0."""
    if b.enabled and b.set_speed_ms is not None and _finite(b.set_speed_ms) > 0.0:
      mph = _finite(b.set_speed_ms) * MS_TO_MPH
    else:
      mph = max(0.0, _finite(b.cruise_speed_ms)) * MS_TO_MPH
    if b.engageable and not b.enabled and mph == 0.0:
      mph = 10.0
    return mph

  def das_status2(self, b: BuddyInputs):
    values = {
      "DAS_accSpeedLimit": self.cruise_set_uom(b),
      "DAS_ACC_report": 1,
      "DAS_csaState": self.csa_state(b),
      "DAS_radarTelemetry": 1,
      "DAS_robState": 2,
      "DAS_ppOffsetDesiredRamp": 0.0,      # raw 0x80: no offset
      "DAS_longCollisionWarning": 0x01 if b.fcw else 0x0F,
    }
    out = self._checked("DAS_status2", values, "DAS_status2Counter", "DAS_status2Checksum", self.cnt_status2)
    self.cnt_status2 = (self.cnt_status2 + 1) & 0x0F
    return out

  def das_lanes(self, b: BuddyInputs, l_line: bool, r_line: bool, l_quality: bool, r_quality: bool):
    poly = self._lane_poly(b)
    c0, c1, c2, c3 = (poly.c0, poly.c1, poly.c2, poly.c3) if poly is not None else (0.0, 0.0, 0.0, 0.0)
    view = float(poly.view_range_m) if poly is not None else float(LANE_VIEW_RANGE_M)
    view = max(view, float(LANE_VIEW_RANGE_M))
    width = _finite(b.lane_width, 3.0)
    if width <= 0.0:
      width = 3.0
    values = {
      "DAS_leftLaneExists": 1 if l_line else 0,
      "DAS_rightLaneExists": 1 if r_line else 0,
      "DAS_virtualLaneWidth": _clip(width, 2.0, 7.0),
      "DAS_virtualLaneViewRange": _clip(round(view), 0, 160),
      "DAS_virtualLaneC0": c0,
      "DAS_virtualLaneC1": c1,
      "DAS_virtualLaneC2": c2,
      "DAS_virtualLaneC3": c3,
      "DAS_leftLineUsage": 2 if l_line else 0,
      "DAS_rightLineUsage": 2 if r_line else 0,
      "DAS_leftFork": 1 if l_quality else 0,
      "DAS_rightFork": 1 if r_quality else 0,
      "DAS_lanesCounter": self.cnt_lanes,
    }
    self.cnt_lanes = (self.cnt_lanes + 1) & 0x0F
    return self._msg("DAS_lanes", values)

  @staticmethod
  def telemetry_bytes(l_line: bool, r_line: bool, l_quality_raw: bool, r_quality_raw: bool) -> bytes:
    """Tinkla create_telemetry_road_info, mux 0, no lane change crossing."""
    def side(line, qual_raw):
      t, color, qual = (1, 2, 3) if line else (7, 0, 0)   # solid yellow, else none
      if qual_raw:
        t, color = 3, 1                                   # dashed white
      return t, color, qual
    lt, lc, lq = side(l_line, l_quality_raw)
    rt, rc, rq = side(r_line, r_quality_raw)
    d = bytearray(8)
    d[0] = 0
    d[1] = (lt & 7) | ((rt & 7) << 3) | ((lq & 3) << 6)
    d[2] = (rq & 3) | ((lc & 3) << 2) | ((rc & 3) << 4)
    return bytes(d)

  def _lead(self, lead, c0):
    present = lead is not None and bool(getattr(lead, "present", getattr(lead, "status", False)))
    if not present:
      return dict(kind=0, ident=0, dx=0.0, vx=0, dy=0.0)
    return dict(kind=LEAD_TYPE_CAR, ident=None,
                dx=_clip(_finite(lead.dRel), *LEAD_DX_RANGE),
                vx=int(_clip(int(_finite(lead.vRel)), *LEAD_VX_RANGE)),
                dy=_clip(c0 - _finite(lead.yRel), *LEAD_DY_RANGE))

  def das_object(self, b: BuddyInputs, c0: float):
    leads = b.leads
    one = getattr(leads, "leadOne", None) if leads is not None else None
    two = getattr(leads, "leadTwo", None) if leads is not None else None
    if one is None and b.model_v2 is not None:
      one = _ModelLead(b.model_v2, 0, b.v_ego_ms)
      two = _ModelLead(b.model_v2, 1, b.v_ego_ms)
    l1 = self._lead(one, c0)
    l2 = self._lead(two, c0)
    values = {
      "DAS_objectId": 0,
      "DAS_leadVehType": l1["kind"],
      # Tinkla sends 0 here for both leads; kept as the reference does.
      "DAS_leadVehRelevantForControl": 0,
      "DAS_leadVehDx": l1["dx"],
      "DAS_leadVehVxRel": l1["vx"],
      "DAS_leadVehDy": l1["dy"],
      "DAS_leadVehId": (1 if l1["kind"] else 0),
      "DAS_leadVeh2Type": l2["kind"],
      "DAS_leadVeh2RelevantForControl": 0,
      "DAS_leadVeh2Dx": l2["dx"],
      "DAS_leadVeh2VxRel": l2["vx"],
      "DAS_leadVeh2Dy": l2["dy"],
      "DAS_leadVeh2Id": (2 if l2["kind"] else 0),
    }
    return self._msg("DAS_object", values)

  def fake_das(self, b: BuddyInputs) -> tuple[int, bytes]:
    """Tinkla create_fake_DAS_msg (0x659), display only: steering angle 0 and steer enable 0, pedal bit 0."""
    speed_control_enabled = 1 if (b.enabled and b.long_active) else 0
    override = 1 if b.long_override else 0
    fcw = 1 if b.fcw else 0
    op_status = self.op_status(b)
    hands = self.hands_on_state(b)
    lq, rq = self._lane_probs(b.model_v2)
    alca = self.alc_state(b, lq > LANE_QUALITY_PROB_MIN, rq > LANE_QUALITY_PROB_MIN)
    if not b.in_drive:
      cc_state = 0
    elif speed_control_enabled:
      cc_state = 2
    else:
      cc_state = 1
    adaptive_cruise = 1 if b.adaptive_cruise else 0
    speed_uom = 1.0 if b.metric else KPH_TO_MPH
    v_cruise_pcm = max(0.0, _finite(b.v_ego_ms)) * MS_TO_KPH * speed_uom
    if speed_control_enabled:
      src = b.set_speed_ms if (b.set_speed_ms is not None and _finite(b.set_speed_ms) > 0.0) else b.cruise_speed_ms
      v_cruise_pcm = max(0.0, _finite(src)) * MS_TO_KPH * speed_uom
    acc_speed_kph = max(0.0, _finite(b.cruise_speed_ms) * MS_TO_KPH)
    legal = self.speed_limit_uom(b)
    c_apply_steer = 0x4000   # angle 0, enable_steer_control 0
    dat = bytes([
      ((speed_control_enabled << 7) | (override << 6) | (fcw << 4) | (op_status & 0x0F)) & 0xFF,
      int(_clip(acc_speed_kph, 0, 255)),
      ((1 << 5) | (fcw << 4) | (adaptive_cruise << 3) | (hands & 7)) & 0xFF,
      ((cc_state & 3) << 6) | ((1 if b.pcc_available else 0) << 5) | (alca & 0x1F),
      int(_clip(v_cruise_pcm + 0.5, 0, 255)),
      legal & 0x1F,
      c_apply_steer & 0xFF,
      (c_apply_steer >> 8) & 0xFF,
    ])
    return FAKE_DAS, dat

  @staticmethod
  def warning_matrices() -> list[tuple[int, bytes]]:
    """Tinkla warning matrices with no warning set (BogPilot raises its own alerts on the comma screen)."""
    z = bytes(8)
    return [(DAS_WARNING_MATRIX0, z), (DAS_WARNING_MATRIX1, z), (DAS_WARNING_MATRIX3, z)]

  def update(self, b: BuddyInputs) -> list[tuple[int, bytes, int]]:
    f = self.frame
    self.frame += 1
    out: list[tuple[int, bytes]] = []
    lp, rp = self._lane_probs(b.model_v2)
    l_line, r_line = lp > LANE_PROB_MIN, rp > LANE_PROB_MIN
    l_quality, r_quality = lp > LANE_QUALITY_PROB_MIN, rp > LANE_QUALITY_PROB_MIN
    disengaged = self.prev_enabled and not b.enabled

    if f % RATE_2HZ == 0 or disengaged:
      out.append(self.das_status(b, l_quality, r_quality))
      out.append(self.das_status2(b))

    if f % RATE_10HZ == 0:
      lanes = self.das_lanes(b, l_line, r_line, l_quality, r_quality)
      out.append(lanes)
      out.append((DAS_TELEMETRY, self.telemetry_bytes(l_line, r_line, l_quality, r_quality)))
      poly = self._lane_poly(b)
      out.append(self.das_object(b, float(poly.c0) if poly is not None else 0.0))
      out.append(self.fake_das(b))
      phase = f % RATE_1HZ
      if phase == 10:
        out.append(self.warning_matrices()[0])
      elif phase == 20:
        out.append(self.warning_matrices()[1])
      elif phase == 30:
        out.append(self.warning_matrices()[2])
    elif disengaged:
      out.extend(self.warning_matrices())

    self.prev_enabled = bool(b.enabled)
    return [(addr, dat, BUDDY_BUS) for addr, dat in out]


class _ModelLead:
  """modelV2 lead as a radarState-like lead, used only when no radarState is available."""

  def __init__(self, model, idx, v_ego=0.0):
    self.present = False
    self.dRel = 0.0
    self.yRel = 0.0
    self.vRel = 0.0
    try:
      lead = model.leadsV3[idx]
      prob = float(lead.prob)
      x = float(lead.x[0])
      if np.isfinite(prob) and prob >= LEAD_PROB_MIN and np.isfinite(x) and x > 0.0:
        self.present = True
        self.dRel = x
        # modelV2 y is + right; radarState yRel is + left, and _lead subtracts yRel from C0.
        self.yRel = -float(lead.y[0])
        self.vRel = float(lead.v[0]) - float(v_ego)
    except Exception:
      self.present = False
