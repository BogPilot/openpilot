"""AP1 car-side accel smoother and DAS_jerkMin/Max limits for DAS_control.

One unified follower replaces the old multi-band cutoff stack:
  - Rising (wanted >= sent): slew at AP1_RISE_JERK (2.5 m/s^3).
  - Hard braking (wanted <= -2.0 m/s^2), FCW, or LongControl stopping: pass through immediately.
  - Pure throttle lift (wanted >= 0 while sent > 0): gentle S-curve release with soft start and taper
    up to AP1_DRIVE_RELEASE_JERK (2.0 m/s^3) over AP1_DRIVE_RELEASE_RAMP_S (0.2 s).
  - Braking below zero (sent <= 0): regen onset ramp at AP1_BRAKE_ONSET_JERK (2.0 m/s^3) down to
    -1.0 m/s^2, ramping linearly to AP1_FULL_JERK_LIMIT (8.0 m/s^3) at -2.0 m/s^2.
  - Positive exit into braking (wanted < 0 while sent > 0): base release blends from
    AP1_DRIVE_RELEASE_JERK at 0 to AP1_DRIVE_RELEASE_BRAKE_JERK (5.0 m/s^3) at -0.5 m/s^2 and below,
    joining smoothly to the braking onset rate near zero. An urgency-dependent deadline allowance
    (0.45 s near 0, 0.16 s at -0.5 m/s^2, 0.12 s at -1.0 m/s^2 and below) is folded directly into
    the rate using normalized budget progress so deepening requests never snap and the exit tapers
    smoothly into the braking onset rate across zero.

Below AP1_SLEW_MIN_SPEED (1.0 m/s), standstill hold, launch and creep pass through unchanged.
Gas-handoff seed, cold-engage aEgo seed, standstill engage hold, and Ap1JerkLimit are preserved.
"""
import math

from opendbc.car import DT_CTRL, structs
from opendbc.car.carlog import carlog
from opendbc.car.tesla_ap1 import tesla_tuning as _tt

_FCW = structs.CarControl.HUDControl.VisualAlert.fcw
_STOPPING = structs.CarControl.Actuators.LongControlState.stopping

# Rising and drive-release rates (m/s^3, m/s^2, s).
AP1_RISE_JERK = _tt.get("AP1RiseJerk", 2.5)
AP1_DRIVE_RELEASE_JERK = _tt.get("AP1DriveReleaseJerk", 2.0)
AP1_DRIVE_RELEASE_BRAKE_JERK = _tt.get("AP1DriveReleaseBrakeJerk", 5.0)
AP1_DRIVE_RELEASE_BRAKE_ACCEL = -0.5
AP1_DRIVE_RELEASE_RAMP_S = 0.2
AP1_DRIVE_RELEASE_JOIN_ACCEL = 0.06
AP1_FALL_JERK = AP1_DRIVE_RELEASE_JERK

# Braking onset ramp (m/s^3) and thresholds (m/s^2).
AP1_BRAKE_ONSET_JERK = _tt.get("AP1BrakeOnsetJerk", 2.0)
AP1_BRAKE_BYPASS_ACCEL = -0.5
AP1_BRAKE_URGENT_ACCEL = -1.0
AP1_BRAKE_HARD_ACCEL = _tt.get("AP1BrakeHardAccel", -2.0)
AP1_SLEW_MIN_SPEED = 1.0

# Positive-exit allowance (s) when wanted < 0 and sent > 0:
# cubic curve from 0.45 s near 0 through 0.16 s at -0.5 m/s^2 to 0.12 s at -1.0 m/s^2 and below.
AP1_BRAKE_ALLOWANCE_SHALLOW_S = 0.45
AP1_BRAKE_ALLOWANCE_STRONG_S = 0.12
AP1_BRAKE_ALLOWANCE_POWER = 3.0
AP1_BRAKE_EXIT_TAPER = 1.75
AP1_BRAKE_LATENCY_MAX_S = AP1_BRAKE_ALLOWANCE_STRONG_S

# DAS_jerkMin/Max magnitudes (m/s^3). FULL matches CarControllerParams.JERK_LIMIT_MAX.
AP1_FULL_JERK_LIMIT = 8.0
AP1_COMFORT_JERK_LIMIT = _tt.get("AP1ComfortJerkLimit", 1.5)
AP1_JERK_BLEND_START = -0.3
AP1_JERK_LIMIT_NARROW_RATE = 10.0

# Gas handoff seed (m/s^2, s).
AP1_GAS_HANDOFF_MAX = 2.0
AP1_GAS_SEED_WINDOW = 0.5
AP1_GAS_SEED_HOLD = 2.0

