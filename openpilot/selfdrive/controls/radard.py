#!/usr/bin/env python3
import math
import numpy as np
from collections import deque
from typing import Any

import capnp
from openpilot.cereal import messaging, log
from opendbc.car.structs import car
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL, Priority, config_realtime_process
from openpilot.common.swaglog import cloudlog
from openpilot.common.simple_kalman import KF1D
from opendbc.car.tesla_ap1.lead_filter import Ap1LeadGlitchFilter
from opendbc.car.tesla_ap1.preap_radar_filters import StuckTrackFilter
from opendbc.car.tesla_ap1.lead_side_check import SIDE_CHECK_MIN_SPEED_MS, side_check_active, track_within_side_limit
from opendbc.car.tesla_ap1.values import AP1_RADARTRACKS_MIN_FREQ_HZ, is_ap1_family, is_preap
from openpilot.selfdrive.controls.lib.preap_radar_fusion import fusion_rules_platform, preap_radar_fusion_platform
from openpilot.selfdrive.controls.lib.radar_lead_guards import FarLeadHold, StoppedGhostFilter
from openpilot.selfdrive.controls.lib.radar_only_lead import RadarOnlyLeadGate
from openpilot.selfdrive.controls.lib.radar_priority import RadarPriority, lead_dict, radar_priority_enabled, required_decel, vision_corroborated
from openpilot.selfdrive.controls.lib.corroborated_brake_tau import CorroboratedBrakeTau
from openpilot.selfdrive.controls.lib.stopped_lead_gate import SLG_MODEL_PROB, StoppedLeadGate, path_offset, stopped_lead_gate_enabled
from openpilot.selfdrive.controls.lib.arbitration_record import LeadRecord

try:  # optional Human Lane Changes consumer; import failure = stock radar behaviour
  from openpilot.selfdrive.controls.lib.phase3_lanechange import LaneChangeSettingsReader, human_lane_change_track, valid_vision_lead
except Exception:
  LaneChangeSettingsReader = human_lane_change_track = valid_vision_lead = None


# Default lead acceleration decay set to 50% at 1s
_LEAD_ACCEL_TAU = 1.5

# radar tracks
SPEED, ACCEL = 0, 1     # Kalman filter states enum

# stationary qualification parameters
V_EGO_STATIONARY = 4.   # no stationary object flag below this speed

RADAR_TO_CAMERA = 1.52  # RADAR is ~ 1.5m ahead from center of mesh frame

# AP1 Model S and Pre-AP Model S, and the AP1 Model X with openpilot longitudinal (docs/tesla/DIVERGENCES_ap1_vision_only_lead_gate.md).
# The AP2 / AP2.5 Model S and Model X follow their AP1 twins (same Bosch radar path):
# a camera-only lead (no radar track matched) farther than
# VISION_ONLY_FAR_M needs a model prob of VISION_ONLY_FAR_PROB, unless ego is closing on it at VISION_ONLY_CLOSING_MS or more.
VISION_ONLY_FAR_M = 50.
VISION_ONLY_FAR_PROB = .6
VISION_ONLY_CLOSING_MS = 5.


def vision_only_lead_blocked(v_ego: float, lead_msg: capnp._DynamicStructReader, lead_prob: float) -> bool:
  """True if a camera-only lead must not be used: far (strictly beyond 50 m), prob below 0.6, and not closing at 5 m/s or more."""
  if lead_prob >= VISION_ONLY_FAR_PROB or len(lead_msg.x) == 0 or len(lead_msg.v) == 0:
    return False
  if lead_msg.x[0] - RADAR_TO_CAMERA <= VISION_ONLY_FAR_M:
    return False
  return (v_ego - lead_msg.v[0]) < VISION_ONLY_CLOSING_MS


# Cars whose lead filters run with or without openpilot longitudinal (S) and only with it (X). AP2 / AP2.5 follow their AP1 twin.
_LEAD_FILTER_S = ("TESLA_AP1_MODELS", "TESLA_AP2_MODELS")
_LEAD_FILTER_X = ("TESLA_AP1_MODELX", "TESLA_AP2_MODELX")


def vision_only_gate_platform(car_fingerprint, op_long: bool = False) -> bool:
  """The camera-only lead gate runs on the AP1 Model S and the Pre-AP Model S, and on the AP1 Model X only while
  openpilot longitudinal is on (Disable openpilot Longitudinal Control off). With stock cruise the X keeps the stock lead selection.
  The AP2 / AP2.5 Model S follows the AP1 Model S and the AP2 / AP2.5 Model X follows the AP1 Model X."""
  fp = str(car_fingerprint)
  return fp in _LEAD_FILTER_S or is_preap(car_fingerprint) or (fp in _LEAD_FILTER_X and bool(op_long))


