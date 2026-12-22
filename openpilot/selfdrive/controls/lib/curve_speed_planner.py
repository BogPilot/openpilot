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
   Curve blend and lift (CURVE_BLEND_LIFT, on): the vision and map speeds are blended first, and Increase Curve Target
   Speed (CurveTargetSpeedIncrease, 0..20 %, shipped 10 %) is applied once, at the end, to the blended target
   (blend_curve_target). The map speed enters the blend unraised (ap1_curve_speed._map_point), so the two lifts never
   stack. With the blend off, the older behavior stays: the map speed is raised by that percentage after the lateral
   limit (so the cap cannot clamp it away), vision points are not raised, and the lowest point wins.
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
   The cruise speed is NOT lowered for curves. Instead the positive cruise accel is capped at cruise_ceiling: the most
   accel that still keeps every point ahead reachable (0 while any point is slower than the car), so cruise never
   fights the curve braking and resumes on its own as the envelope clears. There is no exit hold: when the envelope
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
CURVE_TARGET_SPEED_INCREASE = _tt.get("CurveTargetSpeedIncrease", 10.0)
TARGET_SPEED_INCREASE_MAX = 20.0   # %, same top as the Tesla Tuning row

# Curve blend and lift. On: vision and mapd v2 curve speeds are blended, then lifted once at the end by Increase Curve
# Target Speed, then capped by the comfort lateral accel and by BLEND_MAX_OVERSHOOT over the higher source. Off: the older
# envelope (map speed raised by Increase Curve Target Speed, vision not raised, lowest point wins). A module switch for
# A/B comparison, not a menu row.
CURVE_BLEND_LIFT = True
TESLA_COMFORT_LAT_ACCEL = 2.5     # m/s^2 (about 0.255 g), comfort lateral accel for the cap after the lift
BLEND_SIGMA = 2.5                 # m/s, speed difference at which the two sources count as less in agreement (exp(-1))
BLEND_D_NEAR = 120.0              # m, vision is the trusted source while its closest limiting node is nearer than this
BLEND_VISION_HORIZON = 200.0      # m, vision nodes farther than this are not part of the blend (they stay in the envelope)
BLEND_AGREEMENT_MIN = 0.6         # below this agreement the lower source is used
BLEND_MAX_OVERSHOOT = 1.15        # the lifted target is at most this times the higher raw source
A_MIN = _tt.get("CurveMaxDecel", -1.2)                        # m/s^2, stays in the regen range (no friction thunk)
A_MIN_SHIPPED = -1.2                                          # m/s^2, the shipped CurveMaxDecel (the setting only goes gentler)
ONSET_JERK = _tt.get("CurveOnsetJerk", 1.5)                   # m/s^3
RELEASE_JERK = _tt.get("CurveReleaseJerk", 1.2)               # m/s^3
CURVE_LEAD_S = 0.5             # s, reach the curve speed this long (plus the actuator delay) before the point
START_DECEL = 0.15             # m/s^2, braking starts once the request is stronger than this (no debounce)
HOLD_LEAK = 0.3                # m/s^3, how fast held braking may ease while the car is still above the curve speed
MIN_NODE_SPEED = 5.0           # m/s, skip nodes the model plans to drive slower than this
MIN_CURVATURE = 1e-4           # 1/m, straighter than this never limits speed
MAX_FLOOR = 3.5                # m/s^2, never a deeper floor than the planner's own ACCEL_MIN
MIN_DISTANCE = 5.0             # m, floor on the braking distance
DEFAULT_ACTION_DELAY = 0.35    # s, AP1 longitudinalActuatorDelay (Pre-AP 0.4 comes from CarParams)
MAX_ACTION_DELAY = 1.0         # s, same bound as the Actuator Delay row
DT_MIN, DT_MAX = 0.01, 0.2     # s, elapsed model time bounds (ap1_curve_arbitration.ModelClock)

# mapd v2 trigger rule for mapCurveSpeed (map_curve.go): the values mapd_v2.settings_json writes for every personality.
MAPD_ACCEL = 1.2               # m/s^2, target_speed_accel
MAPD_JERK = 0.6                # m/s^3, target_speed_jerk
MAPD_TIME_OFFSET = 10.0        # s, curve_target_speed_time_offset (mapd_v2.MAP_CURVE_TIME_OFFSET, test_mapd_v2 checks)
MAP_HORIZON_M = 500.0          # m, road mapd always has loaded ahead (mapd_v2.MAP_HORIZON_M, mapd MIN_WAY_DIST)
MAP_SPEED_STEP = 0.1           # m/s, a mapCurveSpeed change larger than this is a different curve (distance re-seeded)
MAP_REFINE_RATIO = 0.75        # a lower mapd value at least this fraction of the old one is the same bend measured again, closer
MAP_SEED_MARGIN_S = 1.0        # s of travel taken off the seed: mapd checks its trigger once per GPS fix, with its own aEgo
MAP_GAP_S = 3.0                # s, a mapd curve value that drops to 0 and returns within this is the same curve (mapd briefly
                               # loses the curve when it switches to the next way)
