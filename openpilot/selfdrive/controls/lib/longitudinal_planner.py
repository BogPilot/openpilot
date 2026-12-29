#!/usr/bin/env python3
import math
import numpy as np

import openpilot.cereal.messaging as messaging
from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from opendbc.car.tesla_ap1.throttle_gate import ap1_throttle_gate_for, apply_cut
from openpilot.common.constants import CV
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalMpc, LongitudinalPlanSource  # noqa: F401  (LongitudinalPlanSource: imported from here by tests)
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import T_IDXS as T_IDXS_MPC
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N, get_accel_from_plan, should_stop
from openpilot.selfdrive.controls.lib.stop_hold import StopHold, StopHoldSetting, close_lead
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.controls.lib.ap1_planning import (
  Ap1Planning, AP1_CRUISE_GAIN, AP1_CRUISE_J_SCALE, AP1, AP1_X, AP2_S, AP2_X, PREAP,
)
from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.comfort_regen import ComfortRegen
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import CurveArbiter, ModelClock
try:  # optional Gas/Brake consumers: import/init failure falls back to the stock planner
  from openpilot.selfdrive.controls.lib.phase3_long_accel import LongAccelPort
  from openpilot.selfdrive.controls.lib.phase3_long_stopping import LongStoppingRuntime
except Exception:
  LongAccelPort = LongStoppingRuntime = None
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import get_T_FOLLOW
from openpilot.selfdrive.controls.lib.phase3_following import FollowingPlanner
from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
from openpilot.selfdrive.controls.lib.radar_priority import StoppedGateSettle, UrgentDecelCap, cap_lead_decel
from openpilot.selfdrive.controls.lib.arbitration_record import PlannerRecords, accel_limits_winner, record_arbitration, record_speed_target
from openpilot.selfdrive.controls.lib.speed_targets import SpeedSet, force_decel_zero, is_above_set
from openpilot.selfdrive.controls.lib.arbitration import arbiter_source, build_candidates, build_named, plain_min, stop_requested
from openpilot.selfdrive.controls.lib.accel_limits import (  # noqa: F401  (tables re-exported under their old names)
  A_CRUISE_MAX_BP, A_CRUISE_MAX_VALS, A_CRUISE_MIN, MIN_ALLOW_THROTTLE_SPEED, _A_TOTAL_MAX_BP, _A_TOTAL_MAX_V, cruise_limits,
  cruise_post_caps, get_max_accel,
)

# Stage 2 tables (A_CRUISE_MAX_*, A_CRUISE_MIN, MIN_ALLOW_THROTTLE_SPEED, the turn table) and get_max_accel live in
# accel_limits.py since control-layering step 5; imported above under the same names.
J_CRUISE_VALS = [1.6, 1.2, 0.8, 0.6]
ABOVE_SET_LIFTOFF_JERK = 2.0   # m/s^3, lift-off floor above the set speed while a positive accel is carried (AP1 comfort DAS_jerkMin envelope)
CURVE_TRACKING_JERK = 1.5      # m/s^3, decel ramp floor while tracking the curve approach envelope (matches curve ONSET_JERK)
# Curve entry regen feathering: for the first CURVE_ENTRY_FEATHER_S of a mild curve entry the downward jerk is capped at
# CURVE_ENTRY_JERK so the car eases into regen instead of biting. Only while the cruise candidate is the one slowing the car
# for the curve and the needed decel is mild (> CURVE_ENTRY_MILD_ACCEL). From CURVE_ENTRY_MILD_ACCEL down to
# CURVE_ENTRY_FULL_ACCEL the cap blends linearly back to CURVE_TRACKING_JERK; at or below CURVE_ENTRY_FULL_ACCEL, and whenever
# lead / e2e / stopping asks for braking, the full jerk is used (never caps or delays real braking).
CURVE_ENTRY_JERK = 0.45             # m/s^3
CURVE_ENTRY_FEATHER_S = 0.7         # s
CURVE_ENTRY_MILD_ACCEL = -0.6       # m/s^2
CURVE_ENTRY_FULL_ACCEL = -0.75      # m/s^2
CURVE_ENTRY_BYPASS_ACCEL = -1.0     # m/s^2
CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]
ALLOW_THROTTLE_THRESHOLD = 0.4

def get_coast_accel(pitch):
  return np.sin(pitch) * -5.65 - 0.3  # fitted from data using xx/projects/allow_throttle/compute_coast_accel.py

