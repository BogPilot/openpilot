"""Curve speed planner: one module for curve braking on the legacy Tesla planner (AP1 Model S and X with openpilot
longitudinal, Pre-AP with a calibrated pedal).

It replaces the stacked curve paths of earlier builds: the CSC cruise-speed cap (with its 2 s exit hold and no-raise
latch), the separate look-ahead curve brake (gated on that cap, with its own curvature estimate, a debounced deadband
and a hardcoded 0.3 s lag) and the second Smooth Curve Braking envelope that ran beside it.

1. One speed envelope: every point ahead that limits speed, as (distance m, curve speed m/s).
   * Vision: each model path node. Curve speed sqrt(a_lat / k) with k = |lateral accel| / v^2; the lateral accel is
     3-node median filtered along the path (a one-node spike never limits, a real curve spans several nodes), nodes the
     model plans to drive slower than MIN_NODE_SPEED are skipped (yaw rate / speed near a stop is a false curve).
   * Map (mapd v2 mapCurveSpeed, Map Curve Speed on): mapd reports a curve's speed, without its distance, from the
     moment the curve is inside mapd's trigger distance (map_curve.go: jerk-limited distance at MAPD_ACCEL / MAPD_JERK
     plus MAPD_TIME_OFFSET seconds at the curve speed; the settings BogPilot writes, mapd_v2.settings_json). MapCurvePoint
     seeds the distance from that same rule when a new value appears and counts it down with the distance driven.
   Both use one lateral limit: a_lat = min(learned cornering limit, CurveMaxLatAccel).
   Curve blend and lift (CURVE_BLEND_LIFT, on): vision and map speeds are converted to curvatures (k = a_lat / v^2) and
   combined continuously with distance-weighted mean and Gaussian curvature agreement (no hard threshold at 0.6 or 120 m).
   Increase Curve Target Speed (CurveTargetSpeedIncrease, 0..15 %, shipped 0 %) is applied once to the combined-curvature
   target speed before the comfort lateral-accel cap (2.65 m/s^2), the +15 % conservative ceiling, and the 5.0 m/s map floor.
   At 0 % the target matches the conservative envelope exactly. Target changes are rate-limited over time with a brief
   single-source dropout hold. With the blend off, the older behavior stays.
2. One braking stage. For each point, the steady decel that reaches its speed (CURVE_LEAD_S + action_delay) before it:
   (v^2 - v_curve^2) / (2 * (d - v * (CURVE_LEAD_S + action_delay))). The strongest one is the request, so braking
   starts as soon as a curve is known, at the gentlest steady pull that makes it. It is capped so the car lands on the
   lowest curve speed ahead (landing cap: the speed shed during action_delay plus the release ramp must fit in the gap)
   and never asks for more than CurveMaxDecel (AP1), or on Pre-AP the Pedal Regen Limit (pedal_curve_floor): the
   request is not shaped to a guess of what regen delivers, it is whatever the curve needs up to the pedal's own limit.
3. One shaping (the Smooth Curve Braking behaviour, now the only one): braking starts as soon as the request passes
   START_DECEL (no debounce), ramps in at CurveOnsetJerk; while the car is still above the lowest curve speed ahead the
   held request may only ease at HOLD_LEAK (no brake / ease / brake); it releases at CurveReleaseJerk.
4. One output. a_curve (<= 0) is a single candidate for CurveArbiter, whose min() means it can only ever add braking.
   On AP1 the curve request is not a separate candidate: the cruise speed loop tracks min(set speed, approach-speed
   envelope v_target) (see the approach-speed envelope below), so the cruise target itself comes down for a curve and
   cruise never accelerates against the curve braking. Only a Pre-AP pedal whose own regen limit is deeper than the
   cruise floor keeps a_curve, for the part below that floor. There is no exit hold: when the envelope
   ahead clears the request releases at CurveReleaseJerk, and an S-bend keeps limiting because its next curve is
   already in the envelope.

Identical under every Deceleration Profile (Standard, Eco, Eco+): the profile only sets the cruise candidate's floor in
get_cruise_accel; nothing here reads it. Panda safety is not touched. Units: m, m/s, m/s^2, m/s^3, s.
"""
from __future__ import annotations