# Low-speed launch jerk and standstill engage hold.
AP1_LAUNCH_JERK_MAX = _tt.get("AP1LaunchJerkMax", 1.5)
AP1_STANDSTILL_ENGAGE_ACCEL = max(_tt.get("AP1StandbyAccelMin", -1.4), -1.5)
AP1_STANDSTILL_ENGAGE_V = 0.1
AP1_STANDSTILL_ENGAGE_FRAMES = 10


def ap1_brake_urgent(CC):
  """FCW on the HUD, or LongControl in its stopping state (it ramps itself)."""
  return bool(CC.hudControl.visualAlert == _FCW or CC.actuators.longControlState == _STOPPING)


def ap1_fcw(CC):
  """FCW on the HUD (the low-speed launch jerkMax is skipped)."""
  return bool(CC.hudControl.visualAlert == _FCW)


def ap1_brake_allowance(target):
  """Time allowance (s) to exit positive accel when target < 0."""
  u = min(max(float(target) / AP1_BRAKE_URGENT_ACCEL, 0.0), 1.0)
  return AP1_BRAKE_ALLOWANCE_STRONG_S + (AP1_BRAKE_ALLOWANCE_SHALLOW_S - AP1_BRAKE_ALLOWANCE_STRONG_S) * ((1.0 - u) ** AP1_BRAKE_ALLOWANCE_POWER)


def ap1_brake_ramp_jerk(target):
  """Regen ramp jerk (m/s^3) for a falling request at or below 0: onset down to -1.0, ramping to 8.0 at -2.0."""
  target = float(target)
  if target >= AP1_BRAKE_URGENT_ACCEL:
    return AP1_BRAKE_ONSET_JERK
  if target <= AP1_BRAKE_HARD_ACCEL:
    return AP1_FULL_JERK_LIMIT
  frac = (AP1_BRAKE_URGENT_ACCEL - target) / (AP1_BRAKE_URGENT_ACCEL - AP1_BRAKE_HARD_ACCEL)
  return AP1_BRAKE_ONSET_JERK + frac * (AP1_FULL_JERK_LIMIT - AP1_BRAKE_ONSET_JERK)


