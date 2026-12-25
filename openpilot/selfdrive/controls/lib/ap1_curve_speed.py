"""AP1 / Pre-AP curve speed control for the 0.11.2 C3X planner (regular and Experimental mode alike).

Wires the curve speed planner (curve_speed_planner.py: one fused vision + map envelope, one braking stage, one shaping)
into LongitudinalPlanner, keeps BogPilot's CSC learning (bogpilot_csc.py) and fills the bogpilotPlan CSC fields the
cluster's CSC MAX slot and the IC set digit read.

Authority (can only slow the car down, only for curves):
  * the curve request a_curve (<= 0, CurveMaxDecel floor, on Pre-AP the Pedal Regen Limit, jerk limited) is one more min() candidate in CurveArbiter;
    the lead MPC, cruise and Experimental (e2e) candidates are untouched, so lead following is never weakened
  * the cruise speed is not lowered for curves; cap_cruise_accel() only limits POSITIVE cruise accel to the planner's
    cruise_ceiling while a curve is ahead, so cruise never accelerates against the curve braking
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
shipped 10 %) is applied once at the end of the vision + map blend. With the blend off it is raised by that percentage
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
from openpilot.selfdrive.controls.lib.curve_speed_planner import (DEFAULT_ACTION_DELAY, ONSET_JERK, RELEASE_JERK,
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
WAY_HOP_CONFIRM_S = 2.0         # s, a new way mapd has not confirmed (waySelectionType != current) is accepted after this
WAY_HOP_DROP_RATIO = 0.75       # a curve speed below this fraction of the held one is a sharp drop (a tighter curve)
MAP_TOGGLE = "CSCMapCurvature"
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
  """Keeps a transient mapd way hop from feeding a wrong, slower map curve speed to the curve planner.

  At a junction mapd can briefly match an intersecting way (waySelectionType possible / extended / predicted) and report
  that way's curve speed, then snap back. Such a slower value, taken as a new curve and then "passed" on the snap-back,
  made the planner brake hard far before the real curve.

  The guard remembers the last way mapd confirmed (waySelectionType == current) and the curve speed accepted on it.
  While mapd is on a different way that it has not confirmed, a curve speed that drops sharply below the accepted one
  (below WAY_HOP_DROP_RATIO of it, and above 0) is held back and the accepted speed is used instead. The new value is
  accepted as soon as mapd confirms a way (current), when mapd is back on the confirmed way with a speed that is not
  such a drop, or when the unconfirmed way has lasted WAY_HOP_CONFIRM_S (a real turn mapd never marks current is not
  held longer than that). A drop to 0 (no curve) is never held, so a curve that clears still releases. With no confirmed
  way yet (startup, or mapdOut without way fields) nothing is held. Values that are not sharp drops pass unchanged."""

  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self.confirmed_way = None    # last wayId with waySelectionType == current
    self.accepted = 0.0          # curve speed accepted on it (m/s)
    self.hopping = False         # on a different, unconfirmed way
    self.hop_s = 0.0             # s since that hop began
    self.held = 0.0              # accepted speed when the hop began (m/s)
    self.out = 0.0               # last output (m/s)

  def _sharp_drop(self, speed: float) -> bool:
    return speed > 0.0 and self.held > 0.0 and speed < WAY_HOP_DROP_RATIO * self.held

  def update(self, speed: float, way_id, selection, dt: float) -> float:
    try:
      speed = float(speed)
    except (TypeError, ValueError):
      speed = 0.0
    speed = speed if math.isfinite(speed) and speed > 0.0 else 0.0
    selection = str(selection or "")
    try:
      way_id = int(way_id)
    except (TypeError, ValueError):
      way_id = 0
    dt = dt if isinstance(dt, (int, float)) and math.isfinite(dt) and dt > 0.0 else 0.0
    if selection == "" or way_id == 0:
      # No way information: pass through and forget the hop (never hold on unknown data).
      self.hopping = False
      self.out = speed
      return speed
    if selection == "current":
      self.confirmed_way = way_id
      self.accepted = speed
      self.hopping = False
      self.hop_s = 0.0
      self.out = speed
      return speed
    if self.confirmed_way is None:
      self.accepted = speed
      self.out = speed
      return speed
    if way_id == self.confirmed_way:
      # Back on the confirmed way (still possible / extended): a sharp drop left over from the hop stays held until
      # mapd confirms the way again or the hop times out; anything else is accepted.
      if self.hopping and self._sharp_drop(speed):
        self.hop_s += dt
        if self.hop_s < WAY_HOP_CONFIRM_S:
          self.out = self.held
          return self.held
      self.hopping = False
      self.hop_s = 0.0
      self.accepted = speed
      self.out = speed
      return speed
    if not self.hopping:
      self.hopping = True
      self.hop_s = 0.0
      self.held = self.accepted
    else:
      self.hop_s += dt
    if self.hop_s >= WAY_HOP_CONFIRM_S:
      # Sustained on the new way without confirmation: adopt it so a real turn is not held on stale data.
      self.hopping = False
      self.confirmed_way = way_id
      self.accepted = speed
      self.out = speed
      return speed
    if self._sharp_drop(speed):
      self.out = self.held
      return self.held
    self.out = speed
    return speed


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
    self.cruise_ceiling = math.inf  # m/s^2, cap on positive cruise accel while controlling
    self._cap_prev = 0.0            # last cruise accel handed back (the cap eases accel off, never steps it down)
    self.curve_ahead = False        # a curve slower than the set speed is in the envelope (positive accel rises gently)
    self._rising = False            # the rise limit is still catching up after the curve left the envelope
    self._dt_s = dt
    self.map_cap = 0.0            # Map Curve Speed point speed used this tick (m/s), 0 = none
    self.map_scale = curve_target_speed_scale()   # Increase Curve Target Speed, read at start (the end-of-blend lift)
    self._map_tick = None         # mapd_v2.SharedTick, created on first use with the toggle on
    self._way_guard = MapWayHopGuard()   # holds a sharp map curve speed drop while mapd is on an unconfirmed other way
    self._way_guard_step = True   # the guard advances once per update() (mapd is read twice per tick)
    self._way_guard_out = 0.0
    self._parked = None           # last carState gear was Park (the learned curve data is flushed on the edge into Park)
    self._exp_disable = False     # Disable in Experimental Mode, re-read at most every TOGGLE_CACHE_S
    self._exp_disable_next = -1.0
    self.skipped_experimental = False  # this tick: CSC skipped by Disable in Experimental Mode

  @property
  def a_brake(self) -> float:
    """Former name of the curve request, kept for readers and logs."""
    return self.a_curve

  def _map_on(self) -> bool:
    try:
      return bool(self.store.toggle_bool(MAP_TOGGLE))   # mapd v2 is the only map engine (no Use mapd v2 toggle)
    except Exception:
      return False

  def _map_curve_speed(self) -> float:
    try:
      if self._map_tick is None:
        from openpilot.system.bogpilot.osm.mapd_v2 import SharedTick
        self._map_tick = SharedTick()
      d = self._map_tick.get()
      raw = float(d.curve_speed) if d.fresh else 0.0
    except Exception:
      return 0.0
    try:
      if self._way_guard_step:
        self._way_guard_step = False
        if d.fresh:
          self._way_guard_out = self._way_guard.update(raw, getattr(d, "way_id", 0), getattr(d, "way_selection", ""),
                                                       self._dt_s)
        else:
          self._way_guard_out = raw   # stale mapdOut: no curve, and the guard keeps its way state
      return self._way_guard_out if d.fresh else raw
    except Exception:
      return raw

  def _map_point(self, allowed: bool, lat: float) -> tuple[float, float]:
    """(rescaled and raised map curve speed, mapd's own value); (0, 0) = none. Any problem = none."""
    if not allowed or not self._map_on():
      if self.planner is not None:
        self.planner.map_point.reset()   # Map Curve Speed off: no point is kept through a gap
      return 0.0, 0.0
    try:
      from openpilot.system.bogpilot.osm.mapd_v2 import map_curve_cap
      raw = self._map_curve_speed()
      cap = map_curve_cap(raw, lat)
      if not _csp.CURVE_BLEND_LIFT:
        cap *= self.map_scale   # blend off: raised after the lateral limit, never before it
      # blend on: the map speed enters the blend unraised; Increase Curve Target Speed is the one lift at the end.
      # Map Curve Speed off: no lift (target_scale 1.0), so camera-only curves stay as before, as the setting is only
      # used while Curve Speed Control and Map Curve Speed are both on.
    except Exception:
      return 0.0, 0.0
    if not (cap > 0.0 and math.isfinite(cap)):
      return 0.0, 0.0
    if not _csp.CURVE_BLEND_LIFT:
      return max(cap, float(CRUISING_SPEED)), raw
    # blend on: pass unfloored cap into the planner so the 5.0 m/s floor is applied after the increase, not lifted above it.
    return cap, raw

  def _observe_map(self, sm, v_ego) -> None:
    """Feed the planner's map memory every tick (engaged or not) so a hard acceleration latch is counted down with the
    distance driven and a dropped value stays dropped across disengages. Map Curve Speed or CSC off: nothing is kept."""
    if self.planner is None:
      return
    if not self.enabled_toggle or not self._map_on():
      self.planner.map_memory.reset()
      return
    try:
      v = float(v_ego)
    except (TypeError, ValueError):
      return
    if not math.isfinite(v):
      return
    try:
      a_ego = float(sm['carState'].aEgo)
    except (AttributeError, KeyError, TypeError, ValueError):
      a_ego = 0.0   # unknown accel is never a hard acceleration latch
    a_ego = a_ego if math.isfinite(a_ego) else 0.0
    try:
      raw = self._map_curve_speed()
    except Exception:
      raw = 0.0
    self.planner.map_memory.observe(raw, v, a_ego, self._dt_s)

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
    self.cruise_ceiling = math.inf
    self.curve_ahead = False
    if reset_state:
      self._rising = False
    self.map_cap = 0.0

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
    self._release(reset_state, self.dt if dt_s is None else dt_s)
    return v_cruise

  def cap_cruise_accel(self, a_cruise: float, a_prev: float | None = None) -> float:
    """Positive cruise accel capped for a curve ahead. Braking is never touched.

    * Kinematic ceiling: no more accel than keeps every curve point reachable (planner cruise_ceiling). When the ceiling
      drops (a curve node comes into view) the cap eases accel off at CurveOnsetJerk instead of stepping it down.
    * Rise limit: while a curve slower than the set speed is in the envelope, positive accel may only rise above the
      previous plan output (a_prev, from 0 when it was braking) at CurveReleaseJerk. Without it a candidate switch in a
      curve (Experimental mode off, a lead MPC plan giving way to cruise) steps the plan from a gentle e2e / lead accel
      straight to a saturated cruise accel. Once the curve leaves the envelope the limit keeps ramping until it has
      caught up, so the exit is a jerk limited ramp, never a step and never a hold.
    Any speed the cap lets through is braked by the curve request."""
    out = a_cruise
    if a_cruise > 0.0:
      limit = math.inf
      if math.isfinite(self.cruise_ceiling) and a_cruise > self.cruise_ceiling:
        limit = max(self.cruise_ceiling, 0.0, self._cap_prev - ONSET_JERK * self._dt_s)
      try:
        prev = float(a_prev) if a_prev is not None else math.nan
      except (TypeError, ValueError):
        prev = math.nan
      if (self.curve_ahead or self._rising) and math.isfinite(prev):
        limit = min(limit, max(prev, 0.0) + RELEASE_JERK * self._dt_s)
      out = min(a_cruise, limit)
    self._rising = bool(a_cruise > 0.0 and out < a_cruise - 1e-9 and (self.curve_ahead or self._rising))
    self._cap_prev = out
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

  def update(self, sm, v_ego, v_cruise, reset_state, action_delay=None, experimental: bool = False) -> float:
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
    self._way_guard_step = True
    self.enabled_toggle = self._toggle_on()
    self._observe_map(sm, v_ego)
    if experimental and self.enabled_toggle and self._exp_disable_on():
      self.skipped_experimental = True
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
      map_speed, map_raw = self._map_point(True, lat)
      self.map_cap = max(map_speed, float(CRUISING_SPEED)) if map_speed > 0.0 else 0.0
      # Pre-AP brakes by regen alone and the pedal path already clips every request at the Pedal Regen Limit: the curve may
      # ask for what it needs up to that limit, and the no-regen-left alert (preap_regen.py) hands over when regen falls
      # short. AP1 (friction brakes blend in) keeps the CurveMaxDecel floor.
      floor = pedal_curve_floor(PREAP_PEDAL_REGEN_MAX) if self.preap else None
      self.a_curve = self.planner.update(v_ego, dt_s, lat, delay, vision=vision_curve_points(x, v, yaw, yaw_t, lat),
                                         map_speed=map_speed, map_speed_raw=map_raw, a_ego=a_ego, active=True, floor=floor,
                                         lat_accel=lateral_acceleration,
                                         target_scale=self.map_scale if self._map_on() else 1.0)
      self.cruise_ceiling = self.planner.cruise_ceiling

    v_limit = self.planner.v_limit if self.planner is not None else math.inf
    self.curve_ahead = bool(control and math.isfinite(v_limit) and v_limit < v_cruise)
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
      if not control:
        self.cruise_ceiling = math.inf
    self.training = bool(self.csc.enable_training)
    self.valid = True
    return v_cruise

  def fill(self, plan) -> None:
    """bogpilotPlan CSC fields (m/s, 1/m). cscActive is the CSC-specific validity (CSC available, on, fresh inputs).
    The message valid bit also covers speed limit control, CEM and force stop, so readers must use cscActive."""
    plan.cscActive = bool(self.valid)
    plan.cscControllingSpeed = bool(self.controlling)
    plan.cscSpeed = float(self.target) if math.isfinite(self.target) else 0.0
    plan.cscTraining = bool(self.training)
    plan.roadCurvature = float(self.road_curvature) if math.isfinite(self.road_curvature) else 0.0
    plan.vCruise = float(self.v_cruise_out) if math.isfinite(self.v_cruise_out) else 0.0
    plan.trackingLead = bool(self.tracking_lead.tracking)
