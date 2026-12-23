"""Map curve arrival check and hard acceleration latch (curve_speed_planner MapCurveMemory / MapCurvePoint /
CurveSpeedPlanner._arrival, fed by Ap1CurveSpeed._observe_map). Synthetic, no mapd.

* A map curve the planner has counted down to the car (and that mapd's own uncapped distance says cannot still be ahead)
  is dropped after ARRIVAL_STRAIGHT_S of straight driving, and that same value is ignored until mapd's value changes.
* Turning, an unknown lateral accel, a model bend or the curve still possibly ahead keep it: a real curve is always braked.
* A new value that appears while the car accelerates harder than HARD_ACCEL is placed at mapd's inflated distance and
  stays out of the envelope until it is within the normal start distance.
* a_curve is never positive and nothing here raises a speed."""
import math

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib import curve_speed_planner as C
from openpilot.selfdrive.controls.lib.curve_speed_planner import (ARRIVAL_LAT_ACCEL, ARRIVAL_STRAIGHT_S, GHOST_MAX_M,
                                                                  HARD_ACCEL, MAP_GAP_S, MAPD_CURVE_CALC_OFFSET,
                                                                  TESLA_CSC_MAX_LAT_ACCEL, CurveSpeedPlanner,
                                                                  MapCurveMemory, MapCurvePoint, map_trigger_distance,
                                                                  mapd_latch_distance, vision_curve_points)
from openpilot.selfdrive.modeld.constants import ModelConstants

T = np.array(ModelConstants.T_IDXS)
DT = 0.05
LAT = TESLA_CSC_MAX_LAT_ACCEL
MPH = 0.44704


def straight_vision(v):
  x = v * T
  return vision_curve_points(x, np.full(len(T), v), np.zeros(len(T)), T, LAT)


def bend_vision(v, start_m, k):
  x = v * T
  return vision_curve_points(x, np.full(len(T), v), np.where(x >= start_m, k * v, 0.0), T, LAT)


class Drive:
  """CurveSpeedPlanner fed like Ap1CurveSpeed does: memory observed every tick, then update (map cap = mapd value)."""
  def __init__(self, v=13.0):
    self.p = CurveSpeedPlanner()
    self.v = v
    self.log = []

  def tick(self, raw, a_ego=0.0, lat=0.1, vision=None, active=True, v=None):
    v = self.v if v is None else v
    self.p.map_memory.observe(raw, v, a_ego, DT)
    a = self.p.update(v, DT, LAT, 0.35, vision=straight_vision(v) if vision is None else vision, map_speed=raw,
                      map_speed_raw=raw, a_ego=a_ego, active=active, lat_accel=lat)
    self.log.append(a)
    assert a <= 0.0 and self.p.cruise_ceiling >= 0.0
    return a

  def run(self, seconds, raw, **kw):
    for _ in range(int(round(seconds / DT))):
      self.tick(raw, **kw)


V_MAP = 28.6 * MPH   # the logged false value


def arrived(d):
  return d.p.map_point.speed > 0.0 and d.p.map_point.distance <= 0.0 and d.p.map_point.bound <= 0.0


def drive_to_arrival(d, raw=V_MAP, **kw):
  for _ in range(4000):
    d.tick(raw, **kw)
    if arrived(d):
      return
  raise AssertionError("never counted down")


def test_straight_past_the_countdown_drops_the_curve_and_ignores_that_value():
  d = Drive(13.0)
  drive_to_arrival(d)
  d.run(ARRIVAL_STRAIGHT_S - 0.2, V_MAP)
  assert d.p.map_distance is not None            # not yet
  d.run(0.4, V_MAP)
  assert d.p.map_distance is None and d.p.map_memory.is_ghost(V_MAP)
  d.run(10.0, V_MAP)                               # mapd keeps reporting the same value: still ignored
  assert d.p.map_distance is None and d.p.v_limit == math.inf
  assert d.log[-1] == 0.0 and d.p.cruise_ceiling == math.inf


