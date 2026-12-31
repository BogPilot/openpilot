"""Curve speed planner: one first-principles curve accel request on the legacy Tesla planner (AP1 Model S and X with
openpilot longitudinal, Pre-AP with a calibrated pedal).

1. One speed envelope of limiting points ahead, as (distance m, curve speed m/s):
   * Vision: each model path node, 3-node median filtered lateral accel, skipping nodes < MIN_NODE_SPEED.
   * Map (mapd v2 mapdExtendedOut.path): real distances and curvatures out to MAP_HORIZON_M.
   Both use one lateral limit a_lat = min(learned cornering limit, CurveMaxLatAccel), with optional continuous
   curvature-space blending and Increase Curve Target Speed (0..15 %).
2. One kinematic law: predict state after tau = longitudinalActuatorDelay:
     v_pred = max(v_ego + a_ego * tau, 0.1)
     d_pred = max(d - v_ego * tau - 0.5 * a_ego * tau^2, 1.0)
     a_req = min_i((v_c,i^2 - v_pred^2) / (2 * d_pred,i))
   Engage once a_req <= -a_start (0.35 m/s^2 flat, shifted later uphill by pitch). Once engaged, follow a_req
   continuously through curve entry (no planner-side feather, no gap before entry) and hold v_c inside the curve
   until the limiting points pass. Release immediately after (None): zero exit hold, zero no-raise latch.
3. Braking limits: normal approaches stay within CurveMaxDecel (AP1, default -1.2 m/s^2) or pedal_curve_floor
   (Pre-AP). On AP1 only, confirmed curves (map-backed or multi-frame vision-confirmed) may exceed CurveMaxDecel
   down to A_URGENT_MIN (-2.5 m/s^2).
4. One output: a_curve (float | None) competes directly in LongitudinalPlanner's lowest-wins min() alongside
   a_mpc and a_cruise. v_cruise is never lowered for curves.

Identical under every Deceleration Profile (Standard, Eco, Eco+). Panda safety is not touched.
Units: m, m/s, m/s^2, m/s^3, s.
"""
from __future__ import annotations

import math

import numpy as np

from opendbc.car.tesla_ap1 import tesla_tuning as _tt   # Settings > Vehicle > Tesla Tuning (shipped value unless saved)

TESLA_CSC_MAX_LAT_ACCEL = _tt.get("CurveMaxLatAccel", 2.0)   # m/s^2, cap on the learned cornering limit
CURVE_TARGET_SPEED_INCREASE = _tt.get("CurveTargetSpeedIncrease", 0.0)
TARGET_SPEED_INCREASE_MAX = 15.0   # %, same top as the Tesla Tuning row

# Curve blend and lift (vision + mapd v2 in curvature space, then lifted once by Increase Curve Target Speed).
CURVE_BLEND_LIFT = True
TESLA_COMFORT_LAT_ACCEL = 2.65    # m/s^2 (about 0.27 g), comfort lat accel cap (allows full 0..15 % lift at 2.0 m/s^2)
BLEND_SIGMA_K = 0.50              # relative curvature disagreement scale (|k_vis - k_map| / max(k_vis, k_map))
BLEND_D_NEAR = 60.0               # m, full near vision weight (BLEND_W_NEAR) at or below this distance
BLEND_D_FAR = 180.0               # m, far vision weight (BLEND_W_FAR) at or above this distance (smoothstep between)
BLEND_W_NEAR = 1.0                # camera curvature weight when near
BLEND_W_FAR = 0.4                 # camera curvature weight when far
BLEND_MAX_OVERSHOOT = 1.15        # lifted target is at most 15 % above the conservative (tighter-curvature) speed
BLEND_SOURCE_HOLD_S = 0.15        # s (3 ticks at 20 Hz), brief hold when one source drops out while the other stays active
BLEND_RATE_UP = 4.0               # m/s^2, max upward target speed slew rate (0.20 m/s per 50 ms tick)
BLEND_RATE_DOWN = 8.0             # m/s^2, max downward target speed slew rate (0.40 m/s per 50 ms tick)
BLEND_SLEW_HEADROOM = 3.0         # m/s above v_ego from which downward slew starts after straight-road high targets
MAP_SPEED_FLOOR = 5.0             # m/s (matches bogpilot_csc.CRUISING_SPEED), applied to map points AFTER the increase

A_MIN = _tt.get("CurveMaxDecel", -1.2)    # m/s^2, fallback regen braking limit / user gentler cap
A_MIN_SHIPPED = -1.2                      # m/s^2, shipped CurveMaxDecel
A_URGENT_MIN = -2.5                       # m/s^2, legacy urgent reference (kept for compatibility)
A_FRICTION_CAP = -3.0                     # m/s^2, conservative hard cap on curve friction request (a_curve only; inside panda -3.52)
A_REGEN_PLATFORM_MIN = -2.0               # m/s^2, max assumed regen magnitude on AP1
A_REGEN_PLATFORM_MAX = -0.5               # m/s^2, min regen magnitude above low-speed fade
A_REGEN_MARGIN = 1.05                     # soft regen edge multiplier before friction blend begins
A_REGEN_OBS_MIN_DECEL = 0.4               # m/s^2, min pure-regen decel to update observed peak
A_REGEN_RISE_TAU_S = 0.5                  # s, upward EMA time constant toward observed pure-regen peak
A_REGEN_DECAY_MPS2_S = 0.002              # m/s^2 per s, slow decay toward fallback over ~5 min
A_REGEN_ETA = 0.9                         # drivetrain efficiency factor on torque-based regen decel
FRICTION_BLEND_EXCESS = 0.6               # m/s^2, excess past regen edge over which friction blend ramps 0 -> 1
JERK_REGEN_ONSET = 2.0
JERK_RELEASE = _tt.get("CurveReleaseJerk", 2.0)
RELEASE_EPS = 1e-3                    # m/s^3, downward onset jerk limit in regen zone
JERK_FRICTION_ONSET = 2.5                 # m/s^3, downward onset jerk limit when blending friction
MIN_NODE_SPEED = 5.0                      # m/s, skip nodes the model plans to drive slower than this
MIN_CURVATURE = 1e-4                      # 1/m, straighter than this never limits speed
MAX_FLOOR = 3.5                           # m/s^2, never a deeper floor than the planner's own ACCEL_MIN
DEFAULT_ACTION_DELAY = 0.35               # s, AP1 longitudinalActuatorDelay (Pre-AP 0.4 comes from CarParams)
MAX_ACTION_DELAY = 1.0                    # s, same bound as the Actuator Delay row
DT_MIN, DT_MAX = 0.01, 0.2                # s, elapsed model time bounds (ap1_curve_arbitration.ModelClock)