import math

import numpy as np

from opendbc.car.tesla_ap1 import tesla_tuning as _tt   # Settings > Vehicle > Tesla Tuning (shipped value unless saved)

TESLA_CSC_MAX_LAT_ACCEL = _tt.get("CurveMaxLatAccel", 2.0)   # m/s^2, cap on the learned cornering limit
# %, Increase Curve Target Speed: map (mapd v2) curve speeds are raised by this much AFTER the lateral limit above, so the
# cap cannot silently undo it. A speed s times higher is s^2 times the lateral accel (+10 % = 1.21x, +20 % = 1.44x).
# Vision curve points, the braking limits and the jerks are not touched.
# With the curve blend on (CURVE_BLEND_LIFT) this percentage is instead the one lift at the end of the vision + map blend.
CURVE_TARGET_SPEED_INCREASE = _tt.get("CurveTargetSpeedIncrease", 0.0)
TARGET_SPEED_INCREASE_MAX = 15.0   # %, same top as the Tesla Tuning row

# Curve blend and lift. On: vision and mapd v2 curve speeds are combined continuously in curvature space, then lifted once
# by Increase Curve Target Speed (0..15 %), then capped by TESLA_COMFORT_LAT_ACCEL and BLEND_MAX_OVERSHOOT over the
# conservative target, then floored at MAP_SPEED_FLOOR for map points. At 0 % the conservative envelope is returned unchanged.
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
A_MIN = _tt.get("CurveMaxDecel", -1.2)                        # m/s^2, stays in the regen range (no friction thunk)
A_MIN_SHIPPED = -1.2                                          # m/s^2, the shipped CurveMaxDecel (the setting only goes gentler)
ONSET_JERK = _tt.get("CurveOnsetJerk", 1.5)                   # m/s^3
RELEASE_JERK = _tt.get("CurveReleaseJerk", 1.2)               # m/s^3
CURVE_LEAD_S = 1.2             # s, reach the curve speed this long (plus the actuator delay) before the point; covers the cruise loop tracking lag
START_DECEL = 0.15             # m/s^2, braking starts once the request is stronger than this (no debounce)
HOLD_LEAK = 0.3                # m/s^3, how fast held braking may ease while the car is still above the curve speed
MIN_NODE_SPEED = 5.0           # m/s, skip nodes the model plans to drive slower than this
MIN_CURVATURE = 1e-4           # 1/m, straighter than this never limits speed
MAX_FLOOR = 3.5                # m/s^2, never a deeper floor than the planner's own ACCEL_MIN
MIN_DISTANCE = 5.0             # m, floor on the braking distance
DEFAULT_ACTION_DELAY = 0.35    # s, AP1 longitudinalActuatorDelay (Pre-AP 0.4 comes from CarParams)
MAX_ACTION_DELAY = 1.0         # s, same bound as the Actuator Delay row
DT_MIN, DT_MAX = 0.01, 0.2     # s, elapsed model time bounds (ap1_curve_arbitration.ModelClock)

# mapd v2 path ahead (mapdExtendedOut.path, read by mapd_v2.MapdOutReader): real distances, so no trigger-distance guess.
MAP_HORIZON_M = 500.0          # m, road mapd always has loaded ahead (mapd_v2.MAP_HORIZON_M, mapd MIN_WAY_DIST)
BLEND_MATCH_M = 80.0           # m, a vision node and a map node this close along the road describe the same stretch

# Hysteretic onset: curve braking starts only once the strongest request reaches ONSET_DECEL, then stays active while the
# request is stronger than START_DECEL. A far curve therefore no longer drags gently from hundreds of meters out, and the
# lead time scales with speed through the kinematics alone.
ONSET_DECEL = 0.62             # m/s^2