class Ap1AccelSmoother:
  def __init__(self, rise_jerk=AP1_RISE_JERK, fall_jerk=AP1_DRIVE_RELEASE_JERK,
               hard_brake=AP1_BRAKE_HARD_ACCEL, min_speed=AP1_SLEW_MIN_SPEED,
               brake_release_jerk=AP1_DRIVE_RELEASE_BRAKE_JERK, release_ramp_s=AP1_DRIVE_RELEASE_RAMP_S):
    self.rise_jerk = rise_jerk
    self.fall_jerk = fall_jerk
    self.brake_release_jerk = brake_release_jerk
    self.release_ramp_s = release_ramp_s
    self.hard_brake = hard_brake
    self.min_speed = min_speed
    self.last = None
    self.release_j = 0.0      # current drive-release jerk (m/s^3) for pure lift S-curve
    self.neg_frac = 0.0       # normalized positive-exit budget consumed [0, 1]
    self.gas_seed = None      # peak aEgo during a recent gas press, held across inactive
    self._gas_hist = []       # [age, accel] samples of the current press
    self._gas_pressing = False
    self._seed_age = 0.0      # time the frozen seed has been unused
    self.was_active = False
    self.engage_hold = None   # standstill engage hold level, or None
    self.engage_used = False
    self.active_frames = 0
    self.prev_target = None

  def reset(self):
    self.last = None
    self.release_j = 0.0
    self.neg_frac = 0.0
    self.gas_seed = None
    self._gas_hist = []
    self._gas_pressing = False
    self._seed_age = 0.0
    self.was_active = False
    self.engage_hold = None
    self.engage_used = False
    self.active_frames = 0
    self.prev_target = None

  def update(self, target, active, v_ego, gas_neutral=False, urgent=False, dt=DT_CTRL, fcw=False,
             a_ego=None, gas_pressed=None, lead_braking=False):
    """urgent: FCW or LongControl stopping. Falling requests pass through.

    Below AP1_SLEW_MIN_SPEED (including standstill) the request passes through unchanged.
    gas_pressed defaults to gas_neutral; pass raw pedal bit so a press before CC.enabled latches a seed.
    """
    if gas_pressed is None:
      gas_pressed = gas_neutral
    target = float(target)
    out = self._update(target, active, v_ego, gas_neutral, urgent, dt, fcw, a_ego, gas_pressed, lead_braking)
    now_active = active and not gas_neutral
    self.active_frames = self.active_frames + 1 if (now_active and self.was_active) else (1 if now_active else 0)
    first = self.active_frames == 1
    stopping = urgent and not fcw
    arm = 0 < self.active_frames <= AP1_STANDSTILL_ENGAGE_FRAMES and (stopping or (first and not fcw))
    if arm and self.engage_hold is None and v_ego < AP1_STANDSTILL_ENGAGE_V and target <= 0.0 and not self.engage_used:
      self.engage_used = True
      self.engage_hold = AP1_STANDSTILL_ENGAGE_ACCEL
    elif self.engage_hold is not None and (not active or gas_neutral or fcw or (not stopping and not first) or
                                           v_ego >= AP1_STANDSTILL_ENGAGE_V or
                                           target <= self.engage_hold or
                                           (self.prev_target is not None and target > self.prev_target + 1e-3)):
      self.engage_hold = None
    if self.engage_hold is not None:
      out = min(out, self.engage_hold)
      self.last = out
    if not now_active:
      self.engage_used = False
    self.was_active = now_active
    self.prev_target = target if active else None
    return out

  def _latch_gas_seed(self, a_ego, v_ego, dt, active, gas_pressed):
    """Peak-hold the driver's accel while the pedal is down; keep it across inactive."""
    if gas_pressed and a_ego is not None and v_ego >= self.min_speed:
      a = min(max(float(a_ego), 0.0), AP1_GAS_HANDOFF_MAX)
      if self._gas_pressing:
        for h in self._gas_hist:
          h[0] += dt
        self._gas_hist.append([0.0, a])
        self._gas_hist = [h for h in self._gas_hist if h[0] <= AP1_GAS_SEED_WINDOW]
      else:
        self._gas_hist = [[0.0, a]]
        self._gas_pressing = True
      self.gas_seed = max(h[1] for h in self._gas_hist)
      self._seed_age = 0.0
      return
    self._gas_pressing = False
    if self.gas_seed is not None and not active:
      self._seed_age += dt
      if self._seed_age > AP1_GAS_SEED_HOLD:
        self.gas_seed = None
        self._gas_hist = []

  def _update(self, target, active, v_ego, gas_neutral, urgent, dt, fcw, a_ego, gas_pressed, lead_braking=False):
    self._latch_gas_seed(a_ego, v_ego, dt, active, gas_pressed)
    if gas_neutral:
      self.last = 0.0
      self.release_j = 0.0
      self.neg_frac = 0.0
      return 0.0
    if not active:
      self.last = None
      self.release_j = 0.0
      self.neg_frac = 0.0
      return target
    if self.gas_seed is not None:
      if v_ego >= self.min_speed and not fcw:
        self.last = self.gas_seed if target > 0.05 else min(self.gas_seed, max(target, 0.0))
      self.gas_seed = None
      self._gas_hist = []
      self._seed_age = 0.0
    if self.last is None and v_ego >= self.min_speed and not fcw and a_ego is not None:
      self.last = min(max(float(a_ego), 0.0), AP1_GAS_HANDOFF_MAX) if target >= 0.0 else 0.0
    if self.last is None or v_ego < self.min_speed:
      self.last = target
      self.release_j = 0.0
      self.neg_frac = 0.0
      return target
    sent = self.last
    if target >= sent:
      self.release_j = 0.0
      self.neg_frac = 0.0
      out = min(target, sent + self.rise_jerk * dt)
    elif urgent or (lead_braking and target <= self.hard_brake):
      self.release_j = 0.0
      self.neg_frac = 0.0
      out = target
    elif target >= 0.0:
      self.neg_frac = 0.0
      if sent > 0.0 and self.release_ramp_s > 0.0:
        snap = self.fall_jerk / self.release_ramp_s
        j = min(self.fall_jerk, self.release_j + snap * dt)
        j = min(j, math.sqrt(2.0 * snap * (sent - target)))
        rate = max(j, snap * dt)
        self.release_j = rate
      else:
        rate = self.fall_jerk
        self.release_j = 0.0
      out = max(target, sent - rate * dt)
    else:
      brake_rate = ap1_brake_ramp_jerk(target)
      if sent > 0.0:
        frac = min(max(target / AP1_DRIVE_RELEASE_BRAKE_ACCEL, 0.0), 1.0)
        base = max(self.fall_jerk + frac * max(self.brake_release_jerk - self.fall_jerk, 0.0), brake_rate)
        join = min(sent / AP1_DRIVE_RELEASE_JOIN_ACCEL, 1.0)
        rate = brake_rate + join * (base - brake_rate)
        allowed = ap1_brake_allowance(target)
        rem = max((1.0 - self.neg_frac) * allowed, dt)
        if sent > brake_rate * rem:
          deadline_rate = AP1_BRAKE_EXIT_TAPER * (sent / rem) - (AP1_BRAKE_EXIT_TAPER - 1.0) * brake_rate
          rate = max(rate, deadline_rate)
        step = rate * dt
        if step >= sent:
          rem_dt = dt - sent / rate if rate > 0.0 else 0.0
          out = max(target, -brake_rate * rem_dt)
          self.neg_frac = 0.0
          self.release_j = 0.0
        else:
          out = sent - step
          self.neg_frac = min(1.0, self.neg_frac + dt / allowed)
          self.release_j = rate
      else:
        self.neg_frac = 0.0
        self.release_j = 0.0
        out = max(target, sent - brake_rate * dt)
    self.last = out
    return out

  def cap_last(self, value):
    """Continue from a lower external cap (e.g. backstop guard)."""
    if self.last is not None and value < self.last:
      self.last = float(value)
      if self.last <= 0.0:
        self.neg_frac = 0.0
        self.release_j = 0.0