MAP_HORIZON_M = 500.0                     # m, road mapd always has loaded ahead
BLEND_MATCH_M = 80.0                      # m, vision/map proximity match distance

# First-principles engagement and hold parameters.
A_START_FLAT = 0.35                       # m/s^2, light-regen engagement threshold (flat/downhill)
GRADE_DECEL_GAIN = 0.6                    # share of uphill gravity decel (g * sin(pitch)) added to A_START
A_START_MAX = 0.85                        # m/s^2, cap on uphill engagement threshold
G_MPS2 = 9.81
T_HOLD = 0.6                              # s, continuous kinematic-to-hold horizon (exact C^0 at 2*d/(v_c+v_p)==T_HOLD)
K_HOLD = 1.0 / T_HOLD                     # 1/s (~1.67), proportional speed-hold gain inside/near curve
A_COMF_APPROACH = 0.55                    # m/s^2, comfortable decel defining approach envelope v_allow(d)
T_PRE = 2.0                               # s, smooth lift-off preview horizon before meeting v_allow(d)
A_ENGAGE_CEIL = 1.60                      # m/s^2, above this cruise is unconstrained -> disengage (zero chatter)
BLINKER_HOLD_MAX_S = 6.0                  # s, max time to hold an in-progress vision slowdown during blinker without map
VISION_URGENT_MIN_PTS = 3                 # minimum vision curve points demanding < normal_floor to confirm urgent braking
VISION_URGENT_CONFIRM_S = 0.20            # s, consecutive vision confirmation before exceeding CurveMaxDecel


def tesla_csc_lateral_accel(learned: float, cap: float = TESLA_CSC_MAX_LAT_ACCEL) -> float:
  """The one cornering limit: learned value with the Tesla cap applied (lower value wins)."""
  return min(float(learned), float(cap))


def _finite(x, fallback):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return fallback
  return x if math.isfinite(x) else fallback


def curve_target_speed_scale(percent=CURVE_TARGET_SPEED_INCREASE) -> float:
  """Speed factor for map curve points: 1 + percent / 100, percent kept in 0..TARGET_SPEED_INCREASE_MAX. Anything that is not
  a finite number is 1.0 (no increase)."""
  p = _finite(percent, 0.0)
  return 1.0 + min(max(p, 0.0), TARGET_SPEED_INCREASE_MAX) / 100.0


def _median3(a):
  """3-point running median along the path; the end nodes keep their own value."""
  if len(a) < 3:
    return a
  p = np.concatenate([a[:1], a, a[-1:]])
  x, y, z = p[:-2], p[1:-1], p[2:]
  # min/max form of the 3-point median; the + 0.0 turns a -0.0 result into +0.0 exactly as np.median does.
  return np.maximum(np.minimum(x, y), np.minimum(np.maximum(x, y), z)) + 0.0


class VisionCurvePoints(tuple):
  """(distance m, curve speed m/s) pair returned by vision_curve_points(). Unpacks and indexes exactly like the plain
  2-tuple it replaces; .signs carries the signed turn direction of each returned point (daily roadCurvature convention:
  left turn negative), so the signs travel with the points instead of living on a function attribute."""
  signs: np.ndarray

  def __new__(cls, d, v, signs):
    obj = super().__new__(cls, (d, v))
    obj.signs = signs
    return obj


def vision_curve_points(x_path, v_path, yaw_rate_path, t_path, a_lat) -> VisionCurvePoints:
  """(distance m, curve speed m/s) arrays for the model path nodes that limit speed (both empty when none do), as a
  VisionCurvePoints pair whose .signs gives each point's turn direction."""
  try:
    x, v, yaw, t = (np.asarray(a, dtype=float) for a in (x_path, v_path, yaw_rate_path, t_path))
  except (TypeError, ValueError):
    return VisionCurvePoints(np.zeros(0), np.zeros(0), np.zeros(0))
  n = min(len(x), len(v), len(yaw), len(t))
  if n == 0 or not (math.isfinite(a_lat) and a_lat > 0.0):
    return VisionCurvePoints(np.zeros(0), np.zeros(0), np.zeros(0))
  x, v, yaw, t = x[:n], v[:n], yaw[:n], t[:n]
  usable = np.isfinite(x) & np.isfinite(v) & np.isfinite(yaw) & np.isfinite(t) & (v >= MIN_NODE_SPEED) & (t > 0.0)
  lat = np.where(usable, np.abs(np.where(usable, yaw * v, 0.0)), 0.0)
  lat = np.where(usable, _median3(lat), 0.0)
  k = lat / np.clip(np.where(usable, v, MIN_NODE_SPEED), MIN_NODE_SPEED, None) ** 2
  limit = usable & (k > MIN_CURVATURE)
  v_curve = np.sqrt(a_lat / np.where(limit, k, 1.0))
  return VisionCurvePoints(x[limit], v_curve[limit], np.sign(np.where(usable, yaw * v, 0.0))[limit])