MAPD_CURVE_CALC_OFFSET = 10.0 * 0.44704   # m/s, mapd CURVE_CALC_OFFSET: mapd skips curves faster than vEgo + this
MAP_GATE_MARGIN = 0.5          # m/s, tolerance on that skip rule
MAPD_LATCH_EXTRA_M = 15.0      # m, mapd stores a curve's trigger distance plus this once it reports the curve (map_curve.go)

# Hard acceleration latch. mapd computes a curve's trigger distance from the instantaneous aEgo and stores it for that curve
# (map_curve.go: TriggerDistance), so a hard acceleration makes mapd report a curve from far away and keep reporting it.
# A launch at +4.8 m/s^2 latched a bend 710 m ahead (normal trigger 167 m), one at +7.0 m/s^2 a bend 1978 m ahead
# (normal 180 m). The planner then knows only that such a curve is within mapd's own (inflated) distance.
HARD_ACCEL = 1.5               # m/s^2, above this a new mapd curve value is taken as a hard acceleration latch
SKIP_LOOKBACK_S = 1.0          # s, a value mapd's own skip rule hid within this long may be a near curve: no latch then

# Arrival check: a map curve the planner has counted down to (0 m) and that cannot still be ahead by mapd's own rule
# (its uncapped trigger distance is also driven) is dropped when the car keeps driving straight past it. Thresholds from
# logged drives: while the planner held a curve that was not there, the measured lateral accel stayed at or below
# 0.42 m/s^2 and the nearest model bend was 138 mph or straighter; through the real map curves the car reached (counted
# down to 0 m) it peaked at 0.72 to 1.72 m/s^2. The longest straight run before a real curve began after the countdown
# reached 0 m was 2.2 s, so the time alone is not enough: the uncapped distance (bound) and the model bend check are what
# kept that curve, and both stay required.
ARRIVAL_LAT_ACCEL = 0.5        # m/s^2, measured lateral accel at or above this = the car is turning (keep the curve)
ARRIVAL_STRAIGHT_S = 2.0       # s of straight driving past the countdown before the curve is dropped
ARRIVAL_VISION_M = 100.0       # m, a model bend this close ...
ARRIVAL_VISION_RATIO = 1.5     # ... no faster than this times the map curve speed also keeps the curve
GHOST_MAX_M = 3000.0           # m, a dropped value is ignored at most this far (1.5 x the farthest latch seen, 1978 m)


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


def vision_curve_points(x_path, v_path, yaw_rate_path, t_path, a_lat):
  """(distance m, curve speed m/s) arrays for the model path nodes that limit speed (both empty when none do)."""
  try:
    x, v, yaw, t = (np.asarray(a, dtype=float) for a in (x_path, v_path, yaw_rate_path, t_path))
  except (TypeError, ValueError):
    return np.zeros(0), np.zeros(0)
  n = min(len(x), len(v), len(yaw), len(t))
  if n == 0 or not (math.isfinite(a_lat) and a_lat > 0.0):
    return np.zeros(0), np.zeros(0)
  x, v, yaw, t = x[:n], v[:n], yaw[:n], t[:n]
  usable = np.isfinite(x) & np.isfinite(v) & np.isfinite(yaw) & np.isfinite(t) & (v >= MIN_NODE_SPEED) & (t > 0.0)
  lat = np.where(usable, np.abs(np.where(usable, yaw * v, 0.0)), 0.0)
  lat = np.where(usable, _median3(lat), 0.0)
  k = lat / np.clip(np.where(usable, v, MIN_NODE_SPEED), MIN_NODE_SPEED, None) ** 2
  limit = usable & (k > MIN_CURVATURE)
  v_curve = np.sqrt(a_lat / np.where(limit, k, 1.0))
  return x[limit], v_curve[limit]


