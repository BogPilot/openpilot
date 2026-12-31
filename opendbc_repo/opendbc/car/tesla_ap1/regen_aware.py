"""AP1 regen-aware early stop braking (prototype).

Goal: when a stop is known early (stopped/slow lead from radarState, or the
model's predicted stop in experimental mode), begin a gentle, regen-only
deceleration earlier instead of coasting and then braking late and hard,
which pushes the last part of the stop onto the friction brakes.

Safety rule: the output is always min(plan, early), so this module can only
ADD earlier gentle braking. It never caps, delays or reduces braking that the
planner asks for (FCW / cut-in / hard stops keep the full ACCEL_MIN path).

The real BMS max-regen limit (CAN3 0x232) is not on the comma's buses, so the
available regen power is estimated:
  * nominal 30 kW (logged regen shaft power peaked at -24..-36 kW, never limited)
  * 18 kW ceiling when the outside air (0x208 GTW_ambientTemperature) is <= 5 C
  * lowered to the measured power when DI_torqueMotor (0x108) regen plateaus
    below the request for > 0.5 s above the low-speed fade band
  * recovers toward the ceiling at 0.5 kW/s
Regen decel capacity = fade(v) * P*0.9/(m*v), m = 2100 kg. The fade comes from
a logged drive: regen torque fell from -113 Nm at 10.5 mph to -43 Nm at
5 mph and 0 at 2 mph.

References: Tinkla/Unity PCC_module.py hard-codes REGEN_DECEL_V; this replaces
the constant with a power-based estimate. File toggle (default on for AP1 Model S
and AP1 Model X; it only runs with openpilot longitudinal, which on both cars is
Disable openpilot Longitudinal Control off):
  echo 0 > /data/params_bogpilot/RegenComfortBrake   # off (retired RegenAwareStop=0 also honored)

Per-car physics (RegenCar below). The module-level constants are the AP1 Model S
values and stay exactly as tuned on the S (MODEL_S). The AP1 Model X has its own
values (MODEL_X), taken only from a real Model X drive and public specs:
  * mass 2400 kg: Model X curb weight (public spec range for the AP1-era Model X).
  * gear ratio 9.734: the X rear drive unit (the X is dual motor; the front
    unit is 9.325). With trim profiles the live rpm per m/s of each motor is
    used instead (below); these constants are the fallback.
  * wheel radius 0.372 m: the X rear motor turned 249.9 rpm per m/s on the
    drive (111.8 rpm per mph; the S constants give 265.5 per m/s), so
    r = 9.734 * 60 / (2 pi * 249.9) = 0.372 m.
    The X motor turns about 6 % slower per mph than the S.
  * nominal regen power 51.1 kW: peak front + rear regen shaft power on the drive was
    71.6 kW (rear only 49 kW). The S uses 30 kW against its 42 kW peak (0.71); the
    same fraction of 71.6 kW is 51.1 kW.
  * cold ceiling 18 kW: the S value, kept. The X drive was 25-29 C only, so there
    is no X cold-weather data; 18 kW is lower than the X nominal (safe side).
  * low-speed fade: X pedal-off regen torque relative to its -124 Nm plateau was
    0.07 at 0.5-1.0 m/s, 0.43 at 2.0-2.5 m/s, 0.90 at 3.5-4.0 m/s and 1.0 from
    4.5 m/s: FADE 0.6 / 2.25 / 4.5 m/s -> 0 / 0.43 / 1.0 (at or below the data).
  * decel cap 1.35 m/s^2: the -124 Nm rear regen torque ceiling * 9.734 / 0.372 m /
    2400 kg. DI_torqueMotor (0x108) is the rear drive unit only (the front
    unit carries roughly 20-34 % of X regen and is not read); the X drive's measured
    pedal-off decel (up to about 2.0 m/s^2) was higher than that, so the cap and
    the torque-based limit check sit on the safe side (they assume less regen).
  * limit check only above 4.5 m/s, the top of the X fade band (S: 4.7).
Trim profiles (trims.py, built by regen_car(fingerprint, profile)): the mass is the
picked trim's Tesla curb weight + 136 kg (Auto keeps 2100 kg S / 2400 kg X), the
regen decel uses the live rpm per m/s of each motor (G / r = k * 2 pi / 60) instead of
the fixed ratio and radius, and on a dual-motor car the front motor (0x186) is summed
into the decel, the regen power and the limit check. A dual-motor S uses 53.1 kW
front + rear (measured) x 30 / 42 = 37.9 kW nominal; a single-motor S keeps 30 kW.
The X values are provisional: few Model X logs so far (the X drives logged were
stock cruise or manual). A second X drive
(stock cruise, up to 35 mph) agrees: 250.3 rpm per m/s (r = 0.371 m), regen
torque floor -126 Nm, regen peak 43 kW at those lower speeds. Retune from the
X drives with openpilot longitudinal engaged as more are logged.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from opendbc.car.tesla_ap1 import tesla_tuning as _tt   # Settings > Vehicle > Tesla Tuning (shipped value unless saved)
from opendbc.car.tesla_ap1 import regen_brake as _rb

MASS_KG = 2100.0
ETA = 0.9
GEAR_RATIO = 9.73
WHEEL_RADIUS_M = 0.35

P_NOMINAL_KW = 30.0
P_COLD_KW = 18.0
P_MIN_KW = 10.0
COLD_AMBIENT_C = 5.0
P_RECOVER_KW_S = 0.5

# Low-speed regen fade (m/s -> fraction of capacity).
FADE_BP = [0.9, 2.2, 4.7]
FADE_V = [0.0, 0.38, 1.0]
A_CAP_MAX = 1.6           # never assume more regen decel than seen (~1.5 m/s^2)

# Gentle target band (m/s^2, positive = decel).
A_GENTLE_MIN = 0.6
A_GENTLE_MAX = 1.0
A_GENTLE_FLOOR = 0.3      # at highway speed 30 kW is only ~0.5 m/s^2
GENTLE_FRAC = _tt.get("StopShaperGentleFrac", 0.9)         # stay a bit below estimated capacity
ONSET_FRAC = _tt.get("StopShaperOnsetFrac", 0.85)          # start when profile_distance reaches this x stop distance
RELEASE_FRAC = 0.4        # hysteresis for stop profile
MIN_SPEED = 1.0           # m/s, below this the planner's stopping logic owns it
MIN_SPEED_TAPER = 2.0     # m/s, ease stop request smoothly to 0 down to MIN_SPEED (no release notch)

# Merged lead regen kinematics, hysteresis & gentle onset ramp.
STOP_DISTANCE = 6.0       # m, matches long_mpc.STOP_DISTANCE
A_ONSET_MIN = 0.08        # m/s^2, engage when required decel reaches this
A_RELEASE_MIN = 0.03      # m/s^2, release hysteresis (zero-linger when lead clears)
CLOSING_ON = 0.5          # m/s, moving lead closing speed to engage
CLOSING_OFF = 0.2         # m/s, moving lead closing speed hysteresis
MARGIN = 1.05             # small kinematic margin, capped at regen limit
EPS = 1.0                 # m, moving-lead space floor
STOP_EPS = 0.5            # m, stop-distance floor
LEAD_V_TAU = 1.0          # s, moving lead speed low-pass time constant
BRAKING_CAM_PROB = 0.80   # minimum camera lead prob to corroborate a radar-decelerating lead
BRAKING_CAM_PROB_OFF = 0.65  # hysteresis release on camera lead prob while braking-lead regen is active
BRAKING_A_ON = -0.50      # m/s^2, radar aLeadK to enter corroborated braking-lead regen path
BRAKING_A_OFF = -0.25     # m/s^2, hysteresis release for corroborated braking-lead regen path
BRAKING_A_LEAD_MAX = 3.5  # m/s^2, conservative clamp on lead decel magnitude for stop projection
BRAKING_A_REQ_ON = 0.25   # m/s^2, minimum projected decel to start braking-lead regen
BRAKING_A_REQ_OFF = 0.10  # m/s^2, hysteresis release on projected decel
BRAKING_V_LEAD_MARGIN = 1.5  # m/s, ignore a much faster lead pulling away that taps brakes
BRAKING_REGEN_MAX = 1.85  # m/s^2, ceiling for pure-regen braking-lead path
BRAKING_JERK_MIN = 1.2    # m/s^3, minimum onset jerk for corroborated braking lead
BRAKING_JERK_MAX = 1.5    # m/s^3, maximum onset jerk for corroborated braking lead
BRAKING_JERK_BASE = 1.0   # m/s^3, base before scaling by lead decel magnitude
BRAKING_JERK_SLOPE = 0.25 # (m/s^3) per (m/s^2) of lead decel magnitude
ONSET_JERK = _tt.get("StopShaperOnsetJerk", 0.6)          # m/s^3, ramp lead regen braking in smoothly
RELEASE_JERK = 2.0        # m/s^3, prompt easing while active; releasing to None is immediate
STOP_LOST_HOLD_S = 0.15   # s, brief hold (3 ticks at 20 Hz) to bridge stop-target dropouts without chatter
RADAR_BRIDGE_HOLD_S = 0.75  # s, bounded bridge when radar flickers off while vision still tracks stopped lead
RADAR_STOP_CONFIRM_S = 0.20 # s, confirmation before starting early slowdown on a distant radar stopped lead

LIMIT_MIN_SPEED = 4.7     # only judge limiting above the fade band
LIMIT_MARGIN = 0.2        # m/s^2
LIMIT_TIME_S = 0.5

LEAD_STOPPED_SPEED = 1.5  # m/s, enter stopped-lead state at or below this speed
LEAD_MOVING_SPEED = 2.0   # m/s, exit stopped-lead state at or above this speed (hysteresis)
MODEL_STOP_SPEED = 0.5



@dataclass(frozen=True)
class RegenCar:
  """Car physics for the regen estimate (see the module doc for where each value comes from)."""
  mass_kg: float
  gear_ratio: float
  wheel_radius_m: float
  p_nominal_kw: float
  p_cold_kw: float
  fade_bp: tuple[float, ...]
  fade_v: tuple[float, ...]
  a_cap_max: float
  limit_min_speed: float
  # Trim profiles (trims.py): measured motor rpm per m/s replaces gear_ratio / wheel_radius_m when set (G / r = k * 2 pi / 60),
  # and the front motor (0x186) adds its share on a dual-motor car. None keeps the fixed constants above.
  rpm_per_ms: float | None = None
  front_rpm_per_ms: float | None = None


# AP1 Model S: exactly the module constants above (unchanged).
MODEL_S = RegenCar(MASS_KG, GEAR_RATIO, WHEEL_RADIUS_M, P_NOMINAL_KW, P_COLD_KW, tuple(FADE_BP), tuple(FADE_V), A_CAP_MAX,
                   LIMIT_MIN_SPEED)

# AP1 Model X: from a real Model X drive and public specs only (module doc).
MODELX_MASS_KG = 2400.0
MODELX_GEAR_RATIO = 9.734                     # X rear drive unit (front 9.325 is not used: 0x108 is the rear motor)
MODELX_RPM_PER_MS = 249.9                     # measured DI_motorRPM / vEgo on the X drive (p5 249.0, p95 251.8)
MODELX_WHEEL_RADIUS_M = round(MODELX_GEAR_RATIO * 60.0 / (2.0 * math.pi * MODELX_RPM_PER_MS), 3)   # 0.372
MODELX_REAR_REGEN_PEAK_KW = 49.0              # measured peak REAR motor (0x108) regen shaft power on the X drive
# Front + rear (0x186 + 0x108): the X is always dual motor, and the shaper now sums both motors (trims.DUAL_REGEN_PEAK_KW, 71.6 kW
# measured on the X drive). This supersedes the rear-only 49 kW. The nominal keeps the S fraction (30 of 42).
MODELX_REGEN_PEAK_KW = 71.6
MODELX_P_NOMINAL_KW = round(MODELX_REGEN_PEAK_KW * P_NOMINAL_KW / 42.0, 1)                              # 51.1
MODELX_REGEN_TORQUE_NM = 124.0                # measured regen torque ceiling on the X drive
MODELX_A_CAP_MAX = round(MODELX_REGEN_TORQUE_NM * MODELX_GEAR_RATIO / MODELX_WHEEL_RADIUS_M / MODELX_MASS_KG, 2)   # 1.35
MODEL_X = RegenCar(MODELX_MASS_KG, MODELX_GEAR_RATIO, MODELX_WHEEL_RADIUS_M, MODELX_P_NOMINAL_KW, P_COLD_KW,
                   (0.6, 2.25, 4.5), (0.0, 0.43, 1.0), MODELX_A_CAP_MAX, 4.5)


def regen_car(fingerprint, profile=None) -> RegenCar:
  """MODEL_X for the AP1 Model X, MODEL_S for everything else (only the S and the X ever run the shaper).

  With a trims.Profile: the trim mass (Tesla curb weight + 136 kg, or the base mass with Auto), the rpm per m/s seeds of
  each motor, and on a dual-motor S the front + rear nominal regen (the measured dual peak x 30 / 42). A single-motor S
  keeps the 30 kW nominal."""
  # AP2 / AP2.5 Model X uses the AP1 Model X car; AP2 / AP2.5 Model S uses the AP1 Model S car.
  base = MODEL_X if str(fingerprint) in ("TESLA_AP1_MODELX", "TESLA_AP2_MODELX") else MODEL_S
  if profile is None:
    return base
  p_nominal = base.p_nominal_kw
  if base is MODEL_S and getattr(profile, "regen_peak_kw", None):
    p_nominal = round(float(profile.regen_peak_kw) * P_NOMINAL_KW / 42.0, 1)
  rear_k = _pos(getattr(profile, "rear_rpm_per_ms", None))
  front_k = _pos(getattr(profile, "front_rpm_per_ms", None))
  legacy_k = base.gear_ratio * 60.0 / (2.0 * math.pi * base.wheel_radius_m)
  if (float(profile.mass_kg) == base.mass_kg and p_nominal == base.p_nominal_kw and front_k is None
      and (rear_k is None or abs(rear_k - legacy_k) < 1e-6)):
    return base                       # nothing new known (Auto, layout not detected yet): exactly the old car
  return replace(base, mass_kg=float(profile.mass_kg), p_nominal_kw=p_nominal, rpm_per_ms=rear_k, front_rpm_per_ms=front_k)


def _pos(x) -> float | None:
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) and x > 0.0 else None


def _torque(x) -> float | None:
  """A usable motor torque (Nm): finite and not the 0x108 / 0x186 SNA (-1024 Nm)."""
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) and x > -1024.0 else None


def wheel_factor(car: RegenCar, rpm_per_ms=None, front: bool = False) -> float:
  """G / r (1/m) of a motor: the live rpm per m/s when given, else the car's seed, else the fixed gear ratio / radius."""
  k = _pos(rpm_per_ms)
  if k is None:
    k = car.front_rpm_per_ms if front else car.rpm_per_ms
  if k is None:
    return car.gear_ratio / car.wheel_radius_m
  return k * 2.0 * math.pi / 60.0