def _vision_dist_weight(d_vis: float) -> float:
  """Continuous camera curvature weight across [BLEND_D_NEAR, BLEND_D_FAR] (smoothstep, no cliff at 120 m)."""
  if isinstance(d_vis, bool):
    return BLEND_W_NEAR if d_vis else BLEND_W_FAR
  if not math.isfinite(d_vis) or d_vis >= BLEND_D_FAR:
    return BLEND_W_FAR
  if d_vis <= BLEND_D_NEAR:
    return BLEND_W_NEAR
  t = (d_vis - BLEND_D_NEAR) / (BLEND_D_FAR - BLEND_D_NEAR)
  s = 1.0 - t * t * (3.0 - 2.0 * t)
  return BLEND_W_FAR + (BLEND_W_NEAR - BLEND_W_FAR) * s


def blend_curve_target(v_vis: float, v_map: float, d_vis: float, a_lat: float, lift: float) -> float:
  """One curve target from the vision speed v_vis (inf = no vision curve point) and the map speed v_map (0 = no map curve),
  both before any increase, with d_vis = distance (m) to the tightest vision curve node (bool also accepted: True = near).

  At lift <= 1.0 (0 % increase), returns the exact conservative speed min(v_vis, v_map).
  Above 0 %: converts both sources to curvatures k = a_lat / v^2, combines them continuously with a distance-weighted mean
  and Gaussian curvature agreement (no cliff at 0.6 or 120 m), applies the 0..15 % speed multiplier once (equivalently
  k_eff / lift^2), and caps at TESLA_COMFORT_LAT_ACCEL on the conservative curvature and at BLEND_MAX_OVERSHOOT (1.15x)
  above the conservative speed. Never drops below the conservative speed. NaN = no source."""
  vis_ok = math.isfinite(v_vis) and v_vis > 0.0
  map_ok = math.isfinite(v_map) and v_map > 0.0
  if not vis_ok and not map_ok:
    return math.nan
  v_cons = min(v_vis if vis_ok else math.inf, v_map if map_ok else math.inf)
  lift = lift if math.isfinite(lift) and lift >= 1.0 else 1.0
  if lift <= 1.0:
    return v_cons
  lift = min(lift, BLEND_MAX_OVERSHOOT)
  a = a_lat if math.isfinite(a_lat) and a_lat > 0.0 else TESLA_CSC_MAX_LAT_ACCEL
  if vis_ok and map_ok:
    k_vis = a / (v_vis * v_vis)
    k_map = a / (v_map * v_map)
    k_cons = max(k_vis, k_map)
    rel_k = abs(k_vis - k_map) / k_cons
    agree = math.exp(-((rel_k / BLEND_SIGMA_K) ** 2))
    w_vis = _vision_dist_weight(d_vis)
    w_map = 1.0 - 0.5 * w_vis
    k_mean = (w_vis * k_vis + w_map * k_map) / (w_vis + w_map)
    k_blend = agree * k_mean + (1.0 - agree) * k_cons
    u = min(max((lift - 1.0) / 0.10, 0.0), 1.0)
    k_eff = (1.0 - u) * k_cons + u * k_blend
  else:
    k_cons = a / (v_cons * v_cons)
    k_eff = k_cons
  v_blend = math.sqrt(a / k_eff)
  v_lifted = v_blend * lift
  v_comfort = math.sqrt(TESLA_COMFORT_LAT_ACCEL / k_cons)
  return max(min(v_lifted, v_comfort, v_cons * BLEND_MAX_OVERSHOOT), v_cons)



def pedal_curve_floor(pedal_regen_max: float | None) -> float | None:
  """Pre-AP curve braking floor (m/s^2, <= 0): the pedal's own limit (the Pedal Regen Limit setting, the clip the pedal
  path already applies to every accel request), so full regen is allowed whenever the curve needs it. Not a regen
  estimate. A CurveMaxDecel set gentler than shipped is still the driver's choice and stays the floor. None (AP1, no
  pedal limit known) = the CurveMaxDecel floor, unchanged."""
  if pedal_regen_max is None or not math.isfinite(pedal_regen_max) or pedal_regen_max >= 0.0:
    return None
  if A_MIN > A_MIN_SHIPPED:
    return None
  return min(float(pedal_regen_max), A_MIN)


def blend_curve_target_vec(v_vis, v_map, d_vis, a_lat: float, lift: float):
  """Vectorized blend_curve_target(): same scalar math, element by element, over arrays of equal length."""
  v_vis = np.asarray(v_vis, dtype=float)
  v_map = np.asarray(v_map, dtype=float)
  d_vis = np.asarray(d_vis, dtype=float)
  with np.errstate(divide="ignore", invalid="ignore"):
    vis_ok = np.isfinite(v_vis) & (v_vis > 0.0)
    map_ok = np.isfinite(v_map) & (v_map > 0.0)
    v_cons = np.minimum(np.where(vis_ok, v_vis, math.inf), np.where(map_ok, v_map, math.inf))
    lift = lift if math.isfinite(lift) and lift >= 1.0 else 1.0
    if lift <= 1.0:
      return np.where(vis_ok | map_ok, v_cons, math.nan)
    lift = min(lift, BLEND_MAX_OVERSHOOT)
    a = a_lat if math.isfinite(a_lat) and a_lat > 0.0 else TESLA_CSC_MAX_LAT_ACCEL
    both = vis_ok & map_ok
    k_cons_single = a / (v_cons * v_cons)
    k_vis = a / (np.where(both, v_vis, 1.0) ** 2)
    k_map = a / (np.where(both, v_map, 1.0) ** 2)
    k_cons_both = np.maximum(k_vis, k_map)
    rel_k = np.abs(k_vis - k_map) / k_cons_both
    agree = np.exp(-((rel_k / BLEND_SIGMA_K) ** 2))
    w_vis = _vision_dist_weight_vec(d_vis)
    w_map = 1.0 - 0.5 * w_vis
    k_mean = (w_vis * k_vis + w_map * k_map) / (w_vis + w_map)
    k_blend = agree * k_mean + (1.0 - agree) * k_cons_both
    u = min(max((lift - 1.0) / 0.10, 0.0), 1.0)
    k_eff_both = (1.0 - u) * k_cons_both + u * k_blend
    k_cons = np.where(both, k_cons_both, k_cons_single)
    k_eff = np.where(both, k_eff_both, k_cons_single)
    v_blend = np.sqrt(a / k_eff)
    v_lifted = v_blend * lift
    v_comfort = np.sqrt(TESLA_COMFORT_LAT_ACCEL / k_cons)
    res = np.maximum(np.minimum(np.minimum(v_lifted, v_comfort), v_cons * BLEND_MAX_OVERSHOOT), v_cons)
    return np.where(vis_ok | map_ok, res, math.nan)