def get_cruise_accel(e2e, v_cruise, v_ego, a_cruise_prev, angle_steers, CP, dt, accel_coast, allow_throttle, profile_limits=None,
                     throttle_cut=None, ap1_shape=False, above_set=False,
                     curve_tracking=False, curve_entry_jerk=None):
  # Stage 2a (accel_limits.py): profile floor, stock or profile max, turn limit, throttle cut.
  min_accel, max_accel = cruise_limits(e2e, v_ego, angle_steers, CP, accel_coast, allow_throttle, profile_limits, throttle_cut)
  if curve_tracking and not e2e:
    # Curve braking is profile-independent: Eco+ (-0.875) never starves a curve, and Sport/Eco stay at CurveMaxDecel (-1.2)
    # unless the driver also tapped set below v_ego (above_set).
    min_accel = min(min_accel, A_CRUISE_MIN) if above_set else A_CRUISE_MIN
  speed_error, j_scale = v_cruise - v_ego, 1.0
  if ap1_shape and not e2e and not (above_set or curve_tracking):
    # AP1 only: softer set-speed reaction (gain and slower jerk). The floor is the profile's (Eco+ -0.875 by default) or the
    # stock one; there is no extra floor here, so it can never be applied twice. Lead braking is untouched.
    # Not while the car is above the set speed (a down tap slows crisply, like native TACC) and not while the curve
    # approach envelope is below the car speed (the cruise loop then tracks the envelope without lag).
    speed_error, j_scale = AP1_CRUISE_GAIN * speed_error, AP1_CRUISE_J_SCALE
  target_accel = np.clip(speed_error, min_accel, max_accel)
  # above_set (legacy Teslas, the car is above the driver set speed: a down tap, a lower set or limit) no longer snaps
  # a_cruise_prev to 0. While a positive accel is carried, it lifts off at no less than ABOVE_SET_LIFTOFF_JERK down to 0;
  # once a_cruise_prev is <= 0 the normal cruise jerk shapes the regen ramp. above_set is kept in the signature so callers
  # and record_cruise_limits agree.
  j_cruise = np.interp(v_ego, A_CRUISE_MAX_BP, J_CRUISE_VALS) * j_scale
  j_down = max(j_cruise, ABOVE_SET_LIFTOFF_JERK) if ((above_set or curve_tracking) and a_cruise_prev > 0.0) else j_cruise
  if curve_tracking:
    j_down = max(j_down, CURVE_TRACKING_JERK)
    if curve_entry_jerk is not None and curve_entry_jerk < j_down:
      # mild curve entry: ease into regen (the cap never goes below CURVE_ENTRY_JERK and never raises the target)
      j_down = max(float(curve_entry_jerk), CURVE_ENTRY_JERK)
  target_accel = float(np.clip(target_accel, a_cruise_prev - j_down * dt, a_cruise_prev + j_cruise * dt))

  return target_accel


def record_cruise_limits(rec, a_out, e2e, v_cruise, v_ego, a_cruise_prev, angle_steers, CP, dt, accel_coast, allow_throttle,
                         profile_limits=None, throttle_cut=None, ap1_shape=False, above_set=False, curve_tracking=False,
                         curve_entry_jerk=None):
  """Step 1 record of get_cruise_accel's limits (same inputs, same math, nothing returned to the plan). a_out: its result."""
  c = rec.contributors
  rec.clear()
  if profile_limits is not None and not e2e:
    c["max_profile"] = profile_limits[1]
  else:
    c["max_stock"] = ACCEL_MAX if e2e else float(get_max_accel(v_ego))
  max_accel = c["max_profile"] if c["max_profile"] is not None else c["max_stock"]
  if not e2e:
    a_total_max = np.interp(v_ego, _A_TOTAL_MAX_BP, _A_TOTAL_MAX_V)
    a_y = v_ego ** 2 * angle_steers * CV.DEG_TO_RAD / (CP.steerRatio * CP.wheelbase)
    c["max_turn"] = math.sqrt(max(a_total_max ** 2 - a_y ** 2, 0.))
    max_accel = min(max_accel, c["max_turn"])
    if throttle_cut is None:
      throttle_cut = 0.0 if allow_throttle else 1.0
    if throttle_cut > 0.0:
      clipped_accel_coast = max(accel_coast, ACCEL_MIN)
      coast_limit = np.interp(v_ego, [MIN_ALLOW_THROTTLE_SPEED, MIN_ALLOW_THROTTLE_SPEED*2], [max_accel, clipped_accel_coast])
      c["max_throttle"] = float(apply_cut(max_accel, coast_limit, throttle_cut))
  floor = profile_limits[0] if profile_limits is not None and not e2e else A_CRUISE_MIN
  if curve_tracking and not e2e:
    floor = min(floor, A_CRUISE_MIN) if above_set else A_CRUISE_MIN
  c["floor"] = floor
  speed_error = v_cruise - v_ego
  j_scale = 1.0
  if ap1_shape and not e2e and not (above_set or curve_tracking):
    speed_error, j_scale = AP1_CRUISE_GAIN * speed_error, AP1_CRUISE_J_SCALE
  c["speed_error"] = speed_error
  # above_set (legacy Teslas, the car is above the driver set speed: a down tap, a lower set or limit) no longer snaps
  # a_cruise_prev to 0. While a positive accel is carried, it lifts off at no less than ABOVE_SET_LIFTOFF_JERK down to 0;
  # once a_cruise_prev is <= 0 the normal cruise jerk shapes the regen ramp. above_set is kept in the signature so callers
  # and record_cruise_limits agree.
  j_cruise = np.interp(v_ego, A_CRUISE_MAX_BP, J_CRUISE_VALS) * j_scale
  j_down = max(j_cruise, ABOVE_SET_LIFTOFF_JERK) if ((above_set or curve_tracking) and a_cruise_prev > 0.0) else j_cruise
  if curve_tracking:
    j_down = max(j_down, CURVE_TRACKING_JERK)
    if curve_entry_jerk is not None and curve_entry_jerk < j_down:
      j_down = max(float(curve_entry_jerk), CURVE_ENTRY_JERK)
  c["jerk_low"] = a_cruise_prev - j_down * dt
  c["jerk_high"] = a_cruise_prev + j_cruise * dt
  return accel_limits_winner(c, a_out)