def regen_aware_enabled(fingerprint, stored: str | None = None) -> bool:
  """AP1 and AP2 Model S/X: controlled by RegenComfortBrake (retiring RegenAwareStop)."""
  from opendbc.car.tesla_ap1.values import CAR
  if fingerprint not in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX):
    return False
  return _rb.regen_comfort_brake_enabled(fingerprint, stored=stored)

def fade(v: float, car: RegenCar = MODEL_S) -> float:
  return float(np.interp(v, car.fade_bp, car.fade_v))


def regen_capacity(v: float, p_kw: float, car: RegenCar = MODEL_S) -> float:
  """Estimated regen-only decel (m/s^2, positive) at speed v."""
  power = p_kw * 1000.0 * ETA / (car.mass_kg * max(v, 0.5))
  return fade(v, car) * min(car.a_cap_max, power)


def regen_decel_from_torque(motor_torque_nm: float, car: RegenCar = MODEL_S, front_torque_nm=None, rpm_per_ms=None,
                            front_rpm_per_ms=None) -> float:
  """Positive decel produced by negative motor torque: the rear motor, plus the front motor (0x186) when given."""
  rear = _torque(motor_torque_nm)
  decel = 0.0 if rear is None else max(0.0, -rear) * wheel_factor(car, rpm_per_ms)
  front = _torque(front_torque_nm)
  if front is not None:
    decel += max(0.0, -front) * wheel_factor(car, front_rpm_per_ms, front=True)
  return decel / car.mass_kg