# BogPilot radar lead lock (AP1 Model S, the AP1 Model X with openpilot longitudinal, the AP2 / AP2.5 Model S and Model X with
# openpilot longitudinal, and the Pre-AP Model S with the Bosch radar retrofit and openpilot longitudinal).
# Stock match_vision_to_track drops a radar match when the camera's speed and the radar's speed differ by 10 m/s or more
# and the radar track is slower than 3 m/s (6.7 mph). That is meant for stationary clutter. But when the car ahead we are
# already locked on slows to a stop, the camera often still reads it as moving at 30+ mph, so stock throws away the radar's
# correct "stopped" reading at exactly the wrong moment and the planner follows a "moving" camera lead. The lock keeps an
# already-matched radar lead through that: only the same track id that was the camera-matched lead on the previous frame,
# only while it is slower than LEAD_LOCK_SLOW_MS (where stock would drop it), only while the camera lead's distance still
# agrees (the stock 25% / 5 m (16 ft) distance gate), and only while it stays within LEAD_LOCK_PATH_M (about 3 ft) of the
# model's planned path. A stationary object that was never matched as a moving lead can never be locked.
LEAD_LOCK_SLOW_MS = 3.0
LEAD_LOCK_PATH_M = 1.0
LEAD_LOCK_PATH = "/data/params_bogpilot/RadarLeadLock"


def lead_lock_track(lead: capnp._DynamicStructReader, tracks: dict, lock_id: int, path_x, path_y):
  """The locked radar track if it still qualifies (see LEAD_LOCK_*), else None."""
  track = tracks.get(lock_id) if lock_id >= 0 else None
  if track is None or len(lead.x) == 0:
    return None
  if track.vLead > LEAD_LOCK_SLOW_MS:
    return None                       # the stock velocity check (v_ego + vRel > 3) passes for it: stock decides
  offset_vision_dist = lead.x[0] - RADAR_TO_CAMERA
  if not abs(track.dRel - offset_vision_dist) < max(offset_vision_dist * .25, 5.0):   # the stock distance gate
    return None
  off = path_offset(track.dRel, track.yRel, path_x, path_y)
  if not (math.isfinite(off) and abs(off) <= LEAD_LOCK_PATH_M):
    return None
  return track


def ap1_lead_filter_platform(car_fingerprint, op_long: bool = False) -> bool:
  """The AP1 radar lead one-frame glitch filter (lead_filter.py) runs on the AP1 Model S, and on the AP1 Model X only
  while openpilot longitudinal is on. The AP2 / AP2.5 Model S and Model X follow their AP1 twin (same Bosch radar).
  Every other car (and the X with stock cruise) keeps the stock leads."""
  fp = str(car_fingerprint)
  return fp in _LEAD_FILTER_S or (fp in _LEAD_FILTER_X and bool(op_long))


def radar_lead_lock_enabled(fingerprint, op_long: bool, path: str = LEAD_LOCK_PATH, preap_radar: bool = False) -> bool:
  """AP1 and AP2 / AP2.5 Model S and Model X with openpilot longitudinal; the Pre-AP Model S only with openpilot longitudinal
  and the Bosch radar retrofit on (preap_radar). On unless the file holds "0". Read once at start."""
  if not (ap1_lead_filter_platform(fingerprint, op_long) or fusion_rules_platform(fingerprint, op_long, preap_radar)) or not op_long:
    return False
  try:
    with open(path) as f:
      return f.read().strip() != "0"
  except OSError:
    return True


class KalmanParams:
  def __init__(self, dt: float):
    # Lead Kalman Filter params, calculating K from A, C, Q, R requires the control library.
    # hardcoding a lookup table to compute K for values of radar_ts between 0.01s and 0.2s
    assert dt > .01 and dt < .2, "Radar time step must be between .01s and 0.2s"
    self.A = [[1.0, dt], [0.0, 1.0]]
    self.C = [1.0, 0.0]
    #Q = np.matrix([[10., 0.0], [0.0, 100.]])
    #R = 1e3
    #K = np.matrix([[ 0.05705578], [ 0.03073241]])
    dts = [i * 0.01 for i in range(1, 21)]
    K0 = [0.12287673, 0.14556536, 0.16522756, 0.18281627, 0.1988689,  0.21372394,
          0.22761098, 0.24069424, 0.253096,   0.26491023, 0.27621103, 0.28705801,
          0.29750003, 0.30757767, 0.31732515, 0.32677158, 0.33594201, 0.34485814,
          0.35353899, 0.36200124]
    K1 = [0.29666309, 0.29330885, 0.29042818, 0.28787125, 0.28555364, 0.28342219,
          0.28144091, 0.27958406, 0.27783249, 0.27617149, 0.27458948, 0.27307714,
          0.27162685, 0.27023228, 0.26888809, 0.26758976, 0.26633338, 0.26511557,
          0.26393339, 0.26278425]
    self.K = [[np.interp(dt, dts, K0)], [np.interp(dt, dts, K1)]]