def jerk_limited_distance(v0: float, a0: float, v_target: float, a_max: float = MAPD_ACCEL, j_max: float = MAPD_JERK) -> float:
  """mapd v2 CalculateJerkLimitedDistance for slowing down (v_target < v0): jerk from a0 to -a_max, then constant
  -a_max until v_target (no final jerk phase, as in mapd). Distance in m, >= 0."""
  v0, a0, v_target = float(v0), float(a0), float(v_target)
  if not (math.isfinite(v0) and math.isfinite(a0) and math.isfinite(v_target)) or v_target >= v0:
    return 0.0
  a_t = -a_max
  j = j_max if a0 < a_t else -j_max
  t1 = abs((a_t - a0) / j) if abs(a_t - a0) >= 1e-3 else 0.0
  v1 = v0 + a0 * t1 + 0.5 * j * t1 * t1
  a1 = a_t
  if t1 > 0.0 and v1 <= v_target:
    disc = a0 * a0 - 2.0 * j * (v0 - v_target)
    if disc >= 0.0:
      roots = [r for r in ((-a0 + math.sqrt(disc)) / j, (-a0 - math.sqrt(disc)) / j) if r > 0.0]
      if roots:
        t1 = min(roots)
    v1, a1 = v_target, a0 + j * t1
  d1 = v0 * t1 + 0.5 * a0 * t1 * t1 + j * t1 ** 3 / 6.0
  d2 = 0.0
  if v1 - v_target > 1e-3 and abs(a1) > 1e-3:
    t2 = (v_target - v1) / a1
    d2 = v1 * t2 + 0.5 * a1 * t2 * t2
  return max(d1 + d2, 0.0)


def map_trigger_distance(v_ego: float, a_ego: float, v_map: float) -> float:
  """Distance (m) at which mapd v2 starts reporting a curve whose speed is v_map (at mapd's own lateral accel). Never
  more than the road mapd is sure to have loaded (MAP_HORIZON_M): a curve that only comes into the loaded map is
  reported there, and a shorter seed only brakes earlier."""
  return min(jerk_limited_distance(v_ego, a_ego, v_map) + MAPD_TIME_OFFSET * max(float(v_map), 0.0), MAP_HORIZON_M)


def _mapd_jerk_distance(v0: float, a0: float, v_target: float, a_max: float = MAPD_ACCEL, j_max: float = MAPD_JERK) -> float:
  """mapd v2 CalculateJerkLimitedDistance in both directions (math/jerk_calc.go): jerk from a0 toward +-a_max, then
  constant accel until v_target. Unlike jerk_limited_distance it also covers v_target above v0 (mapd reports curves up to
  vEgo + 10 mph), as mapd computes it. Distance in m, may be 0."""
  accelerating = v_target > v0
  if accelerating:
    a_t, j = a_max, (-j_max if a0 > a_max else j_max)
  else:
    a_t, j = -a_max, (j_max if a0 < -a_max else -j_max)
  a_diff = a_t - a0
  if abs(a_diff) < 1e-3:
    t1, v1, d1, a1 = 0.0, v0, 0.0, a0
  else:
    t1 = abs(a_diff / j)
    v_after = v0 + a0 * t1 + 0.5 * j * t1 * t1
    reached = (accelerating and v_after >= v_target) or (not accelerating and v_after <= v_target)
    if reached:
      a, b, c = 0.5 * j, a0, v0 - v_target
      disc = b * b - 4.0 * a * c
      if disc < 0.0:
        v1, a1 = v_after, a_t
      else:
        sq = math.sqrt(disc)
        r1, r2 = (-b + sq) / (2.0 * a), (-b - sq) / (2.0 * a)
        if r1 > 0.0 and (r2 <= 0.0 or r1 < r2):
          t1 = r1
        elif r2 > 0.0:
          t1 = r2
        v1, a1 = v_target, a0 + j * t1
    else:
      v1, a1 = v_after, a_t
    d1 = v0 * t1 + 0.5 * a0 * t1 * t1 + j * t1 ** 3 / 6.0
  rem = v_target - v1
  d2 = 0.0
  if ((accelerating and rem > 1e-3) or (not accelerating and rem < -1e-3)) and abs(a1) > 1e-3:
    t2 = rem / a1
    d2 = v1 * t2 + 0.5 * a1 * t2 * t2
  return d1 + d2


def mapd_latch_distance(v_ego: float, a_ego: float, v_map: float) -> float:
  """mapd's own trigger distance for a curve at v_map, uncapped, plus the MAPD_LATCH_EXTRA_M it stores: the farthest the
  curve can be when mapd first reports it with this vEgo / aEgo (m, >= MAPD_LATCH_EXTRA_M)."""
  v_map = max(_finite(v_map, 0.0), 0.0)
  d = _mapd_jerk_distance(max(_finite(v_ego, 0.0), 0.0), _finite(a_ego, 0.0), v_map) + MAPD_TIME_OFFSET * v_map
  return max(_finite(d, 0.0), 0.0) + MAPD_LATCH_EXTRA_M


