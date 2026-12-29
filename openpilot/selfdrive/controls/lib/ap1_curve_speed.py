"""AP1 / Pre-AP curve speed control for the 0.11.2 C3X planner (regular and Experimental mode alike).

Wires the curve speed planner (curve_speed_planner.py: one fused vision + map envelope, one braking stage, one shaping)
into LongitudinalPlanner, keeps BogPilot's CSC learning (bogpilot_csc.py) and fills the bogpilotPlan CSC fields the
cluster's CSC MAX slot and the IC set digit read.

Authority (can only slow the car down, only for curves):
  * the curve request a_curve (<= 0, CurveMaxDecel floor, on Pre-AP the Pedal Regen Limit, jerk limited) is one more min() candidate in CurveArbiter;
    the lead MPC, cruise and Experimental (e2e) candidates are untouched, so lead following is never weakened
  * the cruise speed loop tracks min(set speed, approach-speed envelope), so the cruise target itself comes down for a
    curve; cap_cruise_accel() only limits how fast POSITIVE cruise accel may rise while a curve slower than the set
    speed is in the envelope, so a candidate switch never steps the plan up
  * the existing reactive turn limit in get_cruise_accel and the ACCEL_MIN/MAX clip stay as they are
  * no exit hold and no no-raise latch: when the envelope ahead clears the request releases at CurveReleaseJerk

Active only where csc_platform.csc_supported allows it (TESLA_AP1_MODELS / TESLA_AP1_MODELX with openpilot longitudinal,
or TESLA_PREAP_MODELS with openpilot longitudinal and a calibrated Comma Pedal) and CurveSpeedController is on. On Pre-AP
it controls speed only while the pedal is live and the pull FSM is in FULL (csc_platform.csc_gate); in steering only it
never brakes, but may still learn (training). Control also needs: engaged, no state reset, above CRUISING_SPEED, no
blinker or model lane change. Everything fails closed: stock ACC, other cars, no-pedal Pre-AP, toggle off, a stale /
invalid modelV2 or carState, short or non-finite model arrays, or a non-finite speed release the curve request (at the
release jerk; a state reset drops it at once) and publish bogpilotPlan.cscActive = False so the UI blanks.

Map Curve Speed (CSCMapCurvature, mapd v2 only): mapd v2's mapCurveSpeed, rescaled from mapd's 2.0 m/s^2 to the one
lateral limit (never up) and floored at CRUISING_SPEED, is a point of the same envelope as the vision nodes, so a curve
only the map knows about brakes the same way (no vision gate). With the curve blend on (curve_speed_planner.
CURVE_BLEND_LIFT) the map speed enters unraised, and Increase Curve Target Speed (CurveTargetSpeedIncrease, 0..15 %,
shipped 0 %) is applied once at the end of the vision + map blend. With the blend off it is raised by that percentage
here, after the lateral limit so that limit cannot undo it. mapd's
own value (its trigger distance) is not raised. Only with a fresh mapdOut (<= 0.5 s). Toggle off (or
mapd v1): nothing is read.

CurveDetector and RoadCurvatureFilter remain for the HUD (cscControllingSpeed, roadCurvature) only; the braking never
reads them. ShowCSCStatus is display only and is read by the UI, never here.

Units: speeds m/s, road curvature 1/m (signed, daily sign convention), accelerations m/s^2.
"""
from __future__ import annotations

import math
import time

from openpilot.cereal import log

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import ModelClock
from openpilot.selfdrive.controls.lib import curve_speed_planner as _csp
DIR_MIN_CURVATURE = 0.0015     # 1/m, opposite governing curvature must be at least this to count toward a direction switch
DIR_HOLD_S = 0.45              # s, opposite governing direction must dominate this long before the HUD direction switches
from openpilot.selfdrive.controls.lib.curve_speed_planner import (DEFAULT_ACTION_DELAY, RELEASE_JERK,
                                                                  TESLA_CSC_MAX_LAT_ACCEL, curve_speed_planner_for,
                                                                  curve_target_speed_scale, pedal_curve_floor,
                                                                  vision_curve_points)
from openpilot.selfdrive.controls.lib.bogpilot_csc import (CRUISING_SPEED, MINIMUM_LATERAL_ACCELERATION, CurveSpeedController,
                                                           CurveDetector, RoadCurvatureFilter, TrackingLead)
from openpilot.selfdrive.controls.lib.csc_platform import csc_gate, csc_supported, is_preap

try:
  from opendbc.car.tesla_ap1.preap.vdas_constants import REGEN_MAX as PREAP_PEDAL_REGEN_MAX   # Pedal Regen Limit setting (m/s^2, <= 0)
except ImportError:  # opendbc without the Pre-AP port
  PREAP_PEDAL_REGEN_MAX = None