def regen_power_kw(motor_torque_nm: float, motor_rpm: float, front_torque_nm=None, front_rpm=None) -> float:
  """Positive regen shaft power (kW): rear, plus the front motor when given (each motor's torque x its own rpm)."""
  total = 0.0
  for tq, rpm in ((motor_torque_nm, motor_rpm), (front_torque_nm, front_rpm)):
    tq, rpm = _torque(tq), _finite_rpm(rpm)
    if tq is None or rpm is None:
      continue
    total += max(0.0, -(tq * rpm * 2.0 * math.pi / 60.0 / 1000.0))
  return total


def _finite_rpm(x) -> float | None:
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) and x > -32768.0 else None


class RegenPowerEstimator:
  def __init__(self, p_kw: float | None = None, car: RegenCar = MODEL_S):
    self.car = car
    self.p_kw = car.p_nominal_kw if p_kw is None else p_kw
    self.limit_t = 0.0
    self.limited = False
    self._observed_kw = 0.0

  def ceiling(self, ambient_c) -> float:
    if ambient_c is not None and ambient_c <= COLD_AMBIENT_C:
      return self.car.p_cold_kw
    return self.car.p_nominal_kw

  def update(self, v, req_accel, motor_torque_nm, motor_rpm, ambient_c, dt, front_torque_nm=None, front_rpm=None,
             rpm_per_ms=None, front_rpm_per_ms=None):
    """front_*: the 0x186 front motor on a dual-motor car (None or NaN = single motor); rpm_per_ms: live rpm per m/s."""
    ceil = self.ceiling(ambient_c)
    req_decel = -req_accel
    front_tq = _torque(front_torque_nm)
    a_meas = regen_decel_from_torque(motor_torque_nm, self.car, front_tq, rpm_per_ms, front_rpm_per_ms)
    rear_tq = _torque(motor_torque_nm)
    regen_now = (rear_tq is not None and rear_tq < 0) or (front_tq is not None and front_tq < 0)
    plateau = (v > self.car.limit_min_speed and req_decel > 0.3 and req_decel > a_meas + LIMIT_MARGIN
               and regen_now)
    self.limit_t = self.limit_t + dt if plateau else 0.0
    self.limited = self.limit_t > LIMIT_TIME_S
    if self.limited:
      measured = regen_power_kw(motor_torque_nm, motor_rpm, front_tq, front_rpm) / ETA
      self.p_kw = max(P_MIN_KW, min(self.p_kw, measured))
      self._observed_kw = min(self._observed_kw, self.p_kw)
    else:
      if regen_now and v > self.car.limit_min_speed:
        measured = regen_power_kw(motor_torque_nm, motor_rpm, front_tq, front_rpm) / ETA
        if measured > self._observed_kw:
          self._observed_kw = min(self.car.p_nominal_kw, measured)
      eff_ceil = min(self.car.p_nominal_kw, max(ceil, self._observed_kw))
      if self._observed_kw > self.p_kw:
        self.p_kw = min(eff_ceil, self._observed_kw)
      else:
        self.p_kw = min(eff_ceil, self.p_kw + P_RECOVER_KW_S * dt)
      self.p_kw = min(self.p_kw, eff_ceil)
    return self.p_kw