class MapCurveMemory:
  """What the planner keeps about mapd's values across its own resets (disengage, Map Curve Speed gaps), fed every
  planner tick while Curve Speed Control and Map Curve Speed are on, engaged or not:
    * latches: curves mapd first reported while the car accelerated harder than HARD_ACCEL, with the farthest they can
      still be (mapd's inflated trigger distance, counted down with the distance driven);
    * ghost: a value the arrival check found to be no curve at the car. It is ignored until mapd's value changes, mapd
      reports no curve for MAP_GAP_S while its skip rule does not explain it, or after GHOST_MAX_M driven."""

  def __init__(self):
    self.reset()

  def reset(self):
    self.latches = []      # [mapd value m/s, farthest distance m]
    self.ghost = None      # [mapd value m/s, s without a report, m driven]
    self._last = 0.0       # mapd value last tick (m/s, 0 = none)
    self._hist = []        # (age s, speed m/s) over SKIP_LOOKBACK_S

  def _match(self, raw):
    for latch in self.latches:
      if abs(latch[0] - raw) <= MAP_SPEED_STEP:
        return latch
    return None

  def latch_bound(self, raw: float) -> float | None:
    raw = _finite(raw, 0.0)
    latch = self._match(raw) if raw > 0.0 else None
    return None if latch is None else float(latch[1])

  def is_ghost(self, raw: float) -> bool:
    raw = _finite(raw, 0.0)
    return self.ghost is not None and raw > 0.0 and abs(raw - self.ghost[0]) <= MAP_SPEED_STEP

  def add_ghost(self, raw: float) -> None:
    raw = _finite(raw, 0.0)
    if raw > 0.0:
      self.ghost = [raw, 0.0, 0.0]

  def observe(self, v_map_raw: float, v_ego: float, a_ego: float, dt: float) -> None:
    raw = _finite(v_map_raw, 0.0)
    raw = raw if raw > 0.0 else 0.0
    v = max(_finite(v_ego, 0.0), 0.0)
    a = _finite(a_ego, 0.0)
    dt = max(_finite(dt, 0.0), 0.0)
    driven = v * dt
    for latch in self.latches:
      latch[1] -= driven
    self.latches = [latch for latch in self.latches if latch[1] > 0.0]
    self._hist = [(age + dt, sp) for age, sp in self._hist if age + dt <= SKIP_LOOKBACK_S]
    slowest = min([sp for _, sp in self._hist] + [v])
    if raw > 0.0 and abs(raw - self._last) > MAP_SPEED_STEP and a > HARD_ACCEL and self._match(raw) is None:
      # Only when mapd's skip rule (curves faster than vEgo + 10 mph are not reported) did not hide this value in the
      # last second: a curve it just stopped skipping may be near, so it keeps the normal (nearer) seed.
      if slowest + MAPD_CURVE_CALC_OFFSET >= raw + MAP_GATE_MARGIN:
        self.latches.append([raw, mapd_latch_distance(v, a, raw)])
    g = self.ghost
    if g is not None:
      g[2] += driven
      if raw > 0.0:
        g[1] = 0.0
        if abs(raw - g[0]) > MAP_SPEED_STEP:
          self.ghost = None
      else:
        g[1] += dt
        skipped_by_mapd = v + MAPD_CURVE_CALC_OFFSET < g[0] + MAP_GATE_MARGIN
        if g[1] > MAP_GAP_S and not skipped_by_mapd:
          self.ghost = None
      if self.ghost is not None and g[2] > GHOST_MAX_M:
        self.ghost = None
    self._hist.append((0.0, v))
    self._last = raw