class Track:
  def __init__(self, identifier: int, v_lead: float, kalman_params: KalmanParams):
    self.identifier = identifier
    self.cnt = 0
    self.aLeadTau = FirstOrderFilter(_LEAD_ACCEL_TAU, 0.45, DT_MDL)
    self.K_A = kalman_params.A
    self.K_C = kalman_params.C
    self.K_K = kalman_params.K
    self.kf = KF1D([[v_lead], [0.0]], self.K_A, self.K_C, self.K_K)

  def update(self, d_rel: float, y_rel: float, v_rel: float, v_lead: float):
    # relative values, copy
    self.dRel = d_rel   # LONG_DIST
    self.yRel = y_rel   # -LAT_DIST
    self.vRel = v_rel   # REL_SPEED
    self.vLead = v_lead

    # computed velocity and accelerations
    if self.cnt > 0:
      self.kf.update(self.vLead)

    self.vLeadK = float(self.kf.x[SPEED][0])
    self.aLeadK = float(self.kf.x[ACCEL][0])

    # Learn if constant acceleration
    if abs(self.aLeadK) < 0.5:
      self.aLeadTau.x = _LEAD_ACCEL_TAU
    else:
      self.aLeadTau.update(0.0)

    self.cnt += 1

  def get_RadarState(self, model_prob: float = 0.0):
    return {
      "dRel": float(self.dRel),
      "yRel": float(self.yRel),
      "vRel": float(self.vRel),
      "vLead": float(self.vLead),
      "vLeadK": float(self.vLeadK),
      "aLeadK": float(self.aLeadK),
      "aLeadTau": float(self.aLeadTau.x),
      "present": True,
      "modelProb": model_prob,
      "radar": True,
      "radarTrackId": self.identifier,
    }

  def potential_low_speed_lead(self, v_ego: float):
    # stop for stuff in front of you and low speed, even without model confirmation
    # Radar points closer than 0.75, are almost always glitches on toyota radars
    return abs(self.yRel) < 1.0 and (v_ego < V_EGO_STATIONARY) and (0.75 < self.dRel < 25)

  def __str__(self):
    ret = f"x: {self.dRel:4.1f}  y: {self.yRel:4.1f}  v: {self.vRel:4.1f}  a: {self.aLeadK:4.1f}"
    return ret


def laplacian_pdf(x: float, mu: float, b: float):
  b = max(b, 1e-4)
  return math.exp(-abs(x-mu)/b)


def match_vision_to_track(v_ego: float, lead: capnp._DynamicStructReader, tracks: dict[int, Track], side_check: bool = False):
  offset_vision_dist = lead.x[0] - RADAR_TO_CAMERA

  def prob(c):
    prob_d = laplacian_pdf(c.dRel, offset_vision_dist, lead.xStd[0])
    prob_y = laplacian_pdf(c.yRel, -lead.y[0], lead.yStd[0])
    prob_v = laplacian_pdf(c.vRel + v_ego, lead.v[0], lead.vStd[0])

    # This isn't exactly right, but it's a good heuristic
    return prob_d * prob_y * prob_v

  candidates = tracks.values()
  # AP1 lead side check (tesla_ap1/lead_side_check.py, default off): at 34 mph and up, a track more than 2.5 m (or 2x the
  # camera's sideways std) to the side of the camera lead cannot be its match. No candidate -> None (camera lead is used).
  if side_check and v_ego >= SIDE_CHECK_MIN_SPEED_MS and len(lead.y) and len(lead.yStd):
    candidates = [c for c in candidates if track_within_side_limit(c.yRel, lead.y[0], lead.yStd[0])]
    if not candidates:
      return None
  track = max(candidates, key=prob)

  # if no 'sane' match is found return -1
  # stationary radar points can be false positives
  dist_sane = abs(track.dRel - offset_vision_dist) < max([(offset_vision_dist)*.25, 5.0])
  vel_sane = (abs(track.vRel + v_ego - lead.v[0]) < 10) or (v_ego + track.vRel > 3)
  if dist_sane and vel_sane:
    return track
  else:
    return None


def get_RadarState_from_vision(lead_msg: capnp._DynamicStructReader, v_ego: float, model_v_ego: float, lead_prob: float):
  lead_v_rel_pred = lead_msg.v[0] - model_v_ego
  return {
    "dRel": float(lead_msg.x[0] - RADAR_TO_CAMERA),
    "yRel": float(-lead_msg.y[0]),
    "vRel": float(lead_v_rel_pred),
    "vLead": float(v_ego + lead_v_rel_pred),
    "vLeadK": float(v_ego + lead_v_rel_pred),
    "aLeadK": float(lead_msg.a[0]),
    "aLeadTau": 0.3,
    "modelProb": float(lead_prob),
    "present": True,
    "radar": False,
    "radarTrackId": -1,
  }


def get_lead(v_ego: float, ready: bool, tracks: dict[int, Track], lead_msg: capnp._DynamicStructReader,
             model_v_ego: float, lead_prob: float, low_speed_override: bool = True, preferred_track=None,
             lead_threshold: float = .5, vision_only_gate: bool = False, side_check: bool = False,
             lock_track=None) -> dict[str, Any]:
  # Determine leads, this is where the essential logic happens
  if len(tracks) > 0 and ready and lead_prob > lead_threshold:  # BogPilot phase3: adopted Lead Detection Confidence Threshold, else stock .5
    if preferred_track is not None and valid_vision_lead(lead_msg):
      track = preferred_track
    else:
      track = match_vision_to_track(v_ego, lead_msg, tracks, side_check=side_check)
      # BogPilot AP1 radar lead lock (lead_lock_track): keep the locked, now slow, radar lead when stock dropped it or
      # matched the camera lead to a farther track. Only ever a closer, slower lead than stock's choice: adds braking.
      if lock_track is not None and (track is None or lock_track.dRel < track.dRel):
        track = lock_track
  else:
    track = None

  lead_dict = {'present': False}
  if track is not None:
    lead_dict = track.get_RadarState(lead_prob)
  elif (track is None) and ready and (lead_prob > lead_threshold):
    if not (vision_only_gate and vision_only_lead_blocked(v_ego, lead_msg, lead_prob)):
      lead_dict = get_RadarState_from_vision(lead_msg, v_ego, model_v_ego, lead_prob)

  if low_speed_override:
    low_speed_tracks = [c for c in tracks.values() if c.potential_low_speed_lead(v_ego)]
    if len(low_speed_tracks) > 0:
      closest_track = min(low_speed_tracks, key=lambda c: c.dRel)

      # Only choose new track if it is actually closer than the previous one
      if (not lead_dict['present']) or (closest_track.dRel < lead_dict['dRel']):
        lead_dict = closest_track.get_RadarState()

  return lead_dict