def _vision_dist_weight_vec(d_vis):
  """Vectorized _vision_dist_weight() for float distances."""
  d_vis = np.asarray(d_vis, dtype=float)
  far = ~np.isfinite(d_vis) | (d_vis >= BLEND_D_FAR)
  near = ~far & (d_vis <= BLEND_D_NEAR)
  t = (d_vis - BLEND_D_NEAR) / (BLEND_D_FAR - BLEND_D_NEAR)
  sm = 1.0 - t * t * (3.0 - 2.0 * t)
  w = BLEND_W_FAR + (BLEND_W_NEAR - BLEND_W_FAR) * sm
  return np.where(far, BLEND_W_FAR, np.where(near, BLEND_W_NEAR, w))


def _blend_matches(d, vc, is_map):
  """Per point, the partner of the other source used by the blend, vectorized with np.searchsorted.

  Map point: the tightest (lowest curve speed) vision node within BLEND_MATCH_M, ties to the lowest original index.
  Vision point: the map point nearest in distance, ties to the lowest original index, used only if within BLEND_MATCH_M.
  Returns (v_vis, d_vis, v_map) arrays, filled exactly as the former per-point loop filled its scalars.
  Source distances need not be sorted."""
  vis_idx = np.flatnonzero(~is_map)
  map_idx = np.flatnonzero(is_map)
  v_vis = np.where(is_map, math.inf, vc)
  d_vis = np.where(is_map, math.inf, d)
  v_map = np.where(is_map, vc, 0.0)
  if len(map_idx) == 0 or len(vis_idx) == 0:
    return v_vis, d_vis, v_map

  # Map points -> tightest vision node inside [d - BLEND_MATCH_M, d + BLEND_MATCH_M].
  mq = map_idx
  order = np.lexsort((vis_idx, d[vis_idx]))          # by distance, then original index
  vs_sorted = vis_idx[order]
  ds = d[vs_sorted]
  # bounds padded outward by 1e-6 m (far more than any rounding of d +/- BLEND_MATCH_M); the exact abs() test below
  # trims the window back to the original scalar rule
  lo = np.searchsorted(ds, d[mq] - BLEND_MATCH_M - 1e-6, side="left")
  hi = np.searchsorted(ds, d[mq] + BLEND_MATCH_M + 1e-6, side="right")
  width = int(np.max(hi - lo)) if len(mq) else 0
  if width > 0:
    cols = lo[:, None] + np.arange(width)[None, :]
    inside = cols < hi[:, None]
    cand = vs_sorted[np.minimum(cols, len(vs_sorted) - 1)]
    # the original scalar test, so a searchsorted bound that rounding puts one off cannot change the window
    inside &= np.abs(d[cand] - d[mq][:, None]) <= BLEND_MATCH_M
    speeds = np.where(inside, vc[cand], math.inf)
    best_speed = np.min(speeds, axis=1)
    tied = inside & (speeds == best_speed[:, None])
    pick = np.min(np.where(tied, cand, np.iinfo(np.intp).max), axis=1)   # tie: lowest original index
    has = np.any(inside, axis=1)
    v_vis[mq[has]] = vc[pick[has]]
    d_vis[mq[has]] = d[pick[has]]

  # Vision points -> nearest map point (ties: lowest original index), if within BLEND_MATCH_M.
  vq = vis_idx
  order = np.lexsort((map_idx, d[map_idx]))
  ms_sorted = map_idx[order]
  dm = d[ms_sorted]
  nm = len(dm)
  # run_first[p]: first sorted position of the run of equal distances containing p (its lowest original index)
  run_start = np.concatenate([[0], np.flatnonzero(dm[1:] != dm[:-1]) + 1])
  run_id = np.cumsum(np.concatenate([[True], dm[1:] != dm[:-1]])) - 1
  run_first = run_start[run_id]
  pos = np.searchsorted(dm, d[vq], side="left")
  left = pos - 1
  right = pos
  left_ok = left >= 0
  right_ok = right < nm
  gl = np.where(left_ok, np.abs(dm[np.clip(left, 0, nm - 1)] - d[vq]), math.inf)
  gr = np.where(right_ok, np.abs(dm[np.clip(right, 0, nm - 1)] - d[vq]), math.inf)
  left_idx = ms_sorted[run_first[np.clip(left, 0, nm - 1)]]
  right_idx = ms_sorted[run_first[np.clip(right, 0, nm - 1)]]
  big = np.iinfo(np.intp).max
  left_idx = np.where(left_ok, left_idx, big)
  right_idx = np.where(right_ok, right_idx, big)
  choose_left = (gl < gr) | ((gl == gr) & (left_idx <= right_idx))
  best = np.where(choose_left, left_idx, right_idx)
  gap = np.minimum(gl, gr)
  use = (best < big) & (gap <= BLEND_MATCH_M)
  v_map[vq[use]] = vc[best[use]]
  return v_vis, d_vis, v_map