class MapCurvePoint:
  """Distance to the curve mapd reports. Seeded from mapd's trigger rule when a new value appears, then counted down
  with the distance driven (floored at 0: the curve is here).

  A value that drops to 0 is kept and counted down (same speed, same place) instead of being forgotten:
    * for up to MAP_GAP_S (mapd briefly loses the curve, for example when it switches to the next way), or
    * for as long as mapd's own skip rule explains the 0 (the car is more than MAPD_CURVE_CALC_OFFSET below the curve
      speed, so mapd does not report it).
  It is dropped when the countdown reaches 0 (the curve is behind) or the gap outlasts both rules.
  When the same value returns after a gap, the distance is the nearer of the countdown and a fresh trigger seed (mapd
  reporting again means the curve is inside its trigger distance), so a gap can only move the curve closer, never farther.

  A slightly lower value (down to MAP_REFINE_RATIO of the old one) while the point is still ahead is the same bend
  measured again as it gets closer: the point keeps its counted-down distance (see update), not a fresh seed."""

  def __init__(self):
    self.reset()

  def reset(self):
    self.speed = 0.0       # mapd's value this point was seeded for (m/s, mapd's lateral accel)
    self.cap = 0.0         # the planner's curve speed for this point (m/s), kept through a gap
    self.distance = 0.0    # m
    self.gap = 0.0         # s since mapd last reported this value (0 = reported this tick)
    self.bound = 0.0       # m, farthest the curve can still be by mapd's own (uncapped) trigger rule, counted down
    self.hold = None       # [cap m/s, distance m]: a nearer point kept when a hard acceleration latch replaced it
    self.latched = False   # seeded from a hard acceleration latch (see dormant)

  def _seed(self, v_map_raw: float, v_ego: float, a_ego: float) -> float:
    return max(map_trigger_distance(v_ego, a_ego, v_map_raw) - max(float(v_ego), 0.0) * MAP_SEED_MARGIN_S, 0.0)

  def _count_hold(self, driven: float) -> None:
    if self.hold is not None:
      self.hold[1] -= driven
      if self.hold[1] <= 0.0:
        self.hold = None

  def _drop(self) -> None:
    hold = self.hold
    self.reset()
    self.hold = hold

  def update(self, v_map_raw: float, v_ego: float, a_ego: float, dt: float, cap: float = 0.0,
             latch_bound: float | None = None) -> float | None:
    """latch_bound: MapCurveMemory.latch_bound for this value (a hard acceleration latch: the curve is somewhere within
    that distance), None = a normal report."""
    v_map_raw = _finite(v_map_raw, 0.0)
    v = max(_finite(v_ego, 0.0), 0.0)
    dt = max(_finite(dt, 0.0), 0.0)
    self._count_hold(v * dt)
    latched = latch_bound is not None and math.isfinite(latch_bound) and latch_bound > 0.0
    if v_map_raw <= 0.0:
      if self.speed <= 0.0:
        return None
      # mapd stopped reporting: keep the point and count it down
      self.gap += dt
      self.distance = max(self.distance - v * dt, 0.0)
      self.bound = max(self.bound - v * dt, 0.0)
      skipped_by_mapd = v + MAPD_CURVE_CALC_OFFSET < self.speed + MAP_GATE_MARGIN
      if self.distance <= 0.0 or (self.gap > MAP_GAP_S and not skipped_by_mapd):
        self._drop()
        return None
      return self.distance
    returning = self.gap > 0.0
    self.gap = 0.0
    if self.speed <= 0.0 or v_map_raw < self.speed - MAP_SPEED_STEP:
      counted = max(self.distance - v * dt, 0.0)
      if latched:
        # A hard acceleration latch: mapd reports this curve from as far as latch_bound, so braking for it starts from
        # there, not from the capped normal seed. A nearer point that was still ahead is kept until the car reaches it.
        if self.speed > 0.0 and self.cap > 0.0 and counted > MIN_DISTANCE and (self.hold is None or counted < self.hold[1]):
          self.hold = [self.cap, counted]
        seed = max(latch_bound - v * MAP_SEED_MARGIN_S, 0.0)
        bound = latch_bound
        self.latched = True
      else:
        # New or slower: that curve has just come inside mapd's trigger distance, so it is at most that far (a little
        # closer by the time mapd notices: MAP_SEED_MARGIN_S).
        seed = self._seed(v_map_raw, v, a_ego)
        if self.speed > 0.0 and v_map_raw >= MAP_REFINE_RATIO * self.speed and counted > MIN_DISTANCE:
          # Refined, not new: mapd measures a bend more tightly as it comes into range (the far value is the coarse one), so
          # a slightly lower value while the point it reported is still ahead is that same bend. Keep the counted-down
          # distance instead of re-seeding it a whole trigger distance back, which hid a bend only metres ahead; the nearer
          # of the two stays (the point can only move closer). A much lower value is another, tighter curve: seeded as before.
          seed = min(seed, counted)
        bound = mapd_latch_distance(v, a_ego, v_map_raw)
        self.latched = False
      self.speed = v_map_raw
      self.distance = seed
      self.bound = max(bound, seed)
    elif v_map_raw > self.speed + MAP_SPEED_STEP:
      # Faster: the slower curve (or its tightest part) is behind the car and mapd now reports a curve it triggered
      # earlier, while the slower one hid it. How far it is is unknown (at most its trigger distance), so take it as here,
      # unless it is a hard acceleration latch (then it is somewhere within latch_bound, as above).
      self.speed = v_map_raw
      self.distance = max(latch_bound - v * MAP_SEED_MARGIN_S, 0.0) if latched else 0.0
      self.latched = latched
      self.bound = max(latch_bound if latched else mapd_latch_distance(v, a_ego, v_map_raw), self.distance)
    else:
      self.distance = max(self.distance - v * dt, 0.0)
      self.bound = max(self.bound - v * dt, self.distance)
      if returning:
        # Same curve back after a gap: never farther than mapd's trigger says (the nearer estimate wins).
        seed = max(latch_bound - v * MAP_SEED_MARGIN_S, 0.0) if latched else self._seed(v_map_raw, v, a_ego)
        self.distance = min(self.distance, seed)
        self.latched = self.latched and latched
    cap = _finite(cap, 0.0)
    if cap > 0.0:
      self.cap = cap
    return self.distance

  def dormant(self, v_ego: float, a_ego: float) -> bool:
    """A hard acceleration latch still farther than the normal start distance: the distance a curve of this speed is
    first reported from without the acceleration burst (map_trigger_distance with the accel limited to 0..HARD_ACCEL).
    It is counted down but left out of the envelope until then, so it neither brakes nor holds cruise accel nor shows,
    exactly as mapd would not have reported it yet."""
    if not self.latched or self.speed <= 0.0:
      return False
    a = float(np.clip(_finite(a_ego, 0.0), 0.0, HARD_ACCEL))
    return self.distance > map_trigger_distance(max(_finite(v_ego, 0.0), 0.0), a, self.speed)