def lead_stop_distance(lead_status, d_rel, v_lead, stop_gap):
  """Distance (m) to where ego should stop behind a stopped/slow lead, else None."""
  if not lead_status or v_lead > LEAD_STOPPED_SPEED:
    return None
  return max(0.0, d_rel - stop_gap)


def model_stop_distance(positions_x, velocities_x):
  """First predicted position where model speed falls below MODEL_STOP_SPEED."""
  if positions_x is None or len(positions_x) < 2 or len(velocities_x) != len(positions_x):
    return None
  for x, vv in zip(positions_x, velocities_x, strict=False):
    if vv < MODEL_STOP_SPEED:
      return max(0.0, float(x))
  return None


def gentle_target(v: float, p_kw: float, car: RegenCar = MODEL_S) -> float:
  cap = regen_capacity(v, p_kw, car)
  g = min(A_GENTLE_MAX, GENTLE_FRAC * cap)
  if cap >= A_GENTLE_MIN / GENTLE_FRAC:
    g = max(g, A_GENTLE_MIN)
  return max(A_GENTLE_FLOOR, g)


A_TAIL = 0.5              # m/s^2, gentle tail inside the regen fade band


def profile_decel(v: float, p_kw: float, car: RegenCar = MODEL_S) -> float:
  """Regen-shaped decel for speed v: follow the gentle regen-only target above the
  fade band, ease to A_TAIL inside it (where regen fades and friction would take over)."""
  bp = car.fade_bp
  if v >= bp[-1]:
    return gentle_target(v, p_kw, car)
  g_top = gentle_target(bp[-1], p_kw, car)
  frac = (v - bp[0]) / (bp[-1] - bp[0])
  return float(np.interp(frac, [0.0, 1.0], [min(A_TAIL, g_top), g_top]))