# Continuous approach-speed envelope. For every point ahead the fastest speed now from which that point's curve speed is
# still reachable with a steady APPROACH_DECEL: v_allowed = sqrt(v_curve^2 + 2 * APPROACH_DECEL * d_eff). The lowest one is
# the envelope. It equals the curve speed at the point and rises with distance, so the cruise target glides down as the
# curve gets closer instead of dropping to the curve speed when the curve is first seen, and it rises again on its own
# once the curve is passed (no exit hold, no no-raise latch).
APPROACH_DECEL = 0.5           # m/s^2, comfortable approach decel of the envelope (flat and downhill)
GRADE_DECEL_GAIN = 0.6         # share of the uphill gravity decel (g * sin(pitch)) added to the approach decel
APPROACH_DECEL_MAX = 0.95      # m/s^2, cap on the grade-aware approach decel
G_MPS2 = 9.81
ENVELOPE_RATE_DOWN = 3.0       # m/s^2, fastest drop of the filtered envelope target (a newly seen close curve rolls in)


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


def landing_decel(speed_gap: float, action_delay: float = DEFAULT_ACTION_DELAY, release_jerk: float = RELEASE_JERK) -> float:
  """Strongest decel (>= 0, m/s^2) that still lands the car on the curve speed when it is speed_gap above it: the speed
  shed during the actuator delay plus the release ramp (a * delay + a^2 / (2 * release_jerk)) must fit inside the gap."""
  g = float(speed_gap)
  if math.isnan(g):
    return 0.0
  if g == math.inf:
    return math.inf
  if g <= 0.0:
    return 0.0
  return release_jerk * (math.sqrt(action_delay ** 2 + 2.0 * g / release_jerk) - action_delay)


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