@pytest.mark.parametrize("keep", ["turning", "nan", "vision_bend", "left_turn"])
def test_any_sign_of_a_turn_keeps_the_curve(keep):
  d = Drive(13.0)
  drive_to_arrival(d)
  kw = {"turning": dict(lat=ARRIVAL_LAT_ACCEL + 0.05), "left_turn": dict(lat=-(ARRIVAL_LAT_ACCEL + 0.05)),
        "nan": dict(lat=math.nan), "vision_bend": dict(vision=bend_vision(13.0, 30.0, 1.0 / 60.0))}[keep]
  d.run(10.0, V_MAP, **kw)
  assert d.p.map_distance == 0.0 and not d.p.map_memory.is_ghost(V_MAP)
  from openpilot.selfdrive.controls.lib.curve_speed_planner import curve_target_speed_scale
  assert d.p.v_limit <= V_MAP * curve_target_speed_scale() + 1e-6   # kept; lifted once at the end of the blend


def test_turning_restarts_the_straight_timer():
  d = Drive(13.0)
  drive_to_arrival(d)
  for _ in range(5):
    d.run(ARRIVAL_STRAIGHT_S * 0.8, V_MAP)
    d.run(0.1, V_MAP, lat=1.0)
  assert d.p.map_distance == 0.0


def test_not_dropped_while_mapd_distance_says_it_may_still_be_ahead():
  # 74 mph toward a 26 mph curve: the capped seed (500 m horizon) runs out long before mapd's own distance
  v, raw = 74 * MPH, 26.5 * MPH
  assert mapd_latch_distance(v, 0.0, raw) > map_trigger_distance(v, 0.0, raw)
  p = MapCurvePoint()
  p.update(raw, v, 0.0, DT)
  assert p.bound > p.distance
  d = Drive(v)
  for _ in range(int(25.0 / DT)):
    d.tick(raw, vision=straight_vision(v))
    if d.p.map_point.distance <= 0.0:
      break
  assert d.p.map_point.distance <= 0.0 and d.p.map_point.bound > 0.0
  d.run(ARRIVAL_STRAIGHT_S * 2, raw)
  assert d.p.map_distance == 0.0 and not d.p.map_memory.is_ghost(raw)


def test_dropped_value_returns_when_mapd_value_changes():
  d = Drive(13.0)
  drive_to_arrival(d)
  d.run(ARRIVAL_STRAIGHT_S + 0.2, V_MAP)
  assert d.p.map_memory.is_ghost(V_MAP)
  other = V_MAP - 2.0
  d.tick(other)
  assert d.p.map_memory.ghost is None and d.p.map_distance is not None and d.p.map_point.speed == pytest.approx(other)


def test_ghost_clears_after_an_unexplained_gap_but_not_a_skip_gap():
  m = MapCurveMemory()
  m.add_ghost(V_MAP)
  for _ in range(int((MAP_GAP_S + 1.0) / DT)):          # slow car: mapd's skip rule explains the 0
    m.observe(0.0, V_MAP - MAPD_CURVE_CALC_OFFSET - 2.0, 0.0, DT)
  assert m.is_ghost(V_MAP)
  for _ in range(int((MAP_GAP_S + 0.5) / DT)):          # fast car, mapd reports nothing: the curve is gone
    m.observe(0.0, 13.0, 0.0, DT)
  assert not m.is_ghost(V_MAP)


def test_ghost_expires_after_distance():
  m = MapCurveMemory()
  m.add_ghost(V_MAP)
  v = 20.0
  for _ in range(int((GHOST_MAX_M / v - 1.0) / DT)):
    m.observe(V_MAP, v, 0.0, DT)
  assert m.is_ghost(V_MAP)
  for _ in range(int(2.0 / DT)):
    m.observe(V_MAP, v, 0.0, DT)
  assert not m.is_ghost(V_MAP)