class RegenAccelEstimator:
  """Running observed pure-regen acceleration limit (m/s^2, negative) from motor torque and vehicle decel.

  Uses min(-a_ego, regen_decel_from_torque * A_REGEN_ETA) during non-brake-pedal deceleration above the low-speed
  fade band so friction braking never inflates the regen estimate. Clips to platform bounds and any gentler user
  CurveMaxDecel or Pre-AP pedal floor; falls back to that floor when no measurement is available.
  """

  def __init__(self, car=None):
    self.car = car
    self.reset()

  def reset(self):
    self._peak_decel = 0.0
    self._has_obs = False
    self.a_regen = A_MIN

  def update(self, v_ego, a_ego, dt, brake_pressed=False, motor_torque_nm=None, front_torque_nm=None,
             rpm_per_ms=None, front_rpm_per_ms=None, floor=None) -> float:
    dt = float(np.clip(_finite(dt, DT_MAX), DT_MIN, DT_MAX))
    v = max(_finite(v_ego, 0.0), 0.0)
    a = _finite(a_ego, 0.0)
    fallback = A_MIN
    user_cap = A_MIN if A_MIN > A_MIN_SHIPPED + 1e-9 else None
    if floor is not None and math.isfinite(floor):
      fallback = max(float(floor), -MAX_FLOOR)
      user_cap = fallback

    car = self.car
    limit_min_v = float(getattr(car, "limit_min_speed", 4.7)) if car is not None else 4.7
    a_tq = None
    if car is not None and motor_torque_nm is not None:
      try:
        from opendbc.car.tesla_ap1.regen_aware import regen_decel_from_torque
        a_tq = float(regen_decel_from_torque(motor_torque_nm, car, front_torque_nm, rpm_per_ms, front_rpm_per_ms))
      except Exception:
        a_tq = None

    if (not brake_pressed and v >= limit_min_v and a < -A_REGEN_OBS_MIN_DECEL
        and a_tq is not None and math.isfinite(a_tq) and a_tq > A_REGEN_OBS_MIN_DECEL):
      obs = min(-a, a_tq * A_REGEN_ETA)
      if obs >= A_REGEN_OBS_MIN_DECEL:
        if not self._has_obs:
          self._peak_decel = max(abs(fallback), obs)
          self._has_obs = True
        elif obs > self._peak_decel:
          alpha = dt / (A_REGEN_RISE_TAU_S + dt)
          self._peak_decel += alpha * (obs - self._peak_decel)

    if self._has_obs and self._peak_decel > abs(fallback):
      self._peak_decel = max(abs(fallback), self._peak_decel - A_REGEN_DECAY_MPS2_S * dt)

    est = -self._peak_decel if self._has_obs else fallback
    if car is not None and v < car.fade_bp[-1]:
      try:
        from opendbc.car.tesla_ap1.regen_aware import fade
        est *= float(fade(v, car))
      except Exception:
        pass
    est = float(np.clip(est, A_REGEN_PLATFORM_MIN, A_REGEN_PLATFORM_MAX))
    if user_cap is not None:
      est = max(est, user_cap)
    self.a_regen = est
    return est