AP1 = "TESLA_AP1_MODELS"
TOGGLE = "CurveSpeedController"
TOGGLE_CACHE_S = 1.0
ENVELOPE_LIMIT_MARGIN = 0.1    # m/s, envelope target this far below v_ego = the curve is limiting
DISPLAY_BRAKE_ACCEL = -0.05     # m/s^2, plan output below this = braking
DISPLAY_SLOWING_ACCEL = -0.15   # m/s^2, aEgo below this = the car is decelerating
DISPLAY_ONSET_S = 0.15          # s, the display must ask to turn on this long (3 ticks at 20 Hz) before the HUD / IC digit shows it
WAY_HOP_CONFIRM_S = 2.0         # s, a new way mapd has not confirmed (waySelectionType != current) is accepted after this
WAY_HOP_DROP_RATIO = 0.75       # a curve speed below this fraction of the held one is a sharp drop (a tighter curve)
WAY_HOP_DOWNGRADE_OFFSET_M = 6.0  # m, dW above this on an arterial->local hop requires confirmation even on current
MAX_WAY_OFFSET_M = 15.0         # m, distanceFromWayCenter above this clears the map path immediately
ARTERIAL_HIGHWAY_CLASSES = frozenset({
  "motorway", "motorwayLink", "trunk", "trunkLink",
  "primary", "primaryLink", "secondary", "secondaryLink",
  "tertiary", "tertiaryLink",
})
LOCAL_HIGHWAY_CLASSES = frozenset({"unclassified", "residential", "livingStreet", "service"})
MAP_TOGGLE = "CSCMapCurvature"
MAX_LOG_MAP_POINTS = 24
MAP_PATH_LOG_DECIMATION = 4   # emit cscMapPath every 4th 20 Hz tick (5 Hz in rlog); differs from bogpilotPlan's qlog decimation of 5


def _downsample_map_path(points, limit: int = MAX_LOG_MAP_POINTS):
  """Compact [(distance, curvature)] for rlog recording (<= limit points, preserving endpoints and peak |curvature|)."""
  clean = [(float(d), float(k)) for d, k in (points or ()) if math.isfinite(d) and math.isfinite(k)]
  n = len(clean)
  if n <= limit:
    return clean
  if limit <= 2:
    return [clean[0], clean[-1]][:limit]
  peak = max(range(n), key=lambda i: abs(clean[i][1]))
  idxs = {0, n - 1, peak}
  step = (n - 1) / float(limit - 1)
  for j in range(1, limit - 1):
    if len(idxs) >= limit:
      break
    idxs.add(int(round(j * step)))
  return [clean[i] for i in sorted(idxs)[:limit]]
# Disable in Experimental Mode (Gas / Brake, default OFF): a BogPilot file toggle under /data/params_bogpilot, not a
# Params key, so the committed params library needs no rebuild. ON: Curve Speed Control is skipped while the resolved
# Experimental Mode (manual, or Conditional Experimental Mode) is active.
EXP_DISABLE_TOGGLE = "CSCDisableExperimentalMode"


def _service_ok(sm, name) -> bool:
  """alive and valid on a real SubMaster (or a test double with the same dicts). A plain dict fails closed."""
  try:
    return bool(sm.alive[name]) and bool(sm.valid[name])
  except (AttributeError, KeyError, TypeError):
    return False


def _finite_list(values, n):
  try:
    out = [float(v) for v in values]
  except (TypeError, ValueError):
    return None
  if len(out) != n or not all(math.isfinite(v) for v in out):
    return None
  return out


def model_path(model):
  """(t, x, v, yaw_rate, yaw_t) lists of IDX_N finite values from modelV2, or None."""
  n = ModelConstants.IDX_N
  try:
    x = _finite_list(model.position.x, n)
    v = _finite_list(model.velocity.x, n)
    yaw = _finite_list(model.orientationRate.z, n)
    yaw_t = _finite_list(model.orientationRate.t, n)
  except AttributeError:
    return None
  if x is None or v is None or yaw is None or yaw_t is None:
    return None
  return list(ModelConstants.T_IDXS[:n]), x, v, yaw, yaw_t