def profile_distance(v: float, p_kw: float, n: int = 24, car: RegenCar = MODEL_S) -> float:
  """Distance to stop from v following profile_decel (integral of u/a(u) du)."""
  if v <= 0.0:
    return 0.0
  us = np.linspace(0.0, v, n + 1)
  integrand = [u / max(profile_decel(u, p_kw, car), 0.05) for u in us]
  du = v / n
  return float(du * (sum(integrand) - 0.5 * (integrand[0] + integrand[-1])))


def moving_lead_decel(v_ego: float, v_lead: float, d_rel: float, t_follow: float) -> float:
  """Constant decel (m/s^2, >= 0) to match v_lead at the stock following gap. inf when there is no room."""
  v_close = v_ego - v_lead
  if v_close <= 0.0:
    return 0.0
  space = d_rel - (t_follow * max(v_lead, 0.0) + STOP_DISTANCE)
  return v_close * v_close / (2.0 * max(space, EPS)) if space > 0.0 else math.inf


def braking_lead_decel(v_ego: float, v_lead: float, a_lead: float, d_rel: float) -> float:
  """Steady decel (m/s^2, >= 0) to stop behind a decelerating lead at STOP_DISTANCE, projecting its stop distance
  from (v_lead, a_lead) with a conservative clamp on |a_lead|."""
  if v_ego <= 0.0 or not math.isfinite(a_lead) or a_lead >= -0.05:
    return 0.0
  v_l = max(float(v_lead), 0.0)
  a_l = min(-float(a_lead), BRAKING_A_LEAD_MAX)
  x_lead_stop = float(d_rel) + (v_l * v_l) / (2.0 * a_l)
  space = x_lead_stop - STOP_DISTANCE
  return (v_ego * v_ego) / (2.0 * max(space, EPS)) if space > 0.0 else math.inf