class CurveSpeedPlanner:
  """First-principles curve accel candidate (a_curve: float | None) from the fused vision + map point list."""

  def __init__(self):
    self.reset()

  def reset(self):
    self.a_curve: float | None = None  # accel candidate (m/s^2) when engaged, None when inactive
    self.engaged = False               # curve request is actively limiting the car
    self.urgent = False                # AP1 urgent braking past CurveMaxDecel active this tick
    self.raw = 0.0                     # unclipped kinematic a_req of governing point (m/s^2)
    self.floor = A_MIN                 # effective braking floor this tick (<= 0)
    self.a_regen = A_MIN               # measured/fallback regen accel limit this tick (<= 0)
    self.friction_blend = 0.0          # 0..1 friction blend fraction past regen edge
    self.v_limit = math.inf            # lowest limiting curve speed ahead (m/s)
    self.limiting = False              # alias for engaged
    self.in_curve = False              # True when a limiting curve point is within T_HOLD
    self.map_distance: float | None = None   # m to the slowest map path point ahead, None = none
    self.map_speed = 0.0               # m/s, target speed of that map point (after increase), 0 = none
    self.blend_target = math.nan       # blended and lifted curve target this tick (m/s), NaN = blend not applied
    self._prev_target = math.nan       # last rate-limited blend target (m/s), NaN = no active curve
    self._last_map = None              # (points, age_s) brief hold when map path drops out while vision stays
    self._last_vis = None              # ((d, v, s), age_s) brief hold when vision drops out while map path stays
    self.governing_distance: float | None = None  # m to governing limiting point
    self.governing_speed = 0.0         # m/s, curve speed of governing limiting point
    self.governing_curvature = 0.0     # signed curvature (1/m) of governing point, daily sign (left < 0)
    self.governing_is_map = False      # True when governing point is map-backed
    self.pitch = 0.0                   # rad, road pitch (orientationNED[1], positive = uphill)
    self._vis_urgent_s = 0.0           # s of consecutive vision-only urgent demand
    self._hold_v_limit = math.inf      # last limiting curve speed held during blinker without map
    self._blinker_hold_s = 0.0         # s spent in blinker hold without map
    self.blinker_hold = False          # True while holding an in-progress vision slowdown during a blinker
    self.inactive_reason = "reset"     # diagnostic reason when not engaged

  @property
  def braking(self) -> bool:
    return self.a_curve is not None and self.a_curve < 0.0

  def engage_decel(self) -> float:
    """Engagement threshold (m/s^2, positive magnitude). Flat/downhill: A_START_FLAT (0.35).
    Uphill: shifted later by GRADE_DECEL_GAIN * g * sin(pitch), capped at A_START_MAX."""
    up = math.sin(self.pitch) if self.pitch > 0.0 else 0.0
    return min(A_START_FLAT + GRADE_DECEL_GAIN * G_MPS2 * max(up, 0.0), A_START_MAX)

  def _disengage(self, reason: str, dt: float | None = None) -> float | None:
    self.engaged = False
    self.urgent = False
    self.friction_blend = 0.0
    self.raw = 0.0
    self.limiting = False
    self.in_curve = False
    self.blinker_hold = False
    self._blinker_hold_s = 0.0
    self._vis_urgent_s = 0.0
    self._hold_v_limit = math.inf
    self.inactive_reason = reason
    if dt is not None and self.a_curve is not None and self.a_curve < -RELEASE_EPS:
      ramped = min(0.0, self.a_curve + JERK_RELEASE * dt)
      if ramped < -RELEASE_EPS:
        self.a_curve = float(ramped)
        return self.a_curve
    self.a_curve = None
    return None

  def update(self, v_ego, dt, a_lat, action_delay=DEFAULT_ACTION_DELAY, vision=None, map_points=None,
             active=True, floor=None, target_scale=None, pitch=0.0, a_ego=0.0, v_cruise=math.inf,
             urgent_ok=True, blinker=False, map_bridged=False, a_regen=None, a_plan_prev=None) -> float | None:
    """Compute a_curve (float | None) to compete in min(a_mpc, a_cruise, a_curve)."""
    dt = float(np.clip(_finite(dt, DT_MAX), DT_MIN, DT_MAX))
    delay = float(np.clip(_finite(action_delay, DEFAULT_ACTION_DELAY), 0.0, MAX_ACTION_DELAY))
    v_ego_in = _finite(v_ego, math.nan)
    a_ego_val = _finite(a_ego, 0.0)
    v_cruise_val = _finite(v_cruise, math.inf)
    if v_cruise_val <= 0.0:
      v_cruise_val = math.inf
    pitch = _finite(pitch, 0.0)
    self.pitch = pitch
    self.map_distance, self.map_speed = None, 0.0
    self.governing_distance, self.governing_speed = None, 0.0
    self.governing_curvature, self.governing_is_map = 0.0, False
    self.blinker_hold = False
    self.blend_target = math.nan

    normal_floor = A_MIN
    if floor is not None and math.isfinite(floor):
      normal_floor = max(float(floor), -MAX_FLOOR)
    user_capped = (floor is not None and math.isfinite(floor)) or (A_MIN > A_MIN_SHIPPED + 1e-9)
    if a_regen is not None and math.isfinite(a_regen) and float(a_regen) < 0.0:
      eff_regen = float(np.clip(float(a_regen), A_REGEN_PLATFORM_MIN, A_REGEN_PLATFORM_MAX))
      if user_capped:
        eff_regen = max(eff_regen, normal_floor)
    else:
      eff_regen = normal_floor
    self.a_regen = eff_regen
    self.floor = eff_regen

    if not active or not math.isfinite(v_ego_in):
      self._last_map = None
      self._last_vis = None
      self._prev_target = math.nan
      self.v_limit = math.inf
      self._disengage("inactive")
      return None

    v_ego_val = max(v_ego_in, 0.0)
    a = _finite(a_lat, math.nan)

    # Extract map points (always active, including through turn signals / lane changes).
    map_in = list(map_points or ())

    # Extract vision points (paused during turn signals / lane changes).
    if blinker:
      vd, vv, vs = np.zeros(0), np.zeros(0), np.zeros(0)
      self._last_vis = None
    else:
      vd_in, vv_in = vision if vision is not None else (np.zeros(0), np.zeros(0))
      vd_in, vv_in = np.asarray(vd_in, dtype=float), np.asarray(vv_in, dtype=float)
      ok = np.isfinite(vd_in) & np.isfinite(vv_in) & (vv_in > 0.0) & (vd_in >= 0.0)
      vs_in = getattr(vision, "signs", None)
      vs_in = np.asarray(vs_in, dtype=float) if vs_in is not None and len(vs_in) == len(vd_in) else np.zeros(len(vd_in))
      vd, vv, vs = vd_in[ok], vv_in[ok], vs_in[ok]

    # Brief map dropout hold during blinker (BLEND_SOURCE_HOLD_S) before falling back to blinker_hold.
    if blinker and not map_in and self._last_map is not None and self._last_map[1] + dt <= BLEND_SOURCE_HOLD_S:
      held, age = self._last_map
      step_m = v_ego_val * dt
      map_in = [(p0[0] - step_m, p0[1]) for p0 in held if p0[0] - step_m > 0.0]
      self._last_map = (map_in, age + dt)

    # Blinker with no map data: hold an already-underway curve slowdown (bounded by BLINKER_HOLD_MAX_S); never start a new one.
    if blinker and not map_in:
      self._last_map = None
      if self.engaged and math.isfinite(self._hold_v_limit) and self._hold_v_limit < v_cruise_val:
        self._blinker_hold_s += dt
        if self._blinker_hold_s <= BLINKER_HOLD_MAX_S + 1e-9:
          v_lim = self._hold_v_limit
          prev_a = self.a_curve if self.a_curve is not None else 0.0
          if v_ego_val > v_lim:
            held = min(prev_a, 0.0)
            a_hold = max(held, (v_lim - v_ego_val) * K_HOLD, normal_floor)
          else:
            a_hold = 0.0
          self.a_curve = float(max(a_hold, normal_floor))
          self.v_limit = v_lim
          self.governing_speed = v_lim
          self.limiting = True
          self.urgent = False
          self.blinker_hold = True
          self.inactive_reason = ""
          return self.a_curve
        self.v_limit = math.inf
        self._disengage("blinker_hold_expired")
        return None
      self.v_limit = math.inf
      self._disengage("blinker_vision_paused")
      return None
    self._blinker_hold_s = 0.0

    # Brief single-source dropout hold (BLEND_SOURCE_HOLD_S) while the other source stays active.
    if len(vv) and not map_in and self._last_map is not None and self._last_map[1] + dt <= BLEND_SOURCE_HOLD_S:
      held, age = self._last_map
      step_m = v_ego_val * dt
      map_in = [(p0[0] - step_m, p0[1]) for p0 in held if p0[0] - step_m > 0.0]
      self._last_map = (map_in, age + dt)
    elif map_in:
      self._last_map = ([(float(pt[0]), float(pt[1])) for pt in map_in if len(pt) >= 2], 0.0)
    elif not len(vv):
      self._last_map = None

    if not blinker:
      if map_in and not len(vv) and self._last_vis is not None and self._last_vis[1] + dt <= BLEND_SOURCE_HOLD_S:
        held_vis, age = self._last_vis
        hd, hv = held_vis[0], held_vis[1]
        vs = held_vis[2] if len(held_vis) > 2 else np.zeros(len(hd))
        vd, vv = hd, hv
        self._last_vis = ((hd, hv, vs), age + dt)
      elif len(vv):
        self._last_vis = ((vd.copy(), vv.copy(), vs.copy()), 0.0)
      elif not map_in:
        self._last_vis = None

    if len(vv) and math.isfinite(a) and a > 0.0:
      vk = a / (vv * vv)
    else:
      vd, vv, vk, vs = np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0)
    if len(vs) != len(vd):
      vs = np.zeros(len(vd))

    md, mk, ms = [], [], []
    for pt in map_in:
      try:
        dm, km = float(pt[0]), float(pt[1])
      except (TypeError, ValueError, IndexError):
        continue
      if math.isfinite(dm) and math.isfinite(km) and dm > 0.0 and abs(km) > MIN_CURVATURE and dm <= MAP_HORIZON_M:
        md.append(dm)
        mk.append(abs(km))
        ms.append(km)
    md_arr, mk_arr = np.asarray(md, dtype=float), np.asarray(mk, dtype=float)
    d = np.concatenate([vd, md_arr])
    k = np.concatenate([vk, mk_arr])
    k_signed = np.concatenate([vk * np.sign(vs), np.asarray(ms, dtype=float)])
    is_map = np.concatenate([np.zeros(len(vd), dtype=bool), np.ones(len(md_arr), dtype=bool)])

    if not (len(k) and math.isfinite(a) and a > 0.0):
      self._prev_target = math.nan
      self.v_limit = math.inf
      return self._disengage("no_curve", dt=dt)

    vc = self._targets(d, k, is_map, float(a), target_scale, dt, v_ego_val, active)

    if np.any(is_map):
      j_map = int(np.argmin(np.where(is_map, vc, np.inf)))
      self.map_distance, self.map_speed = float(d[j_map]), float(vc[j_map])

    # Keep only limiting points slower than v_cruise (when v_cruise is finite).
    if math.isfinite(v_cruise_val):
      lim_mask = vc < v_cruise_val
    else:
      lim_mask = np.ones(len(vc), dtype=bool)

    if not np.any(lim_mask):
      self.v_limit = math.inf
      return self._disengage("above_v_cruise", dt=dt)

    d_lim = d[lim_mask]
    vc_lim = vc[lim_mask]
    k_lim = k_signed[lim_mask]
    map_lim = is_map[lim_mask]

    self.v_limit = float(np.min(vc_lim))

    # Predict state after longitudinalActuatorDelay.
    # Unified C^0 continuous law:
    #   t_eff = max(2 * d_pred / (v_c + v_pred), T_HOLD)
    #   a_pt  = (v_c - v_pred) / t_eff
    # Far from the point (t_eff > T_HOLD): exact kinematic law (v_c^2 - v_pred^2) / (2 * d_pred),
    # serving both as the braking law (v_pred > v_c) and the geometric accel ceiling (v_pred <= v_c).
    # Near/inside the curve (t_eff == T_HOLD): exact proportional speed-hold (v_c - v_pred) * K_HOLD
    # with zero discontinuity at the transition and no 1/d singularity as d_pred -> 0.
    # Prevent lagged negative a_ego from over-predicting slowdown and causing bang-bang release ringing.
    prev_a = self.a_curve
    a_pred = max(a_ego_val, prev_a) if (prev_a is not None and a_ego_val < 0.0) else a_ego_val
    v_pred = max(v_ego_val + a_pred * delay, 0.1)
    d_pred = np.maximum(d_lim - v_ego_val * delay - 0.5 * a_pred * delay * delay, 0.0)
    t_eff = np.maximum(2.0 * d_pred / (vc_lim + v_pred), T_HOLD)
    a_kin = (vc_lim - v_pred) / t_eff

    # First-principles C^0 smooth approach envelope:
    # allow normal acceleration while below v_allow(d), easing smoothly into -a_comf before braking.
    a_comf = min(A_COMF_APPROACH + max(self.engage_decel() - A_START_FLAT, 0.0), A_START_MAX)
    if normal_floor < 0.0:
      a_comf = min(a_comf, -normal_floor)
    v_allow = np.sqrt(vc_lim * vc_lim + 2.0 * a_comf * d_pred)
    a_approach = (v_allow - v_pred) / T_PRE - a_comf
    in_hold = t_eff <= T_HOLD + 1e-9
    in_curve = bool(np.any(in_hold))
    a_pts = np.where(in_hold | (a_kin <= -a_comf), a_kin, np.maximum(a_kin, a_approach))

    j = int(np.argmin(a_pts))
    a_req = float(a_pts[j])
    d_gov = float(d_lim[j])
    vc_gov = float(vc_lim[j])
    is_map_gov = bool(map_lim[j])
    k_gov = float(k_lim[j]) if math.isfinite(float(k_lim[j])) else 0.0

    self.raw = a_req
    self.governing_distance = d_gov
    self.governing_speed = vc_gov
    self.governing_curvature = k_gov
    self.governing_is_map = is_map_gov

    # Engagement & release (zero exit hold, zero no-raise latch, no distant-curve pin, no chatter).
    if a_req > A_ENGAGE_CEIL:
      return self._disengage("below_threshold", dt=dt)
    self.engaged = True

    # Confirmed-curve check before blending friction beyond measured regen (a_regen).
    # Vision confirmation requires >= VISION_URGENT_MIN_PTS vision points demanding < eff_regen
    # sustained for VISION_URGENT_CONFIRM_S, so a single noisy vision node cannot trigger friction braking.
    n_vis_urgent = int(np.sum((~map_lim) & (a_pts < eff_regen)))
    raw_map_confirms = (not map_bridged) and (is_map_gov or bool(
      np.any(map_lim & (np.abs(d_lim - d_gov) <= BLEND_MATCH_M) & (a_pts <= eff_regen))
    ))
    if raw_map_confirms and d_gov <= BLEND_D_NEAR:
      # Inside BLEND_D_NEAR, require >= 2 consecutive same-sign map points or vision corroboration
      # before authorizing friction braking below eff_regen (a single noisy map vertex cannot slam friction).
      map_idx = np.flatnonzero(map_lim)
      same_sign_pair = False
      if len(map_idx) >= 2:
        ks_m = k_lim[map_idx]
        same_sign_pair = bool(np.any(ks_m[:-1] * ks_m[1:] > 0.0))
      vis_corroborates = bool(np.any((~map_lim) & (a_pts <= -A_START_FLAT)))
      map_confirms = same_sign_pair or vis_corroborates
    else:
      map_confirms = raw_map_confirms
    if not map_confirms and a_req < eff_regen and n_vis_urgent >= VISION_URGENT_MIN_PTS:
      self._vis_urgent_s += dt
    else:
      self._vis_urgent_s = 0.0
    vis_confirms = self._vis_urgent_s >= VISION_URGENT_CONFIRM_S - 1e-9

    friction_allowed = urgent_ok and (not user_capped) and (map_confirms or vis_confirms)
    a_regen_soft = eff_regen * A_REGEN_MARGIN
    if a_req >= eff_regen:
      a_target = a_req
      self.friction_blend = 0.0
      self.urgent = False
      eff_floor = eff_regen
    elif not friction_allowed:
      a_target = eff_regen
      self.friction_blend = 0.0
      self.urgent = False
      eff_floor = eff_regen
    elif a_req >= a_regen_soft:
      # Within the 5% regen-edge margin: stay pure regen without blending friction yet.
      a_target = a_req
      self.friction_blend = 0.0
      self.urgent = False
      eff_floor = a_regen_soft
    else:
      # Smooth C^1 friction blend for excess beyond regen edge, capped at A_FRICTION_CAP (a_curve only).
      excess = a_regen_soft - a_req
      blend = min(excess / FRICTION_BLEND_EXCESS, 1.0)
      a_target = a_regen_soft + blend * (a_req - a_regen_soft)
      a_target = max(a_target, A_FRICTION_CAP)
      self.friction_blend = blend
      self.urgent = True
      eff_floor = min(eff_regen, A_FRICTION_CAP)

    # Onset seeding and jerk limiting across both regen (JERK_REGEN_ONSET) and friction (JERK_FRICTION_ONSET) bands.
    if prev_a is not None:
      base_a = prev_a
    elif a_plan_prev is not None and math.isfinite(float(a_plan_prev)):
      base_a = min(float(a_plan_prev), 0.0)
    else:
      base_a = min(0.0, a_ego_val)
    if a_target < base_a:
      if base_a > eff_regen and a_target >= eff_regen:
        a_target = max(a_target, base_a - JERK_REGEN_ONSET * dt)
      elif base_a > eff_regen and a_target < eff_regen:
        dt_regen = (base_a - eff_regen) / JERK_REGEN_ONSET
        if dt_regen >= dt:
          a_target = max(a_target, base_a - JERK_REGEN_ONSET * dt)
        else:
          a_target = max(a_target, eff_regen - JERK_FRICTION_ONSET * (dt - dt_regen))
      else:
        a_target = max(a_target, base_a - JERK_FRICTION_ONSET * dt)

    self.floor = eff_floor
    self.a_curve = float(a_target)
    self.limiting = True
    self.in_curve = in_curve
    self._hold_v_limit = self.v_limit
    self.inactive_reason = ""
    return self.a_curve

  def _targets(self, d, k, is_map, a_lat, target_scale, dt, v_ego, active):
    """Curvature -> target speed, once per point. At 0 % increase the conservative speed sqrt(a_lat / k). Above 0 % the
    point is blended in curvature space with the nearest point of the other source within BLEND_MATCH_M and lifted once
    (blend_curve_target: comfort cap, +15 % ceiling). Target changes are rate limited over time. Map points are floored
    at MAP_SPEED_FLOOR after the increase."""
    vc = np.sqrt(a_lat / k)
    lift = curve_target_speed_scale() if target_scale is None else _finite(target_scale, 1.0)
    lift = min(max(lift, 1.0), BLEND_MAX_OVERSHOOT)
    if CURVE_BLEND_LIFT and lift > 1.0 and active:
      out = vc.copy()
      v_vis, d_vis, v_map = _blend_matches(d, vc, is_map)
      t = blend_curve_target_vec(v_vis, v_map, d_vis, a_lat, lift)
      fin = np.isfinite(t)
      out[fin] = t[fin]
      raw_target = float(np.min(out))
      if math.isfinite(self._prev_target):
        prev_down = self._prev_target
        if math.isfinite(v_ego) and v_ego >= 0.0 and raw_target < v_ego + BLEND_SLEW_HEADROOM:
          prev_down = min(prev_down, v_ego + BLEND_SLEW_HEADROOM)
        target = float(np.clip(raw_target, prev_down - BLEND_RATE_DOWN * dt, self._prev_target + BLEND_RATE_UP * dt))
      else:
        target = raw_target
      v_cons_now = float(np.min(vc))
      self._prev_target = max(target, min(v_cons_now, raw_target))
      self.blend_target = target
      out[out < target] = target
      vc = out
    else:
      self._prev_target = math.nan
    if np.any(is_map):
      vc = vc.copy()
      vc[is_map & (vc < MAP_SPEED_FLOOR)] = MAP_SPEED_FLOOR
    return vc

def curve_speed_planner_for(CP, pedal_ok: bool | None = None):
  """CurveSpeedPlanner where CSC is supported (csc_platform.csc_supported: AP1 with openpilot longitudinal, or Pre-AP
  with openpilot longitudinal and a calibrated pedal). None for every other car, stock ACC and no-pedal Pre-AP."""
  from openpilot.selfdrive.controls.lib.csc_platform import csc_supported
  return CurveSpeedPlanner() if csc_supported(CP, pedal_ok) else None