class MapWayHopGuard:
  """Keeps a transient mapd way hop from feeding the path of a wrong road to the curve planner.

  At a junction mapd can briefly match an intersecting way (waySelectionType possible / extended / predicted), so the
  mapdExtendedOut path is then that other road. While mapd is on a different way that it has not confirmed
  (waySelectionType != current and wayId != the last confirmed way) the last accepted path is held and keeps counting
  down with the distance driven, for up to WAY_HOP_CONFIRM_S. The newest path is adopted as soon as mapd confirms a way
  (current), when mapd is on the confirmed way, or when the unconfirmed way has lasted WAY_HOP_CONFIRM_S. With no
  confirmed way yet (startup, or mapdOut without way fields) every path passes through."""

  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self.confirmed_way = None
    self.confirmed_hw = ""
    self.confirmed_fwd: bool | None = None
    self.hopping = False
    self.hop_s = 0.0
    self.seen_seq = 0

  def update(self, tracker, way_id, selection, dt: float, now: float,
             way_center_distance: float = 0.0, highway_class: str = "", is_forward: bool | None = None) -> None:
    selection = str(selection or "")
    hw = str(highway_class or "")
    try:
      way_id = int(way_id)
    except (TypeError, ValueError):
      way_id = 0
    try:
      d_w = float(way_center_distance)
      d_w = d_w if math.isfinite(d_w) else 0.0
    except (TypeError, ValueError):
      d_w = 0.0
    dt = dt if isinstance(dt, (int, float)) and math.isfinite(dt) and dt > 0.0 else 0.0
    new = tracker.candidate_seq != self.seen_seq
    self.seen_seq = tracker.candidate_seq
    bad_way = (selection == "fail"
               or (way_id == 0 and selection != "")
               or d_w > MAX_WAY_OFFSET_M)
    if not tracker.gate_ok or bad_way:
      self.hopping = False
      self.hop_s = 0.0
      tracker.clear()
      return
    same_or_untracked = (selection == "" or way_id == 0 or self.confirmed_way is None or way_id == self.confirmed_way)
    is_downgrade = (self.confirmed_hw in ARTERIAL_HIGHWAY_CLASSES and hw in LOCAL_HIGHWAY_CLASSES)
    fwd_flip = (self.confirmed_fwd is not None and is_forward is not None and bool(is_forward) != self.confirmed_fwd)
    suspicious_current = (
      selection == "current" and not same_or_untracked
      and is_downgrade and (d_w > WAY_HOP_DOWNGRADE_OFFSET_M or fwd_flip)
    )
    if same_or_untracked or (selection == "current" and not suspicious_current):
      if selection == "current" and way_id != 0:
        self.confirmed_way = way_id
        if hw:
          self.confirmed_hw = hw
        if is_forward is not None:
          self.confirmed_fwd = bool(is_forward)
      elif self.confirmed_way is None and selection not in ("", "current") and way_id != 0:
        pass
      self.hopping = False
      self.hop_s = 0.0
      if new:
        tracker.accept(now)   # after a hold, wait for the next 1 Hz path sample (it is from the confirmed road)
      return
    # different, unconfirmed way (or suspicious arterial->local hop)
    if not self.hopping:
      self.hopping = True
      self.hop_s = 0.0
    else:
      self.hop_s += dt
    if self.hop_s >= WAY_HOP_CONFIRM_S:
      self.hopping = False
      self.hop_s = 0.0
      self.confirmed_way = way_id
      if hw:
        self.confirmed_hw = hw
      if is_forward is not None:
        self.confirmed_fwd = bool(is_forward)
      tracker.accept(now)
    # else hold the accepted path (its countdown continues in tracker.ahead)