class RadarD:
  # Pre-AP filters are off unless __init__ turns them on (also for a RadarD built without __init__).
  stuck_filter = None
  low_speed_override = True
  radar_priority = None
  lead_lock = False
  lead_lock_id = -1
  stopped_gate = None

  def __init__(self, delay: float = 0.0, ap1_lead_filter: bool = False, stopping_runtime=None, lane_change_settings=None,
               lead_threshold: float = .5, preap: bool = False, vision_only_gate: bool = False, side_check: bool = False,
               radar_only_lead: bool = False, radar_priority: bool = False, lead_lock: bool = False,
               stopped_lead_gate: bool = False, radar_guards: bool = False):
    self.lead_threshold = lead_threshold
    # Radar lead lock (lead_lock_track) and stopped lead gate (stopped_lead_gate.py): AP1 Model S / X with op long, and the Pre-AP
    # Model S with the Bosch radar retrofit and op long
    self.lead_lock = bool(lead_lock)
    self.lead_lock_id = -1
    self.stopped_gate = StoppedLeadGate(DT_MDL, enabled=True) if stopped_lead_gate else None
    self._rp_selected_id = -1
    # Fast aLeadTau on corroborated lead braking: not on Pre-AP, except the Pre-AP Bosch radar retrofit with op long (radar_guards).
    self.corroborated_brake_tau = None if (preap and not radar_guards) else CorroboratedBrakeTau(DT_MDL)
    self.radar_priority = RadarPriority(DT_MDL, enabled=True) if radar_priority else None  # AP1 family and Pre-AP radar retrofit with op long (radar_priority.py)
    self.side_check = side_check  # AP1LeadSideCheck: AP1 Model S / X with op long, user opt-in (default off); else False (stock)
    # Opt-in (default off): radar-only lead for a close, closing, moving in-lane car the camera has not confirmed
    self.radar_only = RadarOnlyLeadGate(DT_MDL, enabled=radar_only_lead)
    self.vision_only_gate = vision_only_gate  # AP1 and Pre-AP Model S, AP1 Model X with op long; else False (stock)
    # Pre-AP Bosch retrofit only: docs/tesla/DIVERGENCES_preap_radar_filters.md (2). None everywhere else.
    self.stuck_filter = StuckTrackFilter() if preap else None
    # Pre-AP: no radar-only low-speed lead; Tinkla, NAP and 0.9.7 keep the stock override (DIVERGENCES (3)).
    self.low_speed_override = not preap
    self.stopping_runtime = stopping_runtime
    self.lane_change_settings = lane_change_settings
    self.ap1_lead_filters = [Ap1LeadGlitchFilter(DT_MDL) for _ in range(2)] if ap1_lead_filter else None
    # Radar lead guards (radar_lead_guards.py): the cars the glitch filter runs on, and the Pre-AP Model S with the Bosch radar
    # retrofit and openpilot longitudinal (radar_guards). None everywhere else (stock). The glitch filter itself stays AP1 only.
    self.ghost_filter = StoppedGhostFilter() if (ap1_lead_filter or radar_guards) else None
    self.far_hold = FarLeadHold(DT_MDL) if (ap1_lead_filter or radar_guards) else None
    self.tracks: dict[int, Track] = {}
    self.kalman_params = KalmanParams(DT_MDL)
    self.lead_prob_filters = [FirstOrderFilter(0.0, 0.2, DT_MDL) for _ in range(2)]

    self.v_ego = 0.0
    self.v_ego_hist = deque([0.0], maxlen=int(round(delay / DT_MDL))+1)
    self.last_v_ego_frame = -1

    self.radar_state: capnp._DynamicStructBuilder | None = None
    self.radar_state_valid = False

    self.ready = False
    # Step 1: in-memory record of the lead selection layers (arbitration_record.py); read-only, never changes a lead.
    self.lead_record = LeadRecord()

  def update(self, sm: messaging.SubMaster, rr: car.RadarData, *, traffic_mode=None):
    self.ready = sm.seen['modelV2']

    if sm.recv_frame['carState'] != self.last_v_ego_frame:
      self.v_ego = sm['carState'].vEgo
      self.v_ego_hist.append(self.v_ego)
      self.last_v_ego_frame = sm.recv_frame['carState']

    ar_pts = {pt.trackId: [pt.dRel, pt.yRel, pt.vRel] for pt in rr.points}
    if self.stuck_filter is not None:
      # Pre-AP: drop a track whose range stays fixed while ego speed changes (no reference has this; DIVERGENCES (2))
      t = sm.logMonoTime['modelV2'] * 1e-9
      self.stuck_filter.prune(ar_pts.keys())
      ar_pts = {k: p for k, p in ar_pts.items() if not self.stuck_filter.update(k, p[0], p[2], self.v_ego, t)}

    # *** remove missing points from meta data ***
    for ids in list(self.tracks.keys()):
      if ids not in ar_pts:
        self.tracks.pop(ids, None)
    if self.ghost_filter is not None:
      self.ghost_filter.prune(ar_pts.keys())

    # *** compute the tracks ***
    for ids in ar_pts:
      rpt = ar_pts[ids]

      # align v_ego by a fixed time to align it with the radar measurement
      v_lead = rpt[2] + self.v_ego_hist[0]

      # create the track if it doesn't exist or it's a new track
      if ids not in self.tracks:
        self.tracks[ids] = Track(ids, v_lead, self.kalman_params)
        if self.ghost_filter is not None:
          self.ghost_filter.track_created(ids, self.v_ego)
      self.tracks[ids].update(rpt[0], rpt[1], rpt[2], v_lead)

    if self.radar_priority is not None:
      try:
        self.radar_priority.update(self.v_ego, self.tracks)
      except Exception:
        cloudlog.exception("radard: radar priority unavailable; stock")
        self.radar_priority = None

    # *** publish radarState ***
    self.radar_state_valid = sm.all_checks()
    self.radar_state = log.RadarState.new_message()
    self.radar_state.mdMonoTime = sm.logMonoTime['modelV2']
    self.radar_state.radarErrors = rr.errors

    self.lead_record.begin()
    if len(sm['modelV2'].velocity.x):
      model_v_ego = sm['modelV2'].velocity.x[0]
    else:
      model_v_ego = self.v_ego
    leads_v3 = sm['modelV2'].leadsV3
    if len(leads_v3) > 1:
      for i in range(2):
        # Asymmetric filter on lead prob to keep lead when uncertain
        lead_prob = leads_v3[i].prob
        if lead_prob > self.lead_prob_filters[i].x:
          self.lead_prob_filters[i].x = lead_prob
        else:
          self.lead_prob_filters[i].update(lead_prob)

      self._select_leads(sm, rr, leads_v3, model_v_ego)

    # Only final selected leads are offset, once per newly allocated radarState.
    # Raw tracks/AP1 filtering/association remain in physical coordinates.
    d_selected = self.radar_state.leadOne.dRel
    if self.stopping_runtime is not None:
      try:
        self.stopping_runtime.adjust_radar_state(self.radar_state, traffic_mode=traffic_mode)
      except Exception:
        cloudlog.exception("BogPilot stopped-distance settings unavailable")
    self.lead_record.end(self.radar_state.leadOne, self.radar_state.leadOne.dRel != d_selected, sm.logMonoTime['modelV2'])

  # Stage 4 (control-layering step 7): lead selection, one method per layer, in this order. The stuck-track filter runs before
  # _select_leads (in update(), on the raw radar points) and the stopped-distance offset after it. The stopped-ghost filter and
  # the radar lead lock are inputs to the stock layer (which tracks it may pick, which locked track it keeps), not layers of
  # their own: they never replace leadOne themselves.
  LEAD_PRIORITY = ("stuck_filter", "stock", "human_lane_change", "radar_only", "glitch_filter", "far_hold", "radar_priority",
                   "vision_restore", "stopped_gate", "stopped_offset")

  def _select_leads(self, sm, rr, leads_v3, model_v_ego):
    """Layers 2-9 of LEAD_PRIORITY, in that order (the lead filters' probabilities are already updated)."""
    md = sm['modelV2']
    path_x, path_y = list(md.position.x), list(md.position.y)   # plain lists: capnp lists take no negative index
    lead_tracks = self._lead_ghost_filter()
    lock_track = self._lead_lock_track(leads_v3, path_x, path_y)
    self._lead_stock(leads_v3, model_v_ego, lead_tracks, lock_track)
    self._lead_human_lane_change(sm, rr, leads_v3, model_v_ego, lead_tracks)
    self._lead_lock_follow()
    self._lead_radar_only(sm, leads_v3)
    self._lead_glitch_filter(leads_v3)
    self._lead_far_hold()
    self._lead_radar_priority(leads_v3, model_v_ego)
    self._lead_stopped_gate(leads_v3, path_x, path_y)
    cbt = getattr(self, "corroborated_brake_tau", None)
    if cbt is not None:
      fast_tau = cbt.update(self.radar_state.leadOne)
      if fast_tau is not None:
        self.radar_state.leadOne.aLeadTau = fast_tau

  def _lead_ghost_filter(self):
    """Stock layer input: the tracks the stock / human-lane-change pick may use (stopped ghosts left out)."""
    lead_tracks = self.tracks
    if self.ghost_filter is not None:
      ghosts = self.ghost_filter.ghost_ids(self.v_ego, self.tracks, self.lead_prob_filters[0].x, self.lead_threshold, V_EGO_STATIONARY)
      if ghosts:
        lead_tracks = {k: v for k, v in self.tracks.items() if k not in ghosts}
    return lead_tracks

  def _lead_lock_track(self, leads_v3, path_x, path_y):
    """Stock layer input: the locked radar track to keep (or None)."""
    lock_track = None
    if self.lead_lock:
      try:
        lock_track = lead_lock_track(leads_v3[0], self.tracks, self.lead_lock_id, path_x, path_y)
      except Exception:
        cloudlog.exception("radard: radar lead lock unavailable; stock")
        self.lead_lock = False
    return lock_track

  def _lead_stock(self, leads_v3, model_v_ego, lead_tracks, lock_track):
    self.radar_state.leadOne = get_lead(self.v_ego, self.ready, lead_tracks, leads_v3[0], model_v_ego, self.lead_prob_filters[0].x,
                                       low_speed_override=self.low_speed_override,
                                       lead_threshold=self.lead_threshold, vision_only_gate=self.vision_only_gate, side_check=self.side_check,
                                       lock_track=lock_track)
    self.lead_record.layer("stock", self.radar_state.leadOne)
    self.radar_state.leadTwo = get_lead(self.v_ego, self.ready, lead_tracks, leads_v3[1], model_v_ego, self.lead_prob_filters[1].x, low_speed_override=False,
                                       lead_threshold=self.lead_threshold, vision_only_gate=self.vision_only_gate, side_check=self.side_check)

  def _lead_human_lane_change(self, sm, rr, leads_v3, model_v_ego, lead_tracks):
    # Human adjacent preference: ONLY leadOne, and only when settings.human (Phase3HumanLaneChangesEnabled
    # adopted, or on by default on the AP1 Model S and AP1 Model X). leadTwo keeps the in-lane match (never duplicated).
    if self.lane_change_settings is not None:
      try:
        preferred = human_lane_change_track(
          self.tracks, sm['modelV2'],
          {self.radar_state.leadOne.radarTrackId, self.radar_state.leadTwo.radarTrackId} - {-1},
          enabled=self.lane_change_settings.read().human,
          valid=self.ready and self.radar_state_valid and not any(rr.errors.to_dict().values()))
      except Exception:
        cloudlog.exception("radard: human lane change lead unavailable; stock")
        preferred = None
      if preferred is not None:
        self.radar_state.leadOne = get_lead(self.v_ego, self.ready, lead_tracks, leads_v3[0], model_v_ego,
                                            self.lead_prob_filters[0].x, low_speed_override=self.low_speed_override,
                                            preferred_track=preferred,
                                            lead_threshold=self.lead_threshold, vision_only_gate=self.vision_only_gate, side_check=self.side_check)
        self.lead_record.layer("human_lane_change", self.radar_state.leadOne)

  def _lead_lock_follow(self):
    # The lock follows the camera-matched radar lead (modelProb is the camera's prob; radar-only marks are tiny).
    lo = self.radar_state.leadOne
    self.lead_lock_id = int(lo.radarTrackId) if (self.lead_lock and lo.present and lo.radar and
                                                 lo.modelProb > self.lead_threshold) else -1

  def _lead_radar_only(self, sm, leads_v3):
    if self.radar_only.enabled:
      try:
        md = sm['modelV2']
        # capnp lists take an integer index only: a slice raises TypeError (pycapnp 2.1.0), so index the two leads.
        vis = [float(leads_v3[i].x[0]) - RADAR_TO_CAMERA for i in range(2) if len(leads_v3[i].x) and leads_v3[i].prob > self.lead_threshold]
        lead_one = self.radar_state.leadOne
        cur = float(lead_one.dRel) if lead_one.present else None
        tr = self.radar_only.update(self.v_ego, self.tracks, list(md.position.x), list(md.position.y), vis, cur)
        if tr is not None:
          self.radar_state.leadOne = tr.get_RadarState(0.0)
          self.lead_record.layer("radar_only", self.radar_state.leadOne)
      except Exception:
        # Log once, then stay on stock lead selection for the rest of the drive (no per-tick error at 20 Hz).
        cloudlog.exception("radard: radar-only lead unavailable; stock")
        self.radar_only.enabled = False

  def _lead_glitch_filter(self, leads_v3):
    if self.ap1_lead_filters is not None:
      before = (bool(self.radar_state.leadOne.present), float(self.radar_state.leadOne.dRel))
      for i, field in enumerate(("leadOne", "leadTwo")):
        lead = getattr(self.radar_state, field).to_dict()
        lead["status"] = lead.pop("present")
        model_lead = leads_v3[i]
        filtered = dict(self.ap1_lead_filters[i].update(lead, model_lead.prob,
                        float(model_lead.x[0]) - RADAR_TO_CAMERA if len(model_lead.x) else 0.0,
                        float(model_lead.v[0]) if len(model_lead.v) else 0.0, self.lead_threshold))
        filtered["present"] = filtered.pop("status", False)
        setattr(self.radar_state, field, filtered)
      if (bool(self.radar_state.leadOne.present), float(self.radar_state.leadOne.dRel)) != before:
        self.lead_record.layer("glitch_filter", self.radar_state.leadOne)

  def _lead_far_hold(self):
    if self.far_hold is not None:
      # Before radar priority on purpose: the urgent braking layer still sees every track and can still pick this lead
      lead_one = self.radar_state.leadOne
      if not self.far_hold.update(self.v_ego, bool(lead_one.present), float(lead_one.dRel), float(lead_one.vLead),
                                  float(lead_one.modelProb)):
        self.radar_state.leadOne = {'present': False}
        self.lead_record.layer("far_hold", self.radar_state.leadOne)

  def _lead_radar_priority(self, leads_v3, model_v_ego):
    """radar_priority, then vision_restore when no priority track replaced leadOne."""
    self._rp_selected_id = -1
    if self.radar_priority is not None:
      # After the glitch filter on purpose: a steady track (0.6 s and more) is not a one-frame glitch, and the filter state
      # stays exactly the stock one. Only replaces leadOne, only by a nearer lead that asks for at least as much braking.
      try:
        lead_one = self.radar_state.leadOne
        tr = self.radar_priority.select(self.v_ego, bool(lead_one.present), float(lead_one.dRel), float(lead_one.vLead),
                                        bool(lead_one.radar), int(lead_one.radarTrackId))
        if tr is not None:
          self._rp_selected_id = int(tr.identifier)
          self.radar_state.leadOne = lead_dict(tr, bool(lead_one.present), float(lead_one.aLeadK))
          self.lead_record.layer("radar_priority", self.radar_state.leadOne)
        elif (not lead_one.present and self.vision_only_gate and self.ready and self.lead_prob_filters[0].x > self.lead_threshold and
              vision_corroborated(leads_v3[0], self.radar_priority.steady_d) and
              vision_only_lead_blocked(self.v_ego, leads_v3[0], self.lead_prob_filters[0].x)):
          # the far / low prob camera gate must not drop the only lead while a steady in-lane radar track corroborates it
          self.radar_state.leadOne = get_RadarState_from_vision(leads_v3[0], self.v_ego, model_v_ego, self.lead_prob_filters[0].x)
          self.lead_record.layer("vision_restore", self.radar_state.leadOne)
      except Exception:
        cloudlog.exception("radard: radar priority unavailable; stock")
        self.radar_priority = None

  def _lead_stopped_gate(self, leads_v3, path_x, path_y):
    if self.stopped_gate is not None:
      # Stopped lead gate (stopped_lead_gate.py), last on purpose: it sees the lead every other layer chose and only
      # replaces it with a closer stopped radar track in our path that the camera lines up with by distance.
      try:
        lead_one = self.radar_state.leadOne
        cam = leads_v3[0]
        cam_d = float(cam.x[0]) - RADAR_TO_CAMERA if len(cam.x) else math.nan
        lead_two = self.radar_state.leadTwo
        stock_req = max([required_decel(self.v_ego, float(ld.vLead), float(ld.dRel)) for ld in (lead_one, lead_two) if ld.present],
                        default=0.0)
        tr = self.stopped_gate.update(self.v_ego, self.tracks, float(cam.prob), cam_d, path_x, path_y,
                                      bool(lead_one.present), float(lead_one.dRel), float(lead_one.vLead), stock_req,
                                      lead_radar=bool(lead_one.radar),
                                      cam_v=float(cam.v[0]) if len(cam.v) else math.nan,
                                      rp_track_id=self._rp_selected_id,
                                      cam_y=float(cam.y[0]) if len(cam.y) else math.nan)
        if tr is not None:
          ld = tr.get_RadarState(SLG_MODEL_PROB)
          ld["aLeadK"] = min(ld["aLeadK"], 0.0)       # never predict a stopped lead that speeds up
          self.radar_state.leadOne = ld
          self.lead_record.layer("stopped_gate", self.radar_state.leadOne)
      except Exception:
        cloudlog.exception("radard: stopped lead gate unavailable; stock")
        self.stopped_gate = None

  def publish(self, pm: messaging.PubMaster):
    assert self.radar_state is not None

    radar_msg = messaging.new_message("radarState")
    radar_msg.valid = self.radar_state_valid
    radar_msg.radarState = self.radar_state
    pm.send("radarState", radar_msg)