class Ap1BrakeLatencyGuard:
  """Fail-safe backstop matching Ap1AccelSmoother's urgency-dependent positive-exit budget.

  Under normal operation Ap1AccelSmoother exits positive accel within ap1_brake_allowance(request)
  using the same normalized budget progress, so this backstop never fires. It remains as a
  last-stage safety cap before DAS_control.
  """
  def __init__(self, max_s=None):
    self.max_s = max_s
    self.overlap_s = 0.0
    self.overlap_frac = 0.0
    self.engaged = False
    self.clamped = False
    self.fire_count = 0
    self.clamped_frames = 0

  def reset(self):
    self.overlap_s = 0.0
    self.overlap_frac = 0.0
    self.engaged = False
    self.clamped = False

  def update(self, request, out, active, dt=DT_CTRL):
    """request: LongControl accel; out: the accel about to be sent. Returns the accel to send."""
    self.clamped = False
    if not (active and float(request) < 0.0 and float(out) > 0.0):
      self.overlap_s = 0.0
      self.overlap_frac = 0.0
      self.engaged = False
      return out
    self.overlap_s += dt
    if self.max_s is None:
      self.overlap_frac += dt / ap1_brake_allowance(request)
      exceeded = self.overlap_frac > 1.0 + 1e-6
    else:
      exceeded = self.overlap_s > float(self.max_s) + 1e-9
    if not exceeded:
      return out
    if not self.engaged:
      self.engaged = True
      self.fire_count += 1
      carlog.warning("AP1 brake latency guard: positive accel %.2f held at 0 after %.0f ms of braking request %.2f (count %d)",
                     float(out), self.overlap_s * 1000.0, float(request), self.fire_count)
    self.clamped = True
    self.clamped_frames += 1
    return 0.0


def ap1_jerk_limit_target(accel):
  """Jerk-field magnitude for a request, before the narrowing rate limit."""
  accel = float(accel)
  if accel <= AP1_BRAKE_BYPASS_ACCEL:
    return AP1_FULL_JERK_LIMIT
  if accel >= AP1_JERK_BLEND_START:
    return AP1_COMFORT_JERK_LIMIT
  frac = (AP1_JERK_BLEND_START - accel) / (AP1_JERK_BLEND_START - AP1_BRAKE_BYPASS_ACCEL)
  return AP1_COMFORT_JERK_LIMIT + frac * (AP1_FULL_JERK_LIMIT - AP1_COMFORT_JERK_LIMIT)


class Ap1JerkLimit:
  def __init__(self):
    self.last = AP1_FULL_JERK_LIMIT

  def update(self, accel, active, v_ego, gas_neutral=False, urgent=False, dt=DT_CTRL, fcw=False):
    """Returns (jerk_min, jerk_max) for DAS_control. accel is the request as sent."""
    if active and not gas_neutral and not fcw and v_ego < AP1_SLEW_MIN_SPEED:
      self.last = AP1_FULL_JERK_LIMIT
      return -AP1_FULL_JERK_LIMIT, AP1_LAUNCH_JERK_MAX
    if gas_neutral or urgent or not active or v_ego < AP1_SLEW_MIN_SPEED:
      target = AP1_FULL_JERK_LIMIT
    else:
      target = ap1_jerk_limit_target(accel)
    if target >= self.last:
      self.last = target
    else:
      self.last = max(target, self.last - AP1_JERK_LIMIT_NARROW_RATE * dt)
    return -self.last, self.last