class Ap1CurveSpeed:
  def __init__(self, CP, dt: float = DT_MDL, store=None, pedal_ok: bool | None = None):
    self.available = csc_supported(CP, pedal_ok)
    self.preap = self.available and is_preap(CP)
    self.dt = dt
    self.default_delay = float(getattr(CP, "longitudinalActuatorDelay", DEFAULT_ACTION_DELAY) or DEFAULT_ACTION_DELAY)
    self.planner = curve_speed_planner_for(CP, pedal_ok=True if self.preap else None) if self.available else None
    if self.available and store is None:
      from openpilot.common.bogpilot_store import ParamStore
      store = ParamStore(cache_ttl=TOGGLE_CACHE_S)
    self.store = store if self.available else None
    self.csc = CurveSpeedController(self.store, TESLA_CSC_MAX_LAT_ACCEL) if self.available else None
    self.tracking_lead = TrackingLead(dt)
    self.curvature_filter = RoadCurvatureFilter()   # HUD roadCurvature + learning sample only
    self.detector = CurveDetector()                 # HUD cscControllingSpeed only
    self.clock = ModelClock(dt)   # elapsed model time between updates (asynchronous publication)

    self.enabled_toggle = False
    self.valid = False            # bogpilotPlan.cscActive: CSC is available, on and has fresh inputs
    self.controlling = False      # bogpilotPlan.cscControllingSpeed
    self.training = False         # bogpilotPlan.cscTraining
    self.target = 0.0             # bogpilotPlan.cscSpeed (m/s): lowest curve speed ahead while controlling
    self.road_curvature = 0.0     # bogpilotPlan.roadCurvature (1/m)
    self.v_cruise_out = 0.0       # bogpilotPlan.vCruise (m/s): display set speed (cruise, or the curve speed while controlling)
    self.a_curve = 0.0            # curve request (<= 0, m/s^2), the planner candidate
    self.curve_ahead = False        # a curve slower than the set speed is in the envelope (positive accel rises gently)
    self._rising = False            # the rise limit is still catching up after the curve left the envelope
    self._dt_s = dt
    self.map_cap = 0.0            # Map Curve Speed point speed used this tick (m/s), 0 = none
    self.map_scale = curve_target_speed_scale()   # Increase Curve Target Speed (the end-of-blend lift), re-read every TOGGLE_CACHE_S
    self._map_scale_next = -1.0
    self._map_scale_seen = None
    self._map_scale_seen_init = False
    self._dir_sign = 0            # HUD turn direction latch: committed sign of roadCurvature (left < 0)
    self._dir_opp_s = 0.0         # s the opposite governing direction has dominated
    self._map_tick = None         # mapd_v2.SharedTick, created on first use with the toggle on
    self._way_guard = MapWayHopGuard()   # holds the last accepted map path while mapd is on an unconfirmed other way
    self.map_points = []          # map path points ahead this tick
    self.map_expected = False     # bogpilotPlan.cscMapExpected: CSC + Map Curve Speed enabled on a CSC-supported car
    self.map_ready = False        # bogpilotPlan.cscMapReady: live, accepted mapd v2 path reaching CurveSpeedPlanner
    self._map_log_div = 0         # tick divider for 5 Hz cscMapPath emission in rlog
    self.a_ego_last = 0.0
    self._parked = None           # last carState gear was Park (the learned curve data is flushed on the edge into Park)
    self._exp_disable = False     # Disable in Experimental Mode, re-read at most every TOGGLE_CACHE_S
    self._exp_disable_next = -1.0
    self.skipped_experimental = False  # this tick: CSC skipped by Disable in Experimental Mode
    self.v_envelope_target = math.inf  # cruise target from the approach-speed envelope (m/s), inf = none
    self.envelope_limiting = False    # the envelope target is below the car speed (the curve is slowing the car)
    self.control_active = False       # CSC is allowed to control speed this tick
    self.plan_a_target = 0.0          # last planner output accel (m/s^2), set by LongitudinalPlanner before publishing
    self._display_showing = False     # resolve_display() showed the curve speed on the previous tick (not the provisional self.controlling)
    self._display_onset_s = 0.0       # s the display onset condition has held while not showing

  @property
  def a_brake(self) -> float:
    """Former name of the curve request, kept for readers and logs."""
    return self.a_curve

  def _map_on(self) -> bool:
    try:
      return bool(self.store.toggle_bool(MAP_TOGGLE))   # mapd v2 is the only map engine (no Use mapd v2 toggle)
    except Exception:
      return False

  def _map_reader(self):
    if self._map_tick is None:
      from openpilot.system.bogpilot.osm.mapd_v2 import SharedTick
      self._map_tick = SharedTick()
    from openpilot.system.bogpilot.osm.mapd_v2 import SharedTick, shared_reader
    d = self._map_tick.get()
    r = getattr(self._map_tick, "reader", None)
    if r is None and isinstance(self._map_tick, SharedTick):
      r = shared_reader()
    if r is None:
      raise RuntimeError("no map reader")
    return d, r

  def _map_path(self, v_ego, dt_s) -> list:
    """[(distance m, curvature 1/m)] ahead from mapdExtendedOut.path, counted down with the distance driven.
    Map Curve Speed off, stale mapdOut / GPS, no tile, or any problem: [] (vision only)."""
    self.map_points = []
    self.map_expected = bool(self.available and self.enabled_toggle and self._map_on())
    if not self.map_expected:
      self._way_guard.reset()
      self.map_ready = False
      return []
    try:
      d, reader = self._map_reader()
      tracker = reader.path
      now = reader._mono()
      self._way_guard.update(
        tracker,
        getattr(d, "way_id", 0),
        getattr(d, "way_selection", ""),
        dt_s,
        now,
        way_center_distance=getattr(d, "way_center_distance", 0.0),
        highway_class=getattr(d, "highway_class", ""),
        is_forward=getattr(d, "is_forward", None),
      )
      self.map_points = tracker.ahead(v_ego, dt_s, now)
      self.map_ready = bool(tracker.have)
    except Exception:
      self.map_points = []
      self.map_ready = False
    return self.map_points

  def _toggle_on(self) -> bool:
    try:
      return bool(self.store.toggle_bool(TOGGLE))
    except Exception:
      return False

  def _exp_disable_on(self) -> bool:
    """Disable in Experimental Mode (file toggle, default OFF). Read from the file store directly: a missing, empty or
    unreadable file is OFF, today's behaviour. Cached for TOGGLE_CACHE_S like the other CSC toggles."""
    now = time.monotonic()
    if now >= self._exp_disable_next:
      self._exp_disable_next = now + TOGGLE_CACHE_S
      try:
        # Same file and read rules as bogpilot_toggles.read_toggle, but resolved per read so a changed
        # BOGPILOT_PARAMS_DIR (tests) is honoured.
        from openpilot.common.bogpilot_store import read_text
        text = read_text(EXP_DISABLE_TOGGLE)
        self._exp_disable = text is not None and text.strip().lower() in ("1", "true", "on")
      except Exception:
        self._exp_disable = False
    return self._exp_disable

  def _release(self, reset_state: bool, dt_s: float) -> None:
    if self.planner is None:
      self.a_curve = 0.0
    elif reset_state:
      self.planner.reset()
      self.a_curve = 0.0
    else:
      # No new braking without fresh inputs: the request only releases (release jerk) to 0.
      self.a_curve = self.planner.update(0.0, dt_s, 0.0, active=False)
    self.curve_ahead = False
    if reset_state:
      self._rising = False
    self.map_cap = 0.0
    self._display_showing = False
    self._display_onset_s = 0.0

  def _inactive(self, v_cruise, reset_state, dt_s=None):
    self.curvature_filter.reset()
    self.detector.reset()
    if self.csc is not None:
      if self.csc.training_timer > 0:
        self.csc.log_data(0.0, False, False, False, False, 0.0, 0.0)  # ends (and saves) a training segment
      self.csc.enable_training = False
    self.valid = False
    self.controlling = False
    self.training = False
    self.target = v_cruise
    self.road_curvature = 0.0
    self.v_cruise_out = v_cruise
    self.v_envelope_target = math.inf
    self.envelope_limiting = False
    self.control_active = False
    self._release(reset_state, self.dt if dt_s is None else dt_s)
    return v_cruise

  def cap_cruise_accel(self, a_cruise: float, a_prev: float | None = None) -> float:
    """Rise limit on positive cruise accel for a curve ahead. Braking is never touched.

    Rise limit: while a curve slower than the set speed is in the envelope, positive accel may only rise above the
      previous plan output (a_prev, from 0 when it was braking) at CurveReleaseJerk. Without it a candidate switch in a
      curve (Experimental mode off, a lead MPC plan giving way to cruise) steps the plan from a gentle e2e / lead accel
      straight to a saturated cruise accel. Once the curve leaves the envelope the limit keeps ramping until it has
      caught up, so the exit is a jerk limited ramp, never a step and never a hold.
    Any speed the cap lets through is braked by the curve request."""
    out = a_cruise
    if a_cruise > 0.0:
      limit = math.inf
      try:
        prev = float(a_prev) if a_prev is not None else math.nan
      except (TypeError, ValueError):
        prev = math.nan
      if (self.curve_ahead or self._rising) and math.isfinite(prev):
        limit = min(limit, max(prev, 0.0) + RELEASE_JERK * self._dt_s)
      out = min(a_cruise, limit)
    self._rising = bool(a_cruise > 0.0 and out < a_cruise - 1e-9 and (self.curve_ahead or self._rising))
    return out

  def _flush_on_park(self, sm) -> None:
    """plannerd stops at offroad, so unsaved curve samples are also saved on the edge into Park."""
    if self.csc is None:
      return
    try:
      from opendbc.car.structs import car
      parked = bool(sm['carState'].gearShifter == car.CarState.GearShifter.park)
    except Exception:
      return
    if parked and self._parked is False:
      self.csc.flush()
    self._parked = bool(parked)

  def _live_map_scale(self) -> float:
    """Increase Curve Target Speed, re-read from the Tesla Tuning file store at most every TOGGLE_CACHE_S, so a change
    applies within a second while driving (it used to be read once at start)."""
    now = time.monotonic()
    if now >= self._map_scale_next:
      self._map_scale_next = now + TOGGLE_CACHE_S
      try:
        from opendbc.car.tesla_ap1 import tesla_tuning
        tesla_tuning.reload()
        raw = tesla_tuning.stored("CurveTargetSpeedIncrease")
        if not self._map_scale_seen_init:
          self._map_scale_seen = raw
          self._map_scale_seen_init = True
        elif raw != self._map_scale_seen:
          self._map_scale_seen = raw
          self.map_scale = curve_target_speed_scale(0.0 if raw is None else raw)
      except Exception:
        pass
    return self.map_scale

  def _latch_direction(self, k_gov: float, controlling: bool, dt_s: float) -> float:
    """HUD roadCurvature with a turn-direction latch while CSC controls speed.

    Far from a map curve the camera still sees a straight road, so the vision sign is noise around zero and the icon
    flipped back and forth. While controlling, the committed sign is held unless the governing envelope point (map sign
    when the map governs, vision sign when vision governs) has the opposite sign with |k| >= DIR_MIN_CURVATURE for
    DIR_HOLD_S (an S-curve then switches once). Not controlling: follow the input.
    """
    k = float(k_gov) if math.isfinite(k_gov) else 0.0
    sign = 0 if k == 0.0 else (1 if k > 0.0 else -1)
    if not controlling:
      self._dir_sign = sign
      self._dir_opp_s = 0.0
      return k
    if self._dir_sign == 0:
      self._dir_sign = sign
      self._dir_opp_s = 0.0
    elif sign != 0 and sign != self._dir_sign and abs(k) >= DIR_MIN_CURVATURE:
      self._dir_opp_s += max(dt_s, 0.0)
      if self._dir_opp_s >= DIR_HOLD_S:
        self._dir_sign = sign
        self._dir_opp_s = 0.0
    else:
      self._dir_opp_s = 0.0
    if self._dir_sign == 0:
      return k
    # magnitude stays the vision magnitude (0 stays 0: hud limiting / detection unchanged), only the sign is latched
    return math.copysign(abs(k), self._dir_sign)

  def update(self, sm, v_ego, v_cruise, reset_state, action_delay=None, experimental: bool = False, pitch: float = 0.0) -> float:
    """Returns the cruise speed for the cruise candidate: always v_cruise (curves no longer lower it).

    experimental: the planner's resolved Experimental Mode (manual Experimental Mode or Conditional Experimental Mode).
    With Disable in Experimental Mode on and Curve Speed Control on, CSC is skipped while it is True, exactly as when Curve Speed Control is off
    (_inactive: the curve request releases at the release jerk, the cruise accel cap is lifted, cscActive goes False).
    Leaving Experimental Mode hands back to the normal CSC path, whose onset jerk brings the curve braking in."""
    self.skipped_experimental = False
    if not self.available:
      return self._inactive(v_cruise, reset_state)
    # Follow what the switch shows: while Curve Speed Control is off the Gas / Brake row shows Disable in
    # Experimental Mode OFF and disabled, but keeps its saved value. A saved ON must not skip CSC then, so the
    # planner never pins the arbiter comfort state while CSC is off (leaving Experimental Mode stays as before).
    self._flush_on_park(sm)
    dt_s = self.clock.step(sm)
    self._dt_s = self.dt if dt_s is None else dt_s
    self.enabled_toggle = self._toggle_on()
    self._map_path(v_ego, self._dt_s)   # advance the map path countdown every tick (engaged or not)
    if experimental and self.enabled_toggle and self._exp_disable_on():
      self.skipped_experimental = True
      self.map_expected = False
      self.map_ready = False
      return self._inactive(v_cruise, reset_state, dt_s)
    path = model_path(sm['modelV2']) if _service_ok(sm, 'modelV2') else None
    fresh = path is not None and _service_ok(sm, 'carState') and math.isfinite(v_ego) and math.isfinite(v_cruise)
    if not self.enabled_toggle or not fresh:
      return self._inactive(v_cruise, reset_state, dt_s)

    t, x, v, yaw, yaw_t = path
    CS = sm['carState']
    # Pre-AP: no live pedal on its latched bus = inactive (fail closed). Outside FULL (steering only) never brake.
    active, speed_control_ok = csc_gate(self.preap, CS)
    if not active:
      self.map_expected = False
      self.map_ready = False
      return self._inactive(v_cruise, reset_state, dt_s)
    # The model may continue a lane change after the stalk signal is released.
    try:
      lane_change = sm["modelV2"].meta.laneChangeState != log.LaneChangeState.off
    except AttributeError:
      return self._inactive(v_cruise, reset_state, dt_s)
    blinker = bool(CS.leftBlinker or CS.rightBlinker or lane_change)
    v_ego = max(float(v_ego), 0.0)
    try:
      a_ego = float(CS.aEgo)
    except (AttributeError, TypeError, ValueError):
      a_ego = 0.0
    a_ego = a_ego if math.isfinite(a_ego) else 0.0
    self.a_ego_last = a_ego

    lat = self.csc.effective_lateral_acceleration()   # min(learned, CurveMaxLatAccel): the one cornering limit

    # HUD and learning only (the braking below never reads these).
    self.road_curvature, _ = self.curvature_filter.update(yaw, v, yaw_t, dt_s)
    hud_limiting = (math.isfinite(self.road_curvature) and self.road_curvature != 0.0 and
                    (lat / abs(self.road_curvature)) ** 0.5 < v_ego)
    detected = self.detector.update(self.road_curvature, v_ego, blinker, hud_limiting, dt_s)

    lead = sm['radarState'].leadOne
    tracking_lead = self.tracking_lead.update(bool(lead.present), float(lead.dRel), float(lead.vRel), x[-1], bool(CS.standstill))

    enabled = bool(sm['selfdriveState'].enabled)
    try:
      meas_curv = float(sm['controlsState'].curvature)
    except (KeyError, AttributeError, TypeError):
      meas_curv = float('nan')
    lateral_acceleration = v_ego ** 2 * meas_curv if math.isfinite(meas_curv) else float('nan')
    driving_in_curve = math.isfinite(lateral_acceleration) and abs(lateral_acceleration) >= MINIMUM_LATERAL_ACCELERATION

    control = speed_control_ok and enabled and (not reset_state) and (v_ego > CRUISING_SPEED) and (not blinker)
    if reset_state:
      self._release(True, dt_s)
    elif not control:
      self._release(False, dt_s)
    else:
      try:
        delay = self.default_delay if action_delay is None else float(action_delay)
      except (TypeError, ValueError):
        delay = self.default_delay
      delay = delay if math.isfinite(delay) else self.default_delay
      map_points = self.map_points
      # Pre-AP brakes by regen alone and the pedal path already clips every request at the Pedal Regen Limit: the curve may
      # ask for what it needs up to that limit, and the no-regen-left alert (preap_regen.py) hands over when regen falls
      # short. AP1 (friction brakes blend in) keeps the CurveMaxDecel floor.
      floor = pedal_curve_floor(PREAP_PEDAL_REGEN_MAX) if self.preap else None
      self.a_curve = self.planner.update(v_ego, dt_s, lat, delay, vision=vision_curve_points(x, v, yaw, yaw_t, lat),
                                         map_points=map_points, active=True, floor=floor,
                                         target_scale=self._live_map_scale() if self._map_on() else 1.0,
                                         pitch=pitch)
      self.map_cap = self.planner.map_speed

    v_limit = self.planner.v_limit if self.planner is not None else math.inf
    self.curve_ahead = bool(control and math.isfinite(v_limit) and v_limit < v_cruise)
    # Provisional display state (the curve speed itself); resolved against the plan output in resolve_display().
    self.controlling = bool(control and (self.a_curve < 0.0 or self.planner.limiting or detected))
    if self.controlling:
      self.target = min(v_limit, v_cruise) if math.isfinite(v_limit) else v_cruise
      # IC set digit follows the curve speed (display only), except right after a stalk tap: then it shows the stored set
      # (set_flash, SET_FLASH_S) so the tap is never invisible.
      self.v_cruise_out = v_cruise if bool(getattr(self, "show_set", False)) else min(self.target, v_cruise)
    else:
      self.csc.log_data(v_ego, tracking_lead, bool(sm['carControl'].longActive), driving_in_curve, blinker,
                        lateral_acceleration, self.road_curvature)
      if not (enabled and not reset_state):
        self.detector.reset()   # not engaged / state reset: the next curve is a fresh activation
      self.target = v_cruise
      self.v_cruise_out = v_cruise
    self.training = bool(self.csc.enable_training)
    self.valid = True
    # Cruise speed loop: track min(set speed, approach-speed envelope). The driver's stored set speed is not changed.
    self.control_active = bool(control)
    vt = self.planner.v_target if (self.planner is not None and control) else math.inf
    self.v_envelope_target = vt
    self.envelope_limiting = bool(control and math.isfinite(vt) and vt < v_ego - ENVELOPE_LIMIT_MARGIN)
    if control and math.isfinite(vt) and vt < v_cruise:
      return max(vt, 0.0)
    return v_cruise

  def resolve_display(self, a_target: float, v_cruise: float, v_ego: float) -> None:
    """Display / IC set digit (bogpilotPlan.vCruise -> vCruiseCluster -> hudControl.setSpeed -> 0x389 DAS_accSpeedLimit).

    Shown only while the envelope target is below the set speed AND the curve is actually slowing the car: the plan is
    braking (a_target < 0) or the car is already decelerating. While the plan is not braking the digit stays at the set
    speed, so 0x389 (which the AP1 drive inverter enforces as an upper accel ceiling) is never lowered to a far curve
    speed while the car should still be able to accelerate or hold speed. The shown value is the envelope target the
    cruise loop tracks, never below the curve speed."""
    self.plan_a_target = a_target
    self.v_set_display = v_cruise   # the display set speed without the CSC curve drop (published as bogpilotPlan.vCruiseNoCsc)
    vt = self.v_envelope_target
    braking = a_target < DISPLAY_BRAKE_ACCEL
    slowing = braking or self.a_ego_last < DISPLAY_SLOWING_ACCEL
    eligible = bool(self.control_active and math.isfinite(vt) and vt < v_cruise - 0.05 and vt < v_ego + 0.1
                    and not bool(getattr(self, "show_set", False)))
    # Display only. Turning on needs the plan itself to brake (a_target), held for DISPLAY_ONSET_S, so a 1-2 tick wiggle
    # of v_ego or aEgo at the approach-envelope edge no longer blinks the HUD icon / IC digit. Once showing, the previous
    # condition (plan braking or car decelerating) keeps it on. Turning off is immediate on the first tick it no longer holds.
    if self._display_showing:
      show = eligible and slowing
      self._display_onset_s = 0.0
    elif eligible and braking:
      dt = self._dt_s if math.isfinite(self._dt_s) and self._dt_s > 0.0 else self.dt
      self._display_onset_s += max(dt, 0.0) if math.isfinite(dt) else 0.0
      show = self._display_onset_s >= DISPLAY_ONSET_S - 1e-9
    else:
      self._display_onset_s = 0.0
      show = False
    self._display_showing = show
    if show:
      self.controlling = True
      v_limit = self.planner.v_limit if self.planner is not None else math.inf
      self.target = min(max(vt, v_limit if math.isfinite(v_limit) else 0.0), v_cruise)
      self.v_cruise_out = self.target
    else:
      self.controlling = False
      self.target = v_cruise
      self.v_cruise_out = v_cruise

  def fill(self, plan) -> None:
    """bogpilotPlan CSC fields (m/s, 1/m). cscActive is the CSC-specific validity (CSC available, on, fresh inputs).
    The message valid bit also covers speed limit control, CEM and force stop, so readers must use cscActive."""
    plan.cscActive = bool(self.valid)
    plan.cscControllingSpeed = bool(self.controlling)
    plan.cscSpeed = float(self.target) if math.isfinite(self.target) else 0.0
    plan.cscTraining = bool(self.training)
    k_hud = float(self.road_curvature) if math.isfinite(self.road_curvature) else 0.0
    if self.planner is not None:
      # Direction from the governing envelope point (map sign when the map governs, vision sign when vision governs).
      k_gov = float(getattr(self.planner, "envelope_curvature", 0.0) or 0.0)
      k_gov = k_gov if math.isfinite(k_gov) else 0.0
      controlling = bool(self.controlling)
      if controlling and k_gov != 0.0:
        k_in = k_gov
      else:
        k_in = k_hud
      k_latched = self._latch_direction(k_in, controlling, self._dt_s)
      if controlling and k_latched != 0.0:
        # keep a signed value so the icon direction is defined even when the vision magnitude is ~0 (far map approach)
        k_hud = math.copysign(max(abs(k_hud), abs(k_gov), DIR_MIN_CURVATURE), k_latched)
      elif not controlling:
        k_hud = k_latched
    plan.roadCurvature = float(k_hud) if math.isfinite(k_hud) else 0.0
    plan.vCruise = float(self.v_cruise_out) if math.isfinite(self.v_cruise_out) else 0.0
    # The same display set without the CSC curve drop (CSC on IC off shows this on the Tesla IC digit only). v_set_display is
    # the set speed resolve_display falls back to; before the first planner tick it is unset, then vCruise is used.
    no_csc = float(getattr(self, "v_set_display", 0.0) or 0.0)
    plan.vCruiseNoCsc = no_csc if math.isfinite(no_csc) and no_csc > 0.0 else float(plan.vCruise)
    plan.trackingLead = bool(self.tracking_lead.tracking)
    md = self.planner.map_distance if self.planner is not None else None
    plan.cscMapDistance = float(md) if md is not None and math.isfinite(md) else 0.0
    ms_ = self.planner.map_speed if self.planner is not None else 0.0
    plan.cscMapSpeed = float(ms_) if math.isfinite(ms_) else 0.0
    plan.cscMapExpected = bool(self.map_expected)
    plan.cscMapReady = bool(self.map_expected and self.map_ready)
    if self.map_expected and self.map_ready:
      emit = (self._map_log_div == 0)
      self._map_log_div = (self._map_log_div + 1) % MAP_PATH_LOG_DECIMATION
      pts = _downsample_map_path(self.map_points, MAX_LOG_MAP_POINTS) if emit else ()
    else:
      self._map_log_div = 0
      pts = ()
    if pts:
      out = plan.init("cscMapPath", len(pts))
      for i, (dist, curv) in enumerate(pts):
        out[i].distance = float(dist)
        out[i].curvature = float(curv)