def blend_curve_target(v_vis: float, v_map: float, vision_near: bool, a_lat: float, lift: float) -> float:
  """One curve target from the vision speed v_vis (inf = no vision curve point) and the map speed
  v_map (0 = no map curve), both before any increase.

  Both present: agreement = exp(-|v_vis - v_map| / BLEND_SIGMA). Above BLEND_AGREEMENT_MIN the blend leans to the higher
  speed, mixed with a weighted mean that leans to vision when vision_near (w_vis 1.0, else 0.4; w_map = 1 - w_vis / 2).
  Below it the lower speed is used. One source: that source. The blend is then lifted by the factor lift (Increase Curve
  Target Speed) and capped at the speed for TESLA_COMFORT_LAT_ACCEL on the trusted source's curvature (v_trusted *
  sqrt(TESLA_COMFORT_LAT_ACCEL / a_lat); trusted = vision when vision_near, else the map, or vision when there is no map)
  and at BLEND_MAX_OVERSHOOT times the higher source. The result is never below the lower source. NaN = no source."""
  vis_ok = math.isfinite(v_vis) and v_vis > 0.0
  map_ok = math.isfinite(v_map) and v_map > 0.0
  if not vis_ok and not map_ok:
    return math.nan
  if vis_ok and map_ok:
    agreement = math.exp(-abs(v_vis - v_map) / BLEND_SIGMA)
    if agreement > BLEND_AGREEMENT_MIN:
      w_vis = 1.0 if vision_near else 0.4
      w_map = 1.0 - w_vis * 0.5
      mean = (w_vis * v_vis + w_map * v_map) / (w_vis + w_map)
      v_blend = agreement * max(v_vis, v_map) + (1.0 - agreement) * mean
    else:
      v_blend = min(v_vis, v_map)
  else:
    v_blend = v_vis if vis_ok else v_map
  lift = lift if math.isfinite(lift) and lift >= 1.0 else 1.0
  v_lifted = v_blend * lift

  if vis_ok and (vision_near or not map_ok):
    v_trusted = v_vis
  else:
    v_trusted = v_map
  a = a_lat if math.isfinite(a_lat) and a_lat > 0.0 else TESLA_CSC_MAX_LAT_ACCEL
  v_physics = v_trusted * math.sqrt(TESLA_COMFORT_LAT_ACCEL / a)
  hi = max(v_vis if vis_ok else 0.0, v_map if map_ok else 0.0)
  lo = min(v_vis if vis_ok else math.inf, v_map if map_ok else math.inf)
  return max(min(v_lifted, v_physics, hi * BLEND_MAX_OVERSHOOT), lo)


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