def test_memory_survives_planner_reset_and_disengage():
  d = Drive(13.0)
  drive_to_arrival(d)
  d.run(ARRIVAL_STRAIGHT_S + 0.2, V_MAP)
  d.p.reset()
  d.run(1.0, V_MAP, active=False)
  d.run(5.0, V_MAP)
  assert d.p.map_distance is None and d.p.map_memory.is_ghost(V_MAP)


def test_hard_acceleration_latch_waits_for_the_normal_start_distance():
  v, raw = 15.7, 12.83   # the logged burst: +7.0 m/s^2 at 35 mph, a 28.7 mph bend
  d = Drive(v)
  d.tick(0.0, a_ego=7.0)
  d.tick(raw, a_ego=7.0)
  bound = mapd_latch_distance(v, 7.0, raw)
  assert d.p.map_memory.latch_bound(raw) == pytest.approx(bound - v * DT, rel=1e-3)
  assert d.p.map_point.latched and d.p.map_point.distance > 1500.0
  assert d.p.map_dormant and d.p.v_limit == math.inf and d.p.cruise_ceiling == math.inf and d.log[-1] == 0.0
  normal = map_trigger_distance(v, 0.0, raw)
  braked_at = None
  for _ in range(int(200.0 / DT)):
    a = d.tick(raw)
    if a < 0.0 and braked_at is None:
      braked_at = d.p.map_point.distance
    if d.p.map_point.distance <= 0.0:
      break
  assert braked_at is not None and braked_at <= normal + 1e-6
  # a normal report of the same curve at the same distance brakes the same from there on
  ref = Drive(v)
  ref.tick(raw)
  assert ref.p.map_point.distance <= normal


def test_latch_not_made_for_a_value_mapd_was_skipping():
  m = MapCurveMemory()
  v_fast_curve = 20.0
  m.observe(0.0, v_fast_curve - MAPD_CURVE_CALC_OFFSET - 1.0, 0.0, DT)   # car too slow: mapd skipped this curve
  for _ in range(5):
    m.observe(0.0, v_fast_curve - MAPD_CURVE_CALC_OFFSET + 1.0, 3.0, DT)
  m.observe(v_fast_curve, v_fast_curve - MAPD_CURVE_CALC_OFFSET + 1.0, 3.0, DT)
  assert m.latch_bound(v_fast_curve) is None
  m2 = MapCurveMemory()
  for _ in range(int(1.5 / DT)):
    m2.observe(0.0, 15.0, 0.5, DT)
  m2.observe(12.0, 15.0, HARD_ACCEL + 0.5, DT)
  assert m2.latch_bound(12.0) is not None
  m3 = MapCurveMemory()
  m3.observe(0.0, 15.0, 0.5, DT)
  m3.observe(12.0, 15.0, HARD_ACCEL - 0.1, DT)          # normal acceleration: no latch
  assert m3.latch_bound(12.0) is None


def test_latch_keeps_a_nearer_curve_it_replaces():
  v = 15.0
  d = Drive(v)
  d.tick(14.0)                                          # a curve at the normal distance
  for _ in range(int(8.0 / DT)):
    d.tick(14.0)
  near = d.p.map_point.distance
  assert 0.0 < near < 200.0
  d.tick(10.0, a_ego=5.0)                               # a slower value appears during a hard acceleration
  assert d.p.map_point.latched and d.p.map_point.hold is not None
  assert d.p.map_point.hold[0] == pytest.approx(14.0) and d.p.map_point.hold[1] == pytest.approx(near - v * DT, abs=0.5)
  assert d.p.v_limit == pytest.approx(14.0 * C.curve_target_speed_scale())   # nearer held curve participates in lift