class LeadRegenController:
  """Merged AP1/AP2 lead regen candidate: returns a_regen (float <= 0) or None for min() arbitration.

  Kinematics:
    * Radar-confirmed lead (stopped/slow or moving): one shared full-space steady-decel law
      moving_lead_decel(v_ego, v_target, d_rel, t_follow), using v_target = 0 for stopped/slow leads
      (v_lead <= LEAD_STOPPED_SPEED) and low-pass filtered v_lead for moving leads.
      - Stopped/slow radar lead: engages immediately once required decel >= A_ONSET_MIN (no wait),
        holds steady decel within regen, and continues evenly past the regen edge up to -3.5 m/s^2
        when more is needed (friction brakes cover the steady excess instead of a late surge).
        Tapers smoothly to 0 between MIN_SPEED_TAPER and MIN_SPEED (no release notch) and releases
        immediately (0 s linger) when the lead pulls away or clears.
      - Moving radar lead: capped at -profile_decel(v_ego, p_kw) so high demand holds at the regen
        limit. Releases immediately (0 s linger) when the lead clears or gap recovers.
    * Vision-only stopped lead or Experimental Mode model-predicted stop: cautious ONSET_FRAC
      stop profile (profile_distance / d) with a brief STOP_LOST_HOLD_S (0.15 s) dropout bridge.
    * Gentle onset ramp at ONSET_JERK (StopShaperOnsetJerk, default 0.6 m/s^3) prevents abrupt
      engagement or single-tick hard-brake steps. Output competes in lowest-wins min() so stock
      braking is never reduced.
  """
  def __init__(self, car: RegenCar = MODEL_S):
    self.car = car
    self.reset()

  def reset(self):
    self.active = False
    self.stop_active = False
    self.radar_stop_active = False
    self.cautious_active = False
    self.move_active = False
    self.braking_active = False
    self.lead_stopped_state = False
    self.v_lead_f: float | None = None
    self.track_id: int | None = None
    self.a_req = 0.0
    self.a_limit = 0.0
    self.a_out = 0.0
    self.radar_confirm_t = 0.0
    self.radar_stop_lost_t = 0.0
    self.radar_bridge_t = 0.0
    self.radar_stop_d_rel = 0.0
    self.stop_lost_t = 0.0
    self.stop_src = ""
    self.last_output: float | None = None
    self.source = ""

  def _lead_speed(self, lead, dt: float) -> float:
    tid = int(getattr(lead, "radarTrackId", -1))
    v_raw = float(lead.vLead)
    if self.v_lead_f is None or tid != self.track_id:
      self.v_lead_f = v_raw
      self.track_id = tid
    else:
      alpha = dt / (LEAD_V_TAU + dt)
      self.v_lead_f += alpha * (v_raw - self.v_lead_f)
    return self.v_lead_f

  def _hysteresis(self, req: float, active: bool) -> bool:
    if req <= 0.0:
      return False
    return req >= A_RELEASE_MIN if active else req >= A_ONSET_MIN

  def update(self, v_ego: float, p_kw: float, dt: float, *, lead=None, t_follow: float = 1.45,
             model_stop_dist: float | None = None, a_regen_cap: float | None = None,
             a_prev: float | None = None) -> float | None:
    if not math.isfinite(v_ego) or v_ego <= MIN_SPEED or not math.isfinite(p_kw):
      self.reset()
      return None

    dt_eff = max(float(dt), 0.0)
    a_limit = profile_decel(v_ego, p_kw, self.car)
    self.a_limit = a_limit
    taper = min(1.0, max(0.0, (v_ego - MIN_SPEED) / (MIN_SPEED_TAPER - MIN_SPEED)))

    lead_ok = lead is not None and bool(getattr(lead, "present", getattr(lead, "status", False)))
    lead_radar = lead_ok and bool(getattr(lead, "radar", False))
    lead_v = float(lead.vLead) if lead_ok else 0.0
    if lead_ok:
      was_stopped = self.lead_stopped_state or self.radar_stop_active or self.cautious_active
      self.lead_stopped_state = lead_v < LEAD_MOVING_SPEED if was_stopped else lead_v <= LEAD_STOPPED_SPEED
    else:
      self.lead_stopped_state = False
    lead_stopped = self.lead_stopped_state

    # 1) Unified radar-confirmed lead (stopped/slow or moving): steady full-space decel law
    radar_cmd: float | None = None
    radar_src = ""
    req_radar = 0.0
    onset_jerk = ONSET_JERK
    if lead_radar and lead_stopped:
      self.v_lead_f = None
      self.track_id = None
      was_moving = self.move_active or self.braking_active
      self.move_active = False
      self.braking_active = False
      self.radar_stop_lost_t = 0.0
      self.radar_bridge_t = 0.0
      d_rel = float(lead.dRel)
      req_radar = moving_lead_decel(v_ego, 0.0, d_rel, float(t_follow))
      if self._hysteresis(req_radar, self.radar_stop_active):
        if self.radar_stop_active or was_moving or self.cautious_active:
          self.radar_stop_active = True
          self.radar_confirm_t = RADAR_STOP_CONFIRM_S
        else:
          d_stop = max(d_rel - STOP_DISTANCE, STOP_EPS)
          if (profile_distance(v_ego, p_kw, car=self.car) / d_stop) >= ONSET_FRAC:
            self.radar_stop_active = True
            self.radar_confirm_t = RADAR_STOP_CONFIRM_S
          else:
            self.radar_confirm_t += dt_eff
            if self.radar_confirm_t >= RADAR_STOP_CONFIRM_S - 1e-9:
              self.radar_stop_active = True
      else:
        self.radar_stop_active = False
        self.radar_confirm_t = 0.0
      if self.radar_stop_active:
        self.radar_stop_d_rel = d_rel
        radar_cmd = -min(req_radar * MARGIN, 3.5) * taper
        radar_src = "stopped_lead"
    elif lead_radar:
      self.radar_stop_active = False
      self.radar_confirm_t = 0.0
      self.radar_stop_lost_t = 0.0
      self.radar_bridge_t = 0.0
      v_lead_f = self._lead_speed(lead, dt_eff)
      closing_min = CLOSING_OFF if self.move_active else CLOSING_ON
      if v_ego - v_lead_f >= closing_min and math.isfinite(t_follow):
        req_radar = moving_lead_decel(v_ego, v_lead_f, float(lead.dRel), float(t_follow))
        self.move_active = self._hysteresis(req_radar, self.move_active)
        if self.move_active:
          radar_cmd = -min(req_radar * MARGIN, a_limit)
          radar_src = "closing_lead"
      else:
        self.move_active = False

      # Radar + camera corroborated braking lead: use radard Kalman vLeadK and aLeadK directly (sustained decel, no exp decay).
      v_lead_k = float(getattr(lead, "vLeadK", lead.vLead))
      a_lead_raw = float(getattr(lead, "aLeadK", 0.0))
      cam_prob = float(getattr(lead, "modelProb", 0.0))
      a_thresh = BRAKING_A_OFF if self.braking_active else BRAKING_A_ON
      req_thresh = BRAKING_A_REQ_OFF if self.braking_active else BRAKING_A_REQ_ON
      cam_thresh = BRAKING_CAM_PROB_OFF if self.braking_active else BRAKING_CAM_PROB
      if (math.isfinite(v_lead_k) and math.isfinite(a_lead_raw) and math.isfinite(cam_prob)
          and cam_prob >= cam_thresh and a_lead_raw <= a_thresh
          and v_lead_k <= v_ego + BRAKING_V_LEAD_MARGIN):
        req_brk = braking_lead_decel(v_ego, v_lead_k, a_lead_raw, float(lead.dRel))
        self.braking_active = req_brk >= req_thresh
        if self.braking_active:
          cap_pwr = regen_capacity(v_ego, p_kw, self.car)
          if a_regen_cap is not None and math.isfinite(a_regen_cap) and a_regen_cap > 0.0:
            brk_cap = min(float(a_regen_cap), BRAKING_REGEN_MAX)
            if p_kw < self.car.p_nominal_kw - 0.5:
              brk_cap = min(brk_cap, cap_pwr)
          else:
            brk_cap = min(cap_pwr, BRAKING_REGEN_MAX)
          brk_cmd = -min(req_brk * MARGIN, brk_cap) * taper
          if radar_cmd is None or brk_cmd < radar_cmd:
            radar_cmd = brk_cmd
            radar_src = "braking_lead"
            req_radar = req_brk
            onset_jerk = float(np.clip(BRAKING_JERK_BASE + BRAKING_JERK_SLOPE * (-a_lead_raw),
                                       BRAKING_JERK_MIN, BRAKING_JERK_MAX))
      else:
        self.braking_active = False
    else:
      self.v_lead_f = None
      self.track_id = None
      self.move_active = False
      self.braking_active = False
      self.radar_confirm_t = 0.0
      if self.radar_stop_active and self.a_out < 0.0:
        if lead_ok and lead_v < v_ego and float(lead.dRel) <= self.radar_stop_d_rel + 25.0:
          self.radar_stop_lost_t = 0.0
          self.radar_bridge_t += dt_eff
          if self.radar_bridge_t <= RADAR_BRIDGE_HOLD_S + 1e-9:
            radar_cmd = self.a_out
            radar_src = "stopped_lead"
          else:
            self.radar_stop_active = False
            self.radar_bridge_t = 0.0
        elif not lead_ok:
          self.radar_stop_lost_t += dt_eff
          if self.radar_stop_lost_t <= STOP_LOST_HOLD_S + 1e-9:
            radar_cmd = self.a_out
            radar_src = "stopped_lead"
          else:
            self.radar_stop_active = False
            self.radar_stop_lost_t = 0.0
            self.radar_bridge_t = 0.0
        else:
          self.radar_stop_active = False
          self.radar_stop_lost_t = 0.0
          self.radar_bridge_t = 0.0
      else:
        self.radar_stop_active = False
        self.radar_stop_lost_t = 0.0
        self.radar_bridge_t = 0.0

    # 2) Vision-only stopped lead or Experimental Mode model-predicted stop: cautious ONSET_FRAC profile
    stop_dist: float | None = None
    stop_src = ""
    if lead_ok and not lead_radar:
      d_lead_stop = lead_stop_distance(True, float(lead.dRel), lead_v, STOP_DISTANCE)
      if d_lead_stop is not None:
        stop_dist = d_lead_stop
        stop_src = "stopped_lead"
    if model_stop_dist is not None and math.isfinite(model_stop_dist):
      d_mod = float(model_stop_dist)
      if stop_dist is None or d_mod < stop_dist:
        stop_dist = d_mod
        stop_src = "model_stop"

    cautious_cmd: float | None = None
    req_cautious = 0.0
    if stop_dist is not None:
      self.stop_lost_t = 0.0
      d = max(stop_dist, STOP_EPS)
      d_prof = profile_distance(v_ego, p_kw, car=self.car)
      ratio = d_prof / d
      req_cautious = a_limit * ratio
      if not self.cautious_active and ratio >= ONSET_FRAC:
        self.cautious_active = True
      elif self.cautious_active and ratio < RELEASE_FRAC:
        self.cautious_active = False
      if self.cautious_active:
        cautious_cmd = -min(req_cautious, 3.5) * taper
        self.stop_src = stop_src
      else:
        self.stop_src = ""
    elif self.cautious_active and self.a_out < 0.0 and not (lead_ok and not lead_stopped):
      self.stop_lost_t += dt_eff
      if self.stop_lost_t <= STOP_LOST_HOLD_S + 1e-9:
        cautious_cmd = self.a_out
        stop_src = self.stop_src
      else:
        self.cautious_active = False
        self.stop_src = ""
    else:
      self.cautious_active = False
      self.stop_lost_t = 0.0
      self.stop_src = ""

    self.stop_active = self.radar_stop_active or self.cautious_active

    # Combine: strongest (most negative) active request wins
    raw_cmd: float | None = None
    src = ""
    a_req = max(req_radar, req_cautious)
    if radar_cmd is not None and (cautious_cmd is None or radar_cmd <= cautious_cmd):
      raw_cmd = radar_cmd
      src = radar_src
      a_req = req_radar
    elif cautious_cmd is not None:
      raw_cmd = cautious_cmd
      src = stop_src
      a_req = req_cautious

    self.a_req = a_req
    if raw_cmd is None or not math.isfinite(raw_cmd) or raw_cmd >= 0.0:
      if self.active and self.a_out < -1e-3:
        self.a_out = min(0.0, self.a_out + RELEASE_JERK * dt_eff)
        if self.a_out < -1e-3:
          self.last_output = self.a_out
          return self.a_out
      self.a_out = 0.0
      self.active = False
      self.source = ""
      self.last_output = None
      return None

    # Seed from a_prev on onset only within [-a_limit, 0.0]:
    # - Never seed above 0.0, so stop/lead braking starts immediately on tick 1 (Ap1AccelSmoother ramps positive->negative on 0x2b9).
    # - Never seed below -a_limit (or raw_cmd), so regen never latches deep MPC friction braking (-3.5 m/s^2) into standstill.
    if not self.active:
      if a_prev is not None and math.isfinite(float(a_prev)):
        self.a_out = min(0.0, max(raw_cmd, -a_limit, float(a_prev)))
      else:
        self.a_out = 0.0

    # Gentle onset ramp (StopShaperOnsetJerk or braking onset jerk); prompt easing while active.
    if raw_cmd < self.a_out:
      self.a_out = max(raw_cmd, self.a_out - onset_jerk * dt_eff)
    elif taper < 1.0:
      self.a_out = raw_cmd
    else:
      self.a_out = min(raw_cmd, self.a_out + RELEASE_JERK * dt_eff)

    if self.a_out >= 0.0:
      self.a_out = 0.0
      self.active = False
      self.source = ""
      self.last_output = None
      return None

    self.active = True
    self.source = src
    self.last_output = self.a_out
    return self.a_out