RADAR_ONLY_LEAD_PATH = "/data/params_bogpilot/RadarOnlyCloseLead"


def radar_only_lead_enabled(fingerprint, op_long: bool, path: str = RADAR_ONLY_LEAD_PATH, preap_radar: bool = False) -> bool:
  """AP1 Model S/X with openpilot long, or the Pre-AP Model S with openpilot long and the Bosch radar retrofit on (preap_radar),
  and only when the file holds "1" (absent = off). Read once at start."""
  if not ((is_ap1_family(fingerprint) and op_long) or fusion_rules_platform(fingerprint, op_long, preap_radar)):
    return False
  try:
    with open(path) as f:
      return f.read().strip() == "1"
  except OSError:
    return False


def radar_tracks_min_freq(fingerprint) -> dict[str, float] | None:
  """Lower-only radarTracks FrequencyTracker floor for AP1 Bosch (Model S and X)."""
  if is_ap1_family(fingerprint):
    return {"radarTracks": AP1_RADARTRACKS_MIN_FREQ_HZ}
  return None


# fuses camera and radar data for best lead detection
def main() -> None:
  from openpilot.selfdrive.controls.lib.bogpilot_radar import SERVICES as BOGPILOT_RADAR_SERVICES, BogPilotRadar
  # BogPilot startup: wait for CarParams and build state on the normal cores first. Pinned to core 7 at once, this
  # process read CarParams ~0.9 s after card wrote it (modeld, FIFO 54 on core 7, starts its first frames at the same
  # moment). Steady-state core and priority are unchanged: they are set right before the loop.

  # wait for stats about the car to come in from controls
  cloudlog.info("radard is waiting for CarParams")
  CP = messaging.log_from_bytes(Params().get("CarParams", block=True), car.CarParams)
  cloudlog.info("radard got CarParams")

  # *** setup messaging
  sm = messaging.SubMaster(['modelV2', 'carState', 'radarTracks'], poll='modelV2',
                           min_freq=radar_tracks_min_freq(CP.carFingerprint))
  pm = messaging.PubMaster(['radarState', *BOGPILOT_RADAR_SERVICES])

  lead_threshold = .5
  try:
    from openpilot.common.bogpilot_store import ParamStore as _PS
    from openpilot.selfdrive.controls.lib.phase3_following import FollowingToggles, lead_detection_threshold
    lead_threshold = lead_detection_threshold(FollowingToggles.read(_PS(), CP))
  except Exception:
    cloudlog.exception("radard: lead detection sensitivity read failed, using stock")
  try:  # optional consumer: any init failure must not take radard (and engagement) down; None = stock radar behaviour
    from openpilot.common.bogpilot_store import ParamStore
    from openpilot.selfdrive.controls.lib.phase3_long_stopping import LongStoppingRuntime
    stopping = LongStoppingRuntime(ParamStore(cache_ttl=1.0), CP)
  except Exception:
    cloudlog.exception("radard: stopping runtime unavailable; stock behaviour")
    stopping = None
  try:
    lane_settings = LaneChangeSettingsReader(CP=CP)
  except Exception:
    cloudlog.exception("radard: lane change settings unavailable; stock behaviour")
    lane_settings = None
  op_long = bool(CP.openpilotLongitudinalControl)
  # Pre-AP Model S with the Bosch radar retrofit on (radarUnavailable False) AND openpilot longitudinal (Comma Pedal): the only Pre-AP
  # car the radar lead-fusion rules run on. Camera-only Pre-AP and steering-only Pre-AP keep their lead selection unchanged.
  try:
    preap_radar = preap_radar_fusion_platform(CP.carFingerprint, op_long, bool(CP.radarUnavailable))
  except Exception:
    cloudlog.exception("radard: Pre-AP radar fusion platform unreadable; off")
    preap_radar = False
  try:  # read once at start; any failure = off (stock match)
    side_check = side_check_active(CP.carFingerprint, op_long)
  except Exception:
    cloudlog.exception("radard: lead side check setting unreadable; off")
    side_check = False
  try:
    radar_only_lead = radar_only_lead_enabled(CP.carFingerprint, op_long, preap_radar=preap_radar)
  except Exception:
    cloudlog.exception("radard: radar-only lead setting unreadable; off")
    radar_only_lead = False
  try:
    radar_priority = radar_priority_enabled(CP.carFingerprint, op_long, preap_radar=preap_radar)
  except Exception:
    cloudlog.exception("radard: radar priority setting unreadable; off")
    radar_priority = False
  try:
    lead_lock = radar_lead_lock_enabled(CP.carFingerprint, op_long, preap_radar=preap_radar)
  except Exception:
    cloudlog.exception("radard: radar lead lock setting unreadable; off")
    lead_lock = False
  try:
    stopped_gate = stopped_lead_gate_enabled(CP.carFingerprint, op_long, preap_radar=preap_radar)
  except Exception:
    cloudlog.exception("radard: stopped lead gate setting unreadable; off")
    stopped_gate = False
  RD = RadarD(CP.radarDelay, ap1_lead_filter=ap1_lead_filter_platform(CP.carFingerprint, op_long), stopping_runtime=stopping,
              lane_change_settings=lane_settings, lead_threshold=lead_threshold, preap=is_preap(CP.carFingerprint),
              vision_only_gate=vision_only_gate_platform(CP.carFingerprint, op_long),
              side_check=side_check, radar_only_lead=radar_only_lead, radar_priority=radar_priority,
              lead_lock=lead_lock, stopped_lead_gate=stopped_gate, radar_guards=preap_radar)
  BP = BogPilotRadar(CP)

  config_realtime_process(7, Priority.CTRL_LOW)  # core 5 is the UI (first drive: UI 83% + plannerd + radard saturated it, radarState <16 Hz); not core 6 = camerad (SCHED_OTHER on an isolated core): modeld (FIFO 54) preempts us here, we never preempt camerad

  while 1:
    sm.update()

    # card mirrors this authoritative carState field to bogpilotCarState.
    traffic_mode = bool(sm['carState'].bogpilot.trafficModeEnabled) if sm.all_checks(['carState']) else None
    RD.update(sm, sm['radarTracks'], traffic_mode=traffic_mode)
    RD.publish(pm)
    # BogPilot: adjacent leads for BSM flames / UI (bogpilotRadarState)
    BP.update(RD, sm)
    BP.publish(pm, RD.radar_state_valid)


if __name__ == "__main__":
  main()