def test_latch_expires_and_normal_values_seed_as_before():
  m = MapCurveMemory()
  m.observe(0.0, 15.0, 0.0, DT)
  m.observe(12.0, 15.0, 6.0, DT)
  b = m.latch_bound(12.0)
  for _ in range(int((b / 15.0 + 1.0) / DT)):
    m.observe(12.0, 15.0, 0.0, DT)
  assert m.latch_bound(12.0) is None


def test_no_latch_no_ghost_matches_plain_map_point():
  # without a burst and with the car turning at the curve, the point counts exactly as MapCurvePoint alone
  d = Drive(13.0)
  p = MapCurvePoint()
  for i in range(int(30.0 / DT)):
    d.tick(V_MAP, lat=1.0)
    ref = p.update(V_MAP, 13.0, 0.0, DT, cap=V_MAP)
    assert d.p.map_distance == pytest.approx(ref)


def test_fuzz_never_positive_and_never_above_cruise():
  rng = np.random.default_rng(9)
  d = Drive(15.0)
  v = 15.0
  for i in range(6000):
    if i % 40 == 0:
      raw = float(rng.choice([0.0, 0.0, V_MAP, 10.0, 18.0, 25.0]))
      a = float(rng.choice([0.0, 0.5, 2.0, 7.0, -2.0]))
      lat = float(rng.choice([0.0, 0.3, 1.0, math.nan]))
    v = float(np.clip(v + a * DT, 0.0, 40.0))
    out = d.tick(raw, a_ego=a, lat=lat, v=v)
    assert out <= 0.0 and math.isfinite(out)
    assert d.p.cruise_ceiling >= 0.0


# Ap1CurveSpeed wiring (real capnp messages)

def _ap1(map_curve=True):
  from openpilot.common.realtime import DT_MDL
  from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
  from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import ap1_cp
  from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data
  tick = Tick(MapdV2Data(True, 25.0, 0, 0, 0.0))
  c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, Store(map_curve=map_curve))
  c._map_tick = tick
  return c, tick, MapdV2Data


def _step(c, v, a_ego=0.0, enabled=True, v_cruise=30.0):
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs
  return c.update(SM(msgs(v, v_cruise, a_ego=a_ego, enabled=enabled)), v, v_cruise, not enabled)


def test_ap1_feeds_memory_engaged_or_not_and_latches_a_burst():
  c, tick, D = _ap1()
  _step(c, 15.7, a_ego=7.0, enabled=False)
  tick.data = D(True, 25.0, 0, 0, 12.83)
  _step(c, 15.7, a_ego=7.0, enabled=False)              # not engaged: still observed
  assert c.planner.map_memory.latch_bound(12.83) is not None
  _step(c, 15.7, a_ego=0.0, enabled=True)
  assert c.planner.map_point.latched and c.planner.map_dormant
  assert c.a_curve == 0.0 and not c.controlling and c.cruise_ceiling == math.inf


def test_ap1_map_toggle_off_clears_memory_and_never_reads_mapd():
  c, tick, D = _ap1(map_curve=False)
  c.planner.map_memory.add_ghost(12.0)
  calls = tick.calls
  _step(c, 15.0)
  assert c.planner.map_memory.ghost is None and tick.calls == calls


def test_ap1_false_curve_released_after_straight_and_set_speed_never_exceeded():
  c, tick, D = _ap1()
  tick.data = D(True, 25.0, 0, 0, 12.8)
  v, v_cruise = 13.5, 20.0
  dropped = False
  for _ in range(int(120.0 / 0.05)):
    _step(c, v, v_cruise=v_cruise)
    assert c.a_curve <= 0.0 and c.target <= v_cruise + 1e-9
    if c.planner.map_memory.is_ghost(12.8):
      dropped = True
      break
  assert dropped
  for _ in range(int(5.0 / 0.05)):
    _step(c, v, v_cruise=v_cruise)
  assert c.a_curve == 0.0 and c.planner.map_distance is None and c.cruise_ceiling == math.inf