class CurveSpeedPlanner:
  """The curve candidate (a_curve <= 0) and the approach-speed envelope target (v_target), from the fused envelope."""

  def __init__(self):
    self.reset()

  def reset(self):
    self.a_curve = 0.0                 # shaped request (<= 0), the planner candidate
    self.env = 0.0                     # held envelope before the onset / release ramps (<= 0)
    self.raw = 0.0                     # strongest kinematic request this tick (<= 0)
    self.floor = A_MIN                 # strongest request allowed this tick (<= 0): CurveMaxDecel, or the pedal's limit on Pre-AP
    self.v_limit = math.inf            # lowest curve speed ahead (m/s)
    self.landing_cap = 0.0             # m/s^2 (>= 0)
    self.limiting = False              # the car is above the lowest curve speed ahead
    self.curve_braking = False         # hysteretic onset state
    self.map_distance = None           # m to the slowest map path point ahead, None = none
    self.map_speed = 0.0               # m/s, target speed of that map point (after the increase), 0 = none
    self.blend_target = math.nan       # blended and lifted curve target this tick (m/s), NaN = blend not applied
    self._prev_target = math.nan       # last rate-limited blend target (m/s), NaN = no active curve
    self._last_map = None              # (points, age_s) brief hold when the map path drops out while vision stays
    self._last_vis = None              # ((d, v), age_s) brief hold when vision drops out while the map path stays
    self.v_envelope = math.inf         # raw approach-speed envelope this tick (m/s), inf = nothing ahead limits
    self.v_target = math.inf           # filtered envelope target (m/s), inf = no curve target
    self.envelope_distance = None      # m to the point that sets the envelope, None = none
    self.envelope_curvature = 0.0      # signed curvature (1/m) of the point that sets the envelope, daily sign (left < 0)
    self.envelope_is_map = False       # that point is a map point
    self.pitch = 0.0                   # rad, road pitch (orientationNED[1], positive = uphill)

  @property
  def braking(self) -> bool:
    return self.a_curve < 0.0

  def update(self, v_ego, dt, a_lat, action_delay=DEFAULT_ACTION_DELAY, vision=None, map_points=None,
             active=True, floor=None, target_scale=None, pitch=0.0) -> float:
    """vision: (distance array, curve speed array) from vision_curve_points. map_points: iterable of (distance m,
    curvature 1/m) ahead from mapdExtendedOut.path (None / empty = no map path). floor: the strongest request allowed
    (pedal_curve_floor on Pre-AP; None = CurveMaxDecel, as on AP1). target_scale: the Increase Curve Target Speed factor
    used as the one lift at the end of the blend (None = curve_target_speed_scale()). Returns a_curve."""
    dt = float(np.clip(_finite(dt, DT_MAX), DT_MIN, DT_MAX))
    delay = float(np.clip(_finite(action_delay, DEFAULT_ACTION_DELAY), 0.0, MAX_ACTION_DELAY))
    v_ego = _finite(v_ego, math.nan)
    self.map_distance, self.map_speed = None, 0.0
    self.envelope_curvature, self.envelope_is_map = 0.0, False
    pitch = _finite(pitch, 0.0)
    self.pitch = pitch
    if not active or not math.isfinite(v_ego):
      d = np.zeros(0)
      k = np.zeros(0)
      k_signed = np.zeros(0)
      is_map = np.zeros(0, dtype=bool)
      v_ego = max(_finite(v_ego, 0.0), 0.0)
    else:
      v_ego = max(v_ego, 0.0)
      a = _finite(a_lat, math.nan)
      vd, vv = vision if vision is not None else (np.zeros(0), np.zeros(0))
      vd, vv = np.asarray(vd, dtype=float), np.asarray(vv, dtype=float)
      ok = np.isfinite(vd) & np.isfinite(vv) & (vv > 0.0) & (vd >= 0.0)
      # Turn signs come with the points from vision_curve_points(); a plain (d, v) pair carries none (sign 0).
      vs = getattr(vision, "signs", None)
      vs = np.asarray(vs, dtype=float) if vs is not None and len(vs) == len(vd) else np.zeros(len(vd))
      vd, vv, vs = vd[ok], vv[ok], vs[ok]
      if math.isfinite(a) and a > 0.0 and len(vv):
        vk = a / (vv * vv)
      else:
        vd, vk, vs = np.zeros(0), np.zeros(0), np.zeros(0)
      vis_pts = (vd.copy(), vv.copy())
      map_in = list(map_points or ())
      # Brief single-source dropout hold (BLEND_SOURCE_HOLD_S) while the other source stays active.
      # Both sources gone: no hold, the curve clears at once.
      if len(vv) and not map_in and self._last_map is not None and self._last_map[1] + dt <= BLEND_SOURCE_HOLD_S:
        held, age = self._last_map
        step_m = v_ego * dt
        map_in = [(p0[0] - step_m, p0[1]) for p0 in held if p0[0] - step_m > 0.0]
        self._last_map = (map_in, age + dt)
      elif map_in:
        self._last_map = ([(float(pt[0]), float(pt[1])) for pt in map_in if len(pt) >= 2], 0.0)
      elif not len(vv):
        self._last_map = None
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
      md, mk = np.asarray(md, dtype=float), np.asarray(mk, dtype=float)
      d = np.concatenate([vd, md])
      k = np.concatenate([vk, mk])
      k_signed = np.concatenate([vk * np.sign(vs), np.asarray(ms, dtype=float)])
      is_map = np.concatenate([np.zeros(len(vd), dtype=bool), np.ones(len(md), dtype=bool)])

    self.blend_target = math.nan
    if len(k) and math.isfinite(_finite(a_lat, math.nan)) and a_lat > 0.0:
      vc = self._targets(d, k, is_map, float(a_lat), target_scale, dt, v_ego, active)
    else:
      vc = np.zeros(0)
      self._prev_target = math.nan

    self.v_envelope, self.envelope_distance = math.inf, None
    if len(vc) and active:
      d_env = np.clip(d - v_ego * (CURVE_LEAD_S + delay), 0.0, None)
      allowed = np.sqrt(vc ** 2 + 2.0 * self.approach_decel() * d_env)
      j_env = int(np.argmin(allowed))
      self.v_envelope, self.envelope_distance = float(allowed[j_env]), float(d[j_env])
      if j_env < len(k_signed):
        self.envelope_curvature = float(k_signed[j_env]) if math.isfinite(float(k_signed[j_env])) else 0.0
        self.envelope_is_map = bool(is_map[j_env])
      d_eff = np.clip(d - v_ego * (CURVE_LEAD_S + delay), MIN_DISTANCE, None)
      margin = (vc ** 2 - v_ego ** 2) / (2.0 * d_eff)    # < 0: decel needed, > 0: accel still allowed
      self.v_limit = float(np.min(vc))
      self.raw = float(min(np.min(margin), 0.0))
      if np.any(is_map):
        j = int(np.argmin(np.where(is_map, vc, np.inf)))
        self.map_distance, self.map_speed = float(d[j]), float(vc[j])
    else:
      self.v_limit, self.raw = math.inf, 0.0

    gap = v_ego - self.v_limit if math.isfinite(self.v_limit) else -math.inf
    self.landing_cap = landing_decel(gap, delay)
    self.limiting = self.landing_cap > 0.0

    fl = A_MIN
    if floor is not None and math.isfinite(floor) and floor < A_MIN:
      fl = max(float(floor), -MAX_FLOOR)
    self.floor = fl
    e = max(self.raw, fl, -self.landing_cap)
    # Hysteretic onset. Once the curve is behind (car no longer above the lowest curve speed ahead) braking ends at once.
    if self.curve_braking:
      if (not self.limiting) or e > -START_DECEL:
        self.curve_braking = False
    elif self.limiting and e <= -ONSET_DECEL:
      self.curve_braking = True
    if not self.curve_braking:
      e = 0.0
    if self.limiting and self.curve_braking:
      env = min(e, self.env + HOLD_LEAK * dt)      # hold: ease only slowly while the car is above the curve speed
    else:
      env = e if e < self.env else min(0.0, self.env + RELEASE_JERK * dt)
    self.env = max(env, -self.landing_cap, fl)

    if self.env < self.a_curve:
      self.a_curve = max(self.env, self.a_curve - ONSET_JERK * dt)
    else:
      self.a_curve = min(self.env, self.a_curve + RELEASE_JERK * dt)
    if not active:
      self.curve_braking = self.curve_braking and self.a_curve < 0.0

    # Approach-speed envelope filter: starts at v_ego when the envelope first falls below it (the target begins at the
    # current speed, never with a step), follows the envelope down no faster than ENVELOPE_RATE_DOWN, and rises to the
    # envelope at once when it rises (zero exit hold, zero no-raise latch).
    env = self.v_envelope
    if not active or not math.isfinite(env):
      self.v_target = math.inf
    elif env >= v_ego or (math.isfinite(self.v_target) and env >= self.v_target):
      # Not limiting, or the envelope rose: follow it at once (zero exit hold, zero no-raise latch).
      self.v_target = env
    else:
      # Envelope below the car speed: roll down no faster than ENVELOPE_RATE_DOWN, starting from at most v_ego. A
      # straight road leaves v_target at a far, high envelope value; rolling down from there would keep the target
      # above the car speed for many seconds after a curve appears (late curve onset).
      base = min(self.v_target, v_ego) if math.isfinite(self.v_target) else v_ego
      self.v_target = max(env, base - ENVELOPE_RATE_DOWN * dt)

    # The envelope target is tracked by the cruise speed loop (Ap1CurveSpeed returns it as the cruise target), so the
    # curve request is no longer a separate min() candidate. Only a Pre-AP pedal whose own regen limit is deeper than
    # the cruise floor keeps the request, and only for the part below that floor, so it can still brake as hard as before.
    if self.floor >= A_MIN:
      self.a_curve = 0.0
    return self.a_curve

  def approach_decel(self) -> float:
    """Approach decel of the envelope (m/s^2). On an uphill the road itself slows the car, so the envelope may assume
    more decel and starts slowing later: APPROACH_DECEL + GRADE_DECEL_GAIN * g * sin(pitch) for pitch > 0 (uphill),
    capped at APPROACH_DECEL_MAX. Flat and downhill keep APPROACH_DECEL."""
    up = math.sin(self.pitch) if self.pitch > 0.0 else 0.0
    return min(APPROACH_DECEL + GRADE_DECEL_GAIN * G_MPS2 * max(up, 0.0), APPROACH_DECEL_MAX)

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