class LongitudinalPlanner:
  def _curve_entry_jerk(self, curve_tracking, experimental, v_cruise, v_ego, a_cruise_prev, a_mpc, stop_mpc, a_e2e,
                       stop_e2e, lead):
    """Downward jerk cap for a mild curve entry, or None for the normal CURVE_TRACKING_JERK."""
    if not curve_tracking:
      self.curve_entry_t = 0.0
      self._curve_tracking_prev = False
      return None
    if not self._curve_tracking_prev:
      self.curve_entry_t = 0.0
    else:
      self.curve_entry_t += self.dt
    self._curve_tracking_prev = True
    if self.curve_entry_t >= CURVE_ENTRY_FEATHER_S:
      return None
    a_needed = float(v_cruise) - float(v_ego)   # cruise speed error: the decel the curve envelope asks for (unclipped sign)
    if not math.isfinite(a_needed) or a_needed <= CURVE_ENTRY_BYPASS_ACCEL:
      return None
    # lead / e2e / stopping braking is never feathered
    try:
      lead_present = bool(lead.present)
    except AttributeError:
      lead_present = False
    if stop_mpc or (lead_present and a_mpc < min(a_cruise_prev, 0.0)):
      return None
    if experimental and (stop_e2e or a_e2e < min(a_cruise_prev, 0.0)):
      return None
    if a_needed <= CURVE_ENTRY_FULL_ACCEL:
      return None
    if a_needed > CURVE_ENTRY_MILD_ACCEL:
      return CURVE_ENTRY_JERK
    f = (a_needed - CURVE_ENTRY_FULL_ACCEL) / (CURVE_ENTRY_MILD_ACCEL - CURVE_ENTRY_FULL_ACCEL)   # 0 at -0.75, 1 at -0.6
    return CURVE_TRACKING_JERK + f * (CURVE_ENTRY_JERK - CURVE_TRACKING_JERK)

  def __init__(self, CP, init_v=0.0, init_a=0.0, dt=DT_MDL):
    self.CP = CP
    self.mpc = LongitudinalMpc(dt=dt)
    self.fcw = False
    self.dt = dt
    self.ap1_plan = Ap1Planning(CP, dt)
    self.curve_speed = Ap1CurveSpeed(CP, dt)
    self.stopped_settle = StoppedGateSettle(dt)
    self.urgent_cap = UrgentDecelCap(dt)
    self.arbiter = CurveArbiter(dt) if self.curve_speed.available else None  # CSC cars (AP1, Pre-AP pedal): comfort arbitration
    self.arbiter_clock = ModelClock(dt)
    self.no_accel_above_set = CP.carFingerprint in (AP1, AP1_X, AP2_S, AP2_X, PREAP)   # legacy Teslas only; every other car keeps the stock law
    try:
      self.long_accel = LongAccelPort(CP, dt)
      self.long_stopping = LongStoppingRuntime(self.long_accel.store, CP, dt)
    except Exception:
      cloudlog.exception("BogPilot Gas/Brake runtime unavailable at init; stock planner behaviour")
      self.long_accel = None
      self.long_stopping = None
    self.force_stop_result = None
    self.following = FollowingPlanner(CP, dt=dt)
    self.effective_t_follow = get_T_FOLLOW()
    self.speed_control = Ap1SpeedControl(CP)
    # Comfort regen v2 (RegenComfortBrake, AP1/Pre-AP): add-only layer after the stock plan; read once per planner start.
    try:
      self.comfort_regen = ComfortRegen(CP, dt)
    except Exception:
      cloudlog.exception("BogPilot comfort regen unavailable at init; stock planner behaviour")
      self.comfort_regen = ComfortRegen(None, dt, enabled=False)
    self.experimental = False
    self.allow_throttle = True
    # AP1 allowThrottle smoothing (tesla_ap1/throttle_gate.py): Model S, and Model X with openpilot longitudinal; None otherwise.
    self.throttle_cut = 0.0
    self.ap1_throttle_gate = ap1_throttle_gate_for(CP.carFingerprint, bool(getattr(CP, "openpilotLongitudinalControl", False)))

    self.v_desired_filter = FirstOrderFilter(init_v, 2.0, self.dt)
    self.a_cruise = init_a
    self.output_a_target = init_a
    self.output_should_stop = False
    self.stop_hold = StopHold(self.dt, 0.0)
    self.stop_hold_setting = StopHoldSetting()
    self.curve_entry_t = 0.0          # s since the current curve tracking entry began
    self._curve_tracking_prev = False

    self.v_desired_trajectory = np.zeros(CONTROL_N)
    self.a_desired_trajectory = np.zeros(CONTROL_N)
    self.j_desired_trajectory = np.zeros(CONTROL_N)
    # Step 1: in-memory record of the four control stages (arbitration_record.py); read-only, never changes the plan.
    self.stage_records = PlannerRecords()

  def _speed_set(self, sm, v_ego):
    """Stage 1, phase 1 (speed_targets.py). Returns SpeedSet(v_cruise_kph, v_sc, v_set, above_set)."""
    v_cruise_kph = min(sm['carState'].vCruise, V_CRUISE_MAX)
    v_cruise = force_decel_zero(v_cruise_kph * CV.KPH_TO_MS, sm['controlsState'].forceDecel)

    # AP1 Speed Limit Controller + software stalk set (phase3_speed_control; bit-exact passthrough unless SLC is active).
    try:
      v_cruise = self.speed_control.update(sm, v_cruise, v_ego, self.dt)
    except Exception:
      cloudlog.exception("BogPilot Speed Limit Controller unavailable; stock cruise target retained")
    v_cruise_sc = v_cruise

    # forceDecel (driver-monitoring no-response or softDisabling, controlsd.py) must win over a software stalk set.
    # Ap1SpeedControl can replace the zeroed target with a stalk set (a tap latch or a sticky engage set), so reapply
    # it after the update. No panda / safety change.
    if sm["controlsState"].forceDecel:
      v_cruise = 0.0
    # The driver set speed (stalk set or tap latch, SLC): the car above it carries no positive accel (legacy Teslas). Taken here,
    # before the curve and forced-stop targets lower v_cruise further, so those keep their own behaviour.
    return SpeedSet(v_cruise_kph, v_cruise_sc, v_cruise, is_above_set(self.no_accel_above_set, v_cruise, v_ego))

  def _force_stop_target(self, sm, v_cruise, v_ego, reset_state):
    """Stage 1, phase 2 (speed_targets.py): the force-stop arbiter may lower v_cruise. Sets self.force_stop_result."""
    try:
      if self.long_stopping is None or self.long_accel is None:
        raise RuntimeError("stopping runtime not initialised")
      self.long_stopping.store = self.long_accel.store
      observation = self.long_stopping.observe_model_stop(sm, self.long_accel, active=not reset_state)
      self.force_stop_result = self.long_stopping.arbitrate_force_stop(
        v_cruise, model_stop=observation, longitudinal_active=not reset_state,
        gas_pressed=bool(sm['carState'].gasPressed), accel_pressed=bool(sm['carState'].bogpilot.accelPressed),
        standstill=bool(sm['carState'].standstill), v_ego=v_ego, dt=self.dt)
      v_cruise = self.force_stop_result.target
    except Exception:
      if self.long_stopping is not None and self.long_accel is not None:
        cloudlog.exception("BogPilot force-stop unavailable; stock cruise target retained")
      self.force_stop_result = None
    return v_cruise

  def _arbitrate(self, sm, a_mpc, stop_mpc, a_e2e, stop_e2e, experimental, v_ego, reset_state, above_set, t_follow, profile_limits):
    """Stage 3 (arbitration.py), before the clip. Sets self.mpc.source and self.output_should_stop.

    Returns (output after the transforms, candidates, after the min, after lead_accel_cap, after the stop shape)."""
    cruise_should_stop = should_stop(v_ego, self.a_cruise)
    if cruise_should_stop and experimental and not stop_e2e and a_e2e > 0.0:
      # Experimental Mode launch: e2e is asking to move off (not stopping, positive accel). A cruise accel below the
      # 0.1 m/s^2 release threshold must not keep the stop latched.
      cruise_should_stop = False
    a_curve = self.curve_speed.a_curve
    candidates = build_candidates(a_mpc, self.mpc.source, stop_mpc, self.a_cruise, cruise_should_stop, experimental, a_e2e,
                                  stop_e2e, a_curve)

    dt_model = self.arbiter_clock.step(sm)
    if self.arbiter is not None:
      # AP1: the one arbitration point. Same min(), comfort-class (cruise, curve brake) switches are slewed, lead/e2e are not.
      output_a_target, winner, _ = self.arbiter.arbitrate(build_named(a_mpc, self.a_cruise, experimental, a_e2e, a_curve),
                                                          dt_model, reset_state, above_set=above_set)
      self.mpc.source = arbiter_source(winner, self.mpc.source)
    else:
      output_a_target, self.mpc.source = plain_min(candidates)
    # A stop in force is released only after STOP_HOLD_S (0.45 s) of continuous launch request (no brake hunting at a stopped lead).
    setting = getattr(self, "stop_hold_setting", None)
    if setting is not None:
      self.stop_hold.set_hold(setting.get())
    try:
      lead_one = sm['radarState'].leadOne
    except (TypeError, KeyError, AttributeError):
      lead_one = None
    self.output_should_stop = self.stop_hold.update(v_ego, stop_requested(candidates),
                                                   hold_allowed=close_lead(lead_one) if lead_one is not None else False)
    a_arb = output_a_target
    output_a_target = self._apply_lead_accel_cap(sm, output_a_target, v_ego, t_follow, profile_limits)
    a_lead_cap = output_a_target
    output_a_target = self.ap1_plan.shape_stop(sm, output_a_target, not reset_state)
    a_shape = output_a_target
    output_a_target = self._apply_comfort_regen(sm, output_a_target, v_ego, t_follow, reset_state)
    return output_a_target, candidates, a_arb, a_lead_cap, a_shape

  def update(self, sm):
    if len(sm['carControl'].orientationNED) == 3:
      accel_coast = get_coast_accel(sm['carControl'].orientationNED[1])
    else:
      accel_coast = ACCEL_MAX

    v_ego = sm['carState'].vEgo

    long_control_off = sm['controlsState'].longControlState == LongCtrlState.off

    # Reset current state when not engaged, or user is controlling the speed
    reset_state = long_control_off if self.CP.openpilotLongitudinalControl else not sm['selfdriveState'].enabled
    # PCM cruise speed may be updated a few cycles later, check if initialized
    v_cruise_initialized = sm['carState'].vCruise != V_CRUISE_UNSET
    reset_state = reset_state or not v_cruise_initialized

    # Stage 1, phase 1 (speed_targets.py): driver set, forceDecel, speed controller, forceDecel again, above_set.
    v_cruise_kph, v_cruise_sc, v_cruise, above_set = self._speed_set(sm, v_ego)

    # BogPilot phase3 following: ONE effective T-follow (custom profile / AP1 stalk / weather / human following),
    # also handed to the Gas/Brake consumers (context["t_follow"]). follow None -> exact stock path.
    personality = sm['selfdriveState'].personality
    stalk_t_follow = self.ap1_plan.t_follow(sm["carState"], not reset_state)
    try:
      model_x = sm['modelV2'].position.x
      follow = self.following.update(enabled=not reset_state, v_ego=v_ego, a_ego=sm['carState'].aEgo, personality=personality,
                                     lead=sm['radarState'].leadOne, model_length=float(model_x[-1]) if len(model_x) else 0.0,
                                     standstill=sm['carState'].standstill,
                                     traffic_mode=bool(sm['carState'].bogpilot.trafficModeEnabled),
                                     stalk_t_follow=stalk_t_follow)
    except Exception:
      cloudlog.exception("BogPilot following unavailable; stock following")
      follow = None
    t_follow_override = follow.t_follow if follow is not None else stalk_t_follow
    self.effective_t_follow = t_follow_override if t_follow_override is not None else get_T_FOLLOW(personality)
    t_follow = self.effective_t_follow
    # Any settings/Params failure falls back to the exact stock behaviour; it must never take the planner down.
    try:
      if self.long_accel is None:
        raise RuntimeError("Gas/Brake runtime not initialised")
      conditional = self.long_accel.update(sm, reset_state, context={"t_follow": t_follow})
      profile_limits = self.long_accel.limits(v_ego, v_cruise, ACCEL_MIN)
      action_delay = self.long_accel.delay()
    except Exception:
      if self.long_accel is not None:  # init failure was already logged once
        cloudlog.exception("BogPilot Gas/Brake settings unavailable; stock acceleration behaviour")
      conditional, profile_limits, action_delay = False, None, self.CP.longitudinalActuatorDelay
    # Fallback Speed = Experimental Mode: the SLC-derived flag REPLACES the manual flag (0.9.7 controlsd.py:811-812);
    # no override -> the manual flag unchanged (stock path). CEM (conditional) still ORs in as in 0.9.7.
    experimental = self.speed_control.resolve_experimental(sm['selfdriveState'].experimentalMode) or conditional
    self.experimental = bool(experimental)

    # Curve speed control (AP1, Pre-AP pedal in FULL): one curve candidate (a_curve) plus a cap on positive cruise accel.
    # The cruise speed itself is not lowered for curves (returned unchanged).
    self.curve_speed.show_set = bool(getattr(self.speed_control, "set_flash", False))   # a stalk tap shows the stored set
    self.v_ego_display = v_ego
    self.v_set_display = v_cruise   # set speed before the curve envelope lowers the cruise target (display reference)
    try:
      pitch = float(sm['carControl'].orientationNED[1]) if len(sm['carControl'].orientationNED) == 3 else 0.0
    except (TypeError, ValueError, IndexError):
      pitch = 0.0
    v_cruise = self.curve_speed.update(sm, v_ego, v_cruise, reset_state, action_delay, experimental=self.experimental,
                                       pitch=pitch)
    curve_tracking = bool(getattr(self.curve_speed, "envelope_limiting", False))
    # Stage 1, phase 2 (speed_targets.py): the force-stop target (needs the CEM state above).
    v_cruise = self._force_stop_target(sm, v_cruise, v_ego, reset_state)

    throttle_probs = sm['modelV2'].meta.disengagePredictions.gasPressProbs
    throttle_prob = throttle_probs[1] if len(throttle_probs) > 1 else 1.0
    raw_allow_throttle = throttle_prob > ALLOW_THROTTLE_THRESHOLD or v_ego <= MIN_ALLOW_THROTTLE_SPEED
    if self.ap1_throttle_gate is not None:
      # AP1: 0..1 cut fraction instead of a 0/1 step. Follows the raw flag at creep speed and while not engaged.
      self.throttle_cut = self.ap1_throttle_gate.update(raw_allow_throttle, low_speed=v_ego <= MIN_ALLOW_THROTTLE_SPEED,
                                                        reset=reset_state)
      self.allow_throttle = self.throttle_cut < 0.5
      throttle_cut = self.throttle_cut
    else:
      self.allow_throttle = raw_allow_throttle
      throttle_cut = None

    steer_angle_without_offset = sm['carState'].steeringAngleDeg - sm['vehicleParameters'].angleOffsetDeg

    if reset_state:
      self.v_desired_filter.x = v_ego
      self.output_a_target = np.clip(sm['carState'].aEgo, ACCEL_MIN, ACCEL_MAX)
      self.a_cruise = self.output_a_target

    # Prevent divergence, smooth in current v_ego
    self.v_desired_filter.x = max(0.0, self.v_desired_filter.update(v_ego))

    # No change cost when user is controlling the speed, or when standstill
    prev_accel_constraint = not (reset_state or sm['carState'].standstill)

    self.mpc.set_weights(prev_accel_constraint, personality=personality,
                         cost_override=follow.mpc_weights() if follow is not None else None)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.output_a_target)
    self.mpc.update(sm['radarState'], personality=personality, comfort_brake=self.ap1_plan.comfort_brake,
                    t_follow_override=t_follow_override)

    self.v_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.v_solution)
    self.a_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.a_solution)
    self.j_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC[:-1], self.mpc.j_solution)

    # TODO counter is only needed because radar is glitchy, remove once radar is gone
    self.fcw = self.mpc.crash_cnt > 2 and not sm['carState'].standstill
    if self.fcw:
      cloudlog.info("FCW triggered")

    # Save starting point for next iteration
    a_prev = self.output_a_target

    action_t = action_delay + DT_MDL
    output_a_target_mpc = get_accel_from_plan(self.v_desired_trajectory, self.a_desired_trajectory, CONTROL_N_T_IDX,
                                              action_t=action_t)
    # Radar priority lead (radar only, not camera confirmed): its braking is capped until the camera confirms. Only ever
    # raises a harder request; no mark, no change.
    output_a_target_mpc = cap_lead_decel(output_a_target_mpc, sm['radarState'].leadOne,
                                         self.urgent_cap.update(v_ego, sm['radarState'].leadOne, reset=reset_state))
    # Stopped lead gate lead (AP1 radar stopped car, camera not sure yet): the MPC brakes for a far stopped car only late, so
    # ask now for the gentle constant decel that stops behind it (at most the cap above, jerk limited). Only ever lowers the plan.
    settle = self.stopped_settle.update(v_ego, sm['radarState'].leadOne, reset=reset_state)
    if settle < 0.0:
      output_a_target_mpc = min(output_a_target_mpc, settle)
    output_should_stop_mpc = should_stop(v_ego, output_a_target_mpc)
    output_a_target_e2e = sm['modelV2'].action.desiredAcceleration
    output_should_stop_e2e = sm['modelV2'].action.shouldStop

    entry_jerk = self._curve_entry_jerk(curve_tracking, experimental, v_cruise, v_ego, self.a_cruise,
                                       output_a_target_mpc, output_should_stop_mpc, output_a_target_e2e,
                                       output_should_stop_e2e, sm['radarState'].leadOne)
    a_cruise_prev = self.a_cruise
    self.a_cruise = get_cruise_accel(experimental, v_cruise, v_ego,
                                     self.a_cruise, steer_angle_without_offset, self.CP, self.dt,
                                     accel_coast, self.allow_throttle, profile_limits, throttle_cut,
                                     ap1_shape=self.ap1_plan.active, above_set=above_set, curve_tracking=curve_tracking,
                                     curve_entry_jerk=entry_jerk)
    a_cruise_jerk = self.a_cruise
    # Stage 2b (accel_limits.py): the curve rise limit, then the radar-priority inhibit; the result is the next a_cruise_prev.
    a_cruise_curve, self.a_cruise = cruise_post_caps(self.curve_speed, self.a_cruise, a_prev, sm['radarState'].leadOne)
    # Stage 3 (arbitration.py): candidates, the min, StopHold and the add-only transforms; then the clip.
    output_a_target, candidates, a_arb, a_lead_cap, a_shape = self._arbitrate(
      sm, output_a_target_mpc, output_should_stop_mpc, output_a_target_e2e, output_should_stop_e2e, experimental, v_ego,
      reset_state, above_set, t_follow, profile_limits)
    self.output_a_target = np.clip(output_a_target, ACCEL_MIN, ACCEL_MAX)
    # Positive-only anti-windup: when another candidate (e2e, lead MPC) wins the min(), cap positive a_cruise at
    # max(0.0, output_a_target) so it never winds up above what the car is doing (crisp down-tap while e2e/lead holds
    # low accel, smooth ramp from 0.0 on release), without inheriting deep lead/e2e braking into cruise state.
    if self.no_accel_above_set and not reset_state and self.a_cruise > 0.0 and self.output_a_target < self.a_cruise:
      self.a_cruise = max(0.0, float(self.output_a_target))
    if self.arbiter is not None and self.curve_speed.skipped_experimental and not reset_state:
      # CSC skipped in Experimental Mode: the comfort state (cruise / curve brake) would otherwise follow the uncapped
      # cruise accel while the model's request wins, and leaving Experimental Mode mid-curve would step the plan up to it.
      # Keep it at the plan output so Experimental Mode off resumes from what the car is actually doing.
      self.arbiter.comfort = float(self.output_a_target)
      self.arbiter.initialized = True

    if self.stage_records.enabled:
      try:
        rec, mono_ns, force_decel = self.stage_records, self.arbiter_clock.last, bool(sm['controlsState'].forceDecel)
        v_driver = v_cruise_kph * CV.KPH_TO_MS
        record_speed_target(rec.speed_target, v_driver=v_driver, force_decel=force_decel, v_sc_in=0.0 if force_decel else v_driver,
                            v_sc_out=v_cruise_sc, slc_active=bool(self.speed_control.active),
                            v_set=0.0 if force_decel else v_cruise_sc, v_control=v_cruise, mono_ns=mono_ns)
        winner, _ = record_cruise_limits(rec.accel_limits, a_cruise_jerk, experimental, v_cruise, v_ego, a_cruise_prev,
                                         steer_angle_without_offset, self.CP, self.dt, accel_coast, self.allow_throttle,
                                         profile_limits, throttle_cut, ap1_shape=self.ap1_plan.active, above_set=above_set,
                                         curve_tracking=curve_tracking, curve_entry_jerk=entry_jerk)
        c = rec.accel_limits.contributors
        rec.accel_limits.extra["limited"] = a_cruise_jerk
        if a_cruise_curve != a_cruise_jerk:
          c["curve_cap"] = a_cruise_curve
          winner = "curve_cap"
        if self.a_cruise != a_cruise_curve:
          c["rp_inhibit"] = self.a_cruise
          winner = "rp_inhibit"
        rec.accel_limits.close(winner, self.a_cruise, mono_ns)
        record_arbitration(rec.arbitration, a_mpc=output_a_target_mpc, a_cruise=self.a_cruise,
                           a_e2e=output_a_target_e2e if experimental else None,
                           a_curve=self.curve_speed.a_curve if self.curve_speed.a_curve < 0.0 else None,
                           arbiter_last=self.arbiter.last if self.arbiter is not None else None, a_arb=a_arb,
                           should_stop_raw=any(should_stop for _, _, should_stop in candidates),
                           should_stop=self.output_should_stop, a_lead_cap=a_lead_cap, a_shape=a_shape,
                           a_regen=output_a_target, a_final=float(self.output_a_target), mono_ns=mono_ns)
      except Exception:
        self.stage_records.disable()

    self.v_desired_filter.x = self.v_desired_filter.x + self.dt * (self.output_a_target + a_prev) / 2.0

  def _apply_comfort_regen(self, sm, a_target, v_ego, t_follow, reset_state):
    """Comfort regen v2: final = min(stock, comfort). Never raises a_target; any error returns a_target unchanged."""
    cr = self.comfort_regen
    if not cr.enabled:
      return a_target
    try:
      cs = sm['carState']
      out = cr.update(a_target, engaged=not reset_state, gas_pressed=bool(cs.gasPressed), standstill=bool(cs.standstill),
                      v_ego=v_ego, lead=sm['radarState'].leadOne, t_follow=t_follow)
    except Exception:
      cloudlog.exception("BogPilot comfort regen failed; stock plan unchanged")
      cr.reset()
      return a_target
    return min(a_target, out)

  def _apply_lead_accel_cap(self, sm, a_target, v_ego, t_follow, profile_limits=None):
    """AdaptiveAccelLead (legacy Teslas, default on): cap a positive request near a lead. Unchanged when off or on any error."""
    la = self.long_accel
    if la is None or a_target <= 0.0:
      return a_target
    try:
      ceiling = profile_limits[1] if profile_limits is not None else get_max_accel(v_ego)   # what the cruise path may ask for now
      cap = la.lead_accel_cap(v_ego, float(ceiling), sm['radarState'].leadOne, t_follow)
    except Exception:
      cloudlog.exception("BogPilot adaptive accel cap unavailable; plan unchanged")
      return a_target
    return a_target if cap is None else min(a_target, cap)

  def publish(self, sm, pm):
    plan_send = messaging.new_message('longitudinalPlan')

    plan_send.valid = sm.all_checks()

    longitudinalPlan = plan_send.longitudinalPlan
    longitudinalPlan.modelMonoTime = sm.logMonoTime['modelV2']
    longitudinalPlan.processingDelay = (plan_send.logMonoTime / 1e9) - sm.logMonoTime['modelV2']
    longitudinalPlan.solverExecutionTime = self.mpc.solve_time

    longitudinalPlan.speeds = self.v_desired_trajectory.tolist()
    longitudinalPlan.accels = self.a_desired_trajectory.tolist()
    longitudinalPlan.jerks = self.j_desired_trajectory.tolist()

    longitudinalPlan.hasLead = sm['radarState'].leadOne.present
    longitudinalPlan.longitudinalPlanSource = self.mpc.source
    longitudinalPlan.fcw = self.fcw

    longitudinalPlan.aTarget = float(self.output_a_target)
    longitudinalPlan.shouldStop = bool(self.output_should_stop)
    longitudinalPlan.allowBrake = True
    longitudinalPlan.allowThrottle = bool(self.allow_throttle)

    pm.send('longitudinalPlan', plan_send)

  def publish_bogpilot_plan(self, pm):
    try:
      if self.long_accel is not None:
        self.long_accel.publish_status()
    except Exception:
      cloudlog.exception("BogPilot CEM status unavailable")
    # CSC report for the cluster's CSC MAX slot; valid only while AP1 CSC is on with fresh inputs.
    msg = messaging.new_message('bogpilotPlan')
    la = self.long_accel
    msg.valid = bool(self.curve_speed.valid or self.speed_control.active or getattr(self.speed_control, "tap_latched", False) or
                     (la is not None and la.conditions is not None) or
                     (self.force_stop_result is not None and self.force_stop_result.forcing_stop))
    if hasattr(self.curve_speed, "resolve_display"):
      self.curve_speed.resolve_display(float(self.output_a_target), float(getattr(self, "v_set_display", 0.0)),
                                       float(getattr(self, "v_ego_display", 0.0)))
    self.curve_speed.fill(msg.bogpilotPlan)
    self.speed_control.fill(msg.bogpilotPlan)
    if la is not None:
      msg.bogpilotPlan.experimentalMode = bool(self.experimental)
      msg.bogpilotPlan.redLight = bool(la.cem.red_light)
    if self.force_stop_result is not None:
      msg.bogpilotPlan.forcingStop = self.force_stop_result.forcing_stop
      msg.bogpilotPlan.forcingStopLength = self.force_stop_result.tracked_model_length
    pm.send('bogpilotPlan', msg)