class CurveSpeedPlanner:
  """The curve candidate (a_curve <= 0) and the cruise accel ceiling, from the fused envelope."""

  def __init__(self):
    self.map_point = MapCurvePoint()
    self.map_memory = MapCurveMemory()   # kept through reset(): it is about mapd's values, not this braking
    self.reset()

  def reset(self):
    self.a_curve = 0.0                 # shaped request (<= 0), the planner candidate
    self.env = 0.0                     # held envelope before the onset / release ramps (<= 0)
    self.raw = 0.0                     # strongest kinematic request this tick (<= 0)
    self.floor = A_MIN                 # strongest request allowed this tick (<= 0): CurveMaxDecel, or the pedal's limit on Pre-AP
    self.v_limit = math.inf            # lowest curve speed ahead (m/s)
    self.landing_cap = 0.0             # m/s^2 (>= 0)
    self.cruise_ceiling = math.inf     # m/s^2, cap on positive cruise accel
    self.limiting = False              # the car is above the lowest curve speed ahead
    self.map_distance = None           # m to the mapd curve, None = none
    self.map_dormant = False           # the map curve is a hard acceleration latch still beyond the normal start distance
    self.blend_target = math.nan       # blended and lifted curve target this tick (m/s), NaN = blend not applied
    self.map_point.reset()
    self.straight_s = 0.0              # s driven straight with the map curve counted down to the car (arrival check)

  @property
  def braking(self) -> bool:
    return self.a_curve < 0.0

  def update(self, v_ego, dt, a_lat, action_delay=DEFAULT_ACTION_DELAY, vision=None, map_speed=0.0, map_speed_raw=0.0,
             a_ego=0.0, active=True, floor=None, lat_accel=math.nan, target_scale=None) -> float:
    """vision: (distance array, curve speed array) from vision_curve_points; map_speed: mapd curve speed rescaled to
    a_lat (0 = none), map_speed_raw: mapd's own value (for its trigger distance). floor: the strongest request allowed
    (pedal_curve_floor on Pre-AP; None = CurveMaxDecel, as on AP1). lat_accel: measured lateral accel (m/s^2, NaN =
    unknown, which never drops a map curve). target_scale: the Increase Curve Target Speed factor used as the one lift at
    the end of the blend (None = curve_target_speed_scale()). With the blend on, map_speed must be the map speed before
    that increase. Returns a_curve."""
    dt = float(np.clip(_finite(dt, DT_MAX), DT_MIN, DT_MAX))
    delay = float(np.clip(_finite(action_delay, DEFAULT_ACTION_DELAY), 0.0, MAX_ACTION_DELAY))
    v_ego = _finite(v_ego, math.nan)
    if not active or not math.isfinite(v_ego):
      self.map_point.reset()
      self.map_distance = None
      self.map_dormant = False
      self.straight_s = 0.0
      d, vc = np.zeros(0), np.zeros(0)
      n_vision, map_index = 0, None
      v_ego = max(_finite(v_ego, 0.0), 0.0)
    else:
      v_ego = max(v_ego, 0.0)
      d, vc = vision if vision is not None else (np.zeros(0), np.zeros(0))
      d, vc = np.asarray(d, dtype=float), np.asarray(vc, dtype=float)
      n_vision = len(vc)
      map_index = None
      map_speed = _finite(map_speed, 0.0)
      # map_speed 0 = mapd reports no curve this tick; MapCurvePoint keeps a point it already had through a short gap
      raw = map_speed_raw if map_speed > 0.0 else 0.0
      if self.map_memory.is_ghost(raw):
        raw, map_speed = 0.0, 0.0   # a value the arrival check found to be no curve at the car
      latch_bound = self.map_memory.latch_bound(raw) if raw > 0.0 else None
      if latch_bound is None:
        self.map_distance = self.map_point.update(raw, v_ego, a_ego, dt, cap=map_speed)
      else:
        self.map_distance = self.map_point.update(raw, v_ego, a_ego, dt, cap=map_speed, latch_bound=latch_bound)
      self._arrival(raw, d, vc, lat_accel, dt)
      self.map_dormant = self.map_distance is not None and self.map_point.dormant(v_ego, a_ego)
      if self.map_distance is not None and not self.map_dormant:
        map_index = len(vc)
        d, vc = np.append(d, self.map_distance), np.append(vc, map_speed if map_speed > 0.0 else self.map_point.cap)
      if self.map_point.hold is not None:
        d, vc = np.append(d, self.map_point.hold[1]), np.append(vc, self.map_point.hold[0])

    self.blend_target = math.nan
    if CURVE_BLEND_LIFT and active and len(vc):
      d, vc = self._blend(d, vc, n_vision, map_index, a_lat, target_scale)

    if len(vc):
      d_eff = np.clip(d - v_ego * (CURVE_LEAD_S + delay), MIN_DISTANCE, None)
      margin = (vc ** 2 - v_ego ** 2) / (2.0 * d_eff)    # < 0: decel needed, > 0: accel still allowed
      self.v_limit = float(np.min(vc))
      self.raw = float(min(np.min(margin), 0.0))
      self.cruise_ceiling = float(max(np.min(margin), 0.0))
    else:
      self.v_limit, self.raw, self.cruise_ceiling = math.inf, 0.0, math.inf
    if not active:
      self.v_limit, self.raw, self.cruise_ceiling = math.inf, 0.0, math.inf

    gap = v_ego - self.v_limit if math.isfinite(self.v_limit) else -math.inf
    self.landing_cap = landing_decel(gap, delay)
    self.limiting = self.landing_cap > 0.0

    fl = A_MIN
    if floor is not None and math.isfinite(floor) and floor < A_MIN:
      fl = max(float(floor), -MAX_FLOOR)
    self.floor = fl
    e = max(self.raw, fl, -self.landing_cap)
    if e > -START_DECEL:
      e = 0.0
    if self.limiting:
      env = min(e, self.env + HOLD_LEAK * dt)      # hold: ease only slowly while the car is above the curve speed
    else:
      env = e if e < self.env else min(0.0, self.env + RELEASE_JERK * dt)
    self.env = max(env, -self.landing_cap, fl)

    if self.env < self.a_curve:
      self.a_curve = max(self.env, self.a_curve - ONSET_JERK * dt)
    else:
      self.a_curve = min(self.env, self.a_curve + RELEASE_JERK * dt)
    return self.a_curve


  def _blend(self, d, vc, n_vision, map_index, a_lat, target_scale):
    """Blend the vision curve speed and the map curve speed, lift once, and put the target into the envelope: the vision
    nodes taking part in the blend and the map point that are slower than the target are raised to it (never lowered).
    A tighter vision bend beyond BLEND_VISION_HORIZON and a held map point from a hard acceleration latch stay as they
    are."""
    vd, vvc = d[:n_vision], vc[:n_vision]
    in_h = vd <= BLEND_VISION_HORIZON
    beyond = ~in_h
    if np.any(in_h):
      v_vis = float(np.min(vvc[in_h]))
      # A node beyond the horizon that is no slower than v_vis is the same bend (or a gentler one) continuing past it:
      # it is lifted with the blend, otherwise it would keep the unlifted speed and undo the lift. A slower node beyond
      # the horizon is a tighter bend further on and stays as it is.
      part = in_h | (beyond & (vvc >= v_vis))
    elif np.any(beyond):
      # The bend is only seen beyond the horizon: blend it as vision, so the target does not step when it comes inside.
      v_vis = float(np.min(vvc[beyond]))
      part = beyond & (vvc >= v_vis)
    else:
      v_vis = math.inf
      part = in_h
    v_map = float(vc[map_index]) if map_index is not None else 0.0
    vision_near = bool(len(vd)) and float(np.min(vd)) < BLEND_D_NEAR
    lift = curve_target_speed_scale() if target_scale is None else _finite(target_scale, 1.0)
    target = blend_curve_target(v_vis, v_map, vision_near, _finite(a_lat, TESLA_CSC_MAX_LAT_ACCEL), lift)
    if not math.isfinite(target):
      return d, vc
    self.blend_target = target
    vc = vc.copy()
    raise_mask = np.zeros(len(vc), dtype=bool)
    raise_mask[:n_vision] = part
    if map_index is not None:
      raise_mask[map_index] = True
    vc[raise_mask & (vc < target)] = target
    return d, vc

  def _arrival(self, raw, d, vc, lat_accel, dt) -> None:
    """Drop a map curve the car has reached (counted down to 0 m, and its uncapped mapd distance driven too) while the
    car keeps driving straight for ARRIVAL_STRAIGHT_S: measured lateral accel below ARRIVAL_LAT_ACCEL and no model bend
    within ARRIVAL_VISION_M that is at most ARRIVAL_VISION_RATIO x the map curve speed. Its value is then ignored
    (MapCurveMemory.ghost). Any sign of a turn, an unknown lateral accel or the curve still possibly ahead keeps it, and
    the vision points are never touched, so a real curve is always braked for."""
    p = self.map_point
    if self.map_distance is None or raw <= 0.0 or p.distance > 0.0 or p.bound > 0.0:
      self.straight_s = 0.0
      return
    lat = _finite(lat_accel, math.nan)
    vision_turn = bool(len(vc)) and p.cap > 0.0 and bool(np.any((d <= ARRIVAL_VISION_M) & (vc <= ARRIVAL_VISION_RATIO * p.cap)))
    if not math.isfinite(lat) or abs(lat) >= ARRIVAL_LAT_ACCEL or vision_turn:
      self.straight_s = 0.0
      return
    self.straight_s += dt
    if self.straight_s >= ARRIVAL_STRAIGHT_S:
      self.map_memory.add_ghost(p.speed)
      p._drop()
      self.map_distance = None
      self.straight_s = 0.0


def curve_speed_planner_for(CP, pedal_ok: bool | None = None):
  """CurveSpeedPlanner where CSC is supported (csc_platform.csc_supported: AP1 with openpilot longitudinal, or Pre-AP
  with openpilot longitudinal and a calibrated pedal). None for every other car, stock ACC and no-pedal Pre-AP."""
  from openpilot.selfdrive.controls.lib.csc_platform import csc_supported
  return CurveSpeedPlanner() if csc_supported(CP, pedal_ok) else None
