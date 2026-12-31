"""Map path ahead (mapd v2 mapdExtendedOut.path) in Ap1CurveSpeed: Map Curve Speed on by default, map path points are
part of the curve planner envelope with their real distances, curvature converted once with the one lateral limit
a_lat = min(learned, CurveMaxLatAccel), cruise speed never changed, fails closed to vision only. Synthetic, no mapd."""
import math
import time

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib.bogpilot_csc import CRUISING_SPEED
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs, planner, drive, road
from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data, NO_V2, MapPathTracker


class Store:
  def __init__(self, csc=True, map_curve=True, engine=True):
    self.vals = {"CurveSpeedController": csc, "CSCMapCurvature": map_curve, "MapdV2": engine}
    self.reads = []

  def toggle_bool(self, key):
    self.reads.append(key)
    return self.vals[key]

  def get_bool(self, key, default=None):
    self.reads.append(key)
    return self.vals[key]

  def get(self, key, default=None):
    return default

  def put(self, key, value):
    pass


class Reader:
  """Stands in for mapd_v2.MapdOutReader: an accepted path, refreshed every tick like a live 1 Hz feed."""

  def __init__(self, points=()):
    self.path = MapPathTracker()
    self._mono = time.monotonic
    self.set(points)

  def set(self, points):
    self.points = list(points)
    tr = self.path
    tr.gate_ok = True
    tr.points = list(points)
    tr.have = bool(points)
    tr.s_driven = 0.0
    tr.accepted_t = self._mono()
    tr.candidate = list(points)
    tr.candidate_seq += 1
    tr.candidate_t = tr.accepted_t
    tr.candidate_driven = 0.0


class Tick:
  def __init__(self, data=None, points=()):
    self.data = NO_V2 if data is None else data
    self.reader = Reader(points)
    self.calls = 0

  def get(self):
    self.calls += 1
    tr = self.reader.path
    if tr.have:
      tr.accepted_t = self.reader._mono()   # fresh feed
    return self.data


def live(way_id=0, selection=""):
  return MapdV2Data(True, 25.0, 0, 0, 0.0, "", way_id, selection, 0.0, True)


def csc(store, tick=None):
  c = A.Ap1CurveSpeed(ap1_cp(), DT_MDL, store)
  c._map_tick = tick
  return c


def step(c, v_ego=25.0, v_cruise=30.0, **kw):
  return c.update(SM(msgs(v_ego, v_cruise, **kw)), v_ego, v_cruise, False)


def curve(distance, speed, lat):
  """Map path point at distance whose conservative speed at lat is speed."""
  return (distance, lat / speed ** 2)


def test_toggle_defaults_on_with_mapd_v2():
  from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
  assert BOGPILOT_PARAMS["CSCMapCurvature"][2] == "1" and BOGPILOT_PARAMS["MapdV2"][2] == "1"
  assert BOGPILOT_PARAMS["CSCMapCurvature"][4] in (None, "0")


def test_toggle_off_never_reads_mapd_and_output_is_unchanged():
  tick = Tick(live(), [(80.0, 0.02)])
  c, base = csc(Store(map_curve=False), tick), csc(Store(map_curve=False), Tick())
  for _ in range(50):
    assert step(c) == step(base)
  assert tick.calls == 0 and c.map_cap == 0.0


def test_map_path_point_uses_the_one_lateral_limit_and_cruise_speed_is_unchanged():
  c = csc(Store(), Tick(live(), [(90.0, 0.02)]))
  out = step(c)
  assert out == pytest.approx(30.0)                         # cruise set speed is untouched; CSC acts via a_curve
  lat = min(c.csc.effective_lateral_acceleration(), A.TESLA_CSC_MAX_LAT_ACCEL)
  v = math.sqrt(lat / 0.02) * c.map_scale
  assert c.planner.v_limit == pytest.approx(v, rel=1e-6)
  assert c.planner.map_distance == pytest.approx(90.0 - 25.0 * DT_MDL)
  assert c.a_curve is not None and (c.a_curve is not None and c.a_curve < 0.0)


def test_floor_at_cruising_speed():
  c = csc(Store(), Tick(live(), [(60.0, 2.0 / 3.0 ** 2)]))
  step(c)
  assert c.planner.v_limit == pytest.approx(CRUISING_SPEED)
  assert c.map_cap >= CRUISING_SPEED


def test_no_map_path_is_vision_only():
  for tick in (Tick(NO_V2), Tick(live())):
    c = csc(Store(), tick)
    assert step(c) == pytest.approx(30.0) and c.map_cap == 0.0


class Boom:
  def get(self):
    raise RuntimeError("x")


def test_reader_failure_fails_closed():
  c = csc(Store(), Boom())
  assert step(c) == pytest.approx(30.0)


def test_not_where_csc_cannot_cap():
  c = csc(Store(), Tick(live(), [(60.0, 0.02)]))
  assert step(c, enabled=False) == pytest.approx(30.0) and c.a_curve is None
  # Blinker keeps map curves active while pausing vision detection/learning.
  c2 = csc(Store(), Tick(live(), [(60.0, 0.02)]))
  assert step(c2, blinker=True) == pytest.approx(30.0) and c2.a_curve is not None and c2.a_curve < 0.0


def test_slow_speed_and_csc_off():
  c = csc(Store(), Tick(live(), [(60.0, 0.02)]))
  assert step(c, v_ego=CRUISING_SPEED - 1, v_cruise=30.0) == pytest.approx(30.0)
  c = csc(Store(csc=False), Tick(live(), [(60.0, 0.02)]))
  assert step(c) == pytest.approx(30.0)


def test_map_path_cleared_releases_without_exit_hold():
  tick = Tick(live(), [(60.0, 0.02)])
  c = csc(Store(), tick)
  for _ in range(40):
    step(c)
  assert c.a_curve is not None and (c.a_curve is not None and c.a_curve < 0.0)
  tick.reader.set([])
  out = step(c)
  assert out == pytest.approx(30.0)                               # disengaged immediately; a_curve ramps smoothly to None
  assert not c.planner.engaged and c.planner.v_limit == math.inf
  for _ in range(30):
    step(c)
  assert c.a_curve is None


def test_faster_map_path_is_followed_immediately_no_raise_latch():
  tick = Tick(live(), [(60.0, 0.03)])
  c = csc(Store(), tick)
  for _ in range(40):
    step(c)
  low = c.planner.v_limit
  tick.reader.set([(60.0, 0.012)])
  for _ in range(40):
    step(c)
  assert c.planner.v_limit > low + 1.0


def test_no_hold_constant_left():
  assert not hasattr(A, "MAP_HOLD_S")


def test_closed_loop_map_path_curve_vision_cannot_see_yet():
  # straight road for the model; the map path has a curve 300 m ahead whose speed is 12 m/s: the planner slows to it
  # (map-only braking, no vision gate), never below CRUISING_SPEED, and speeds up again once the point is passed.
  p = planner(store=Store())
  tick = Tick(live())
  lat = None
  p.curve_speed._map_tick = tick
  log = []
  v, s, a = 25.0, 0.0, 0.0
  rows = []
  for i in range(int(30.0 / DT_MDL)):
    lat = p.curve_speed.csc.effective_lateral_acceleration()
    tick.reader.set([(300.0 - s, lat / 12.0 ** 2)] if s < 300.0 else [])
    sm = SM(msgs(v, 30.0, s, road(), a_ego=a))
    p.update(sm)
    log.append((s, v, p.output_a_target, p.curve_speed.v_cruise_out))
    a = float(p.output_a_target)
    v = max(0.0, v + a * DT_MDL)
    s += v * DT_MDL
    rows.append((s, v))
  assert all(row[3] <= 30.0 + 1e-9 for row in log)
  target = 12.0 * p.curve_speed.map_scale
  near = [v for s, v in rows if 280.0 <= s <= 320.0]
  assert min(near) <= target + 0.8
  assert min(v for _, v in rows) >= CRUISING_SPEED
  assert rows[-1][1] > target + 1.0            # released after the curve (no exit hold)
  base = drive(planner(store=Store(map_curve=False)), 25.0, 30.0, road(), 25.0)
  assert base[-1][1] > 24.0


def test_saved_mapd_v2_off_is_ignored():
  c_off = csc(Store(engine=False), Tick(live(), [(90.0, 0.02)]))
  c_on = csc(Store(engine=True), Tick(live(), [(90.0, 0.02)]))
  assert c_off._map_on()
  for _ in range(50):
    assert step(c_off) == step(c_on)
  assert c_off.map_cap > 0.0 and c_off.map_cap == pytest.approx(c_on.map_cap)
  assert "MapdV2" not in c_off.store.reads


def test_map_dropout_bridge_holds_approach_and_blinker_but_not_exit():
  # 1. While engaged and approaching a curve (d_gov > 15 m), a brief map dropout (empty map_points)
  #    must dead-reckon the curve so CSC does not release and surge.
  tick = Tick(live(), [(80.0, 0.015)])
  c = csc(Store(), tick)
  for _ in range(5):
    step(c, v_ego=22.0, v_cruise=25.0)
  assert c.controlling and c.a_curve is not None and c.a_curve < 0.0
  # Map drops out for 1.0 s (20 ticks)
  tick.reader.set([])
  for _ in range(20):
    step(c, v_ego=22.0, v_cruise=25.0)
    assert c.controlling and c.a_curve is not None and c.a_curve < 0.0
  # After MAP_DROPOUT_BRIDGE_S (2.5 s) total dropout, bridge expires and release ramp completes cleanly
  for _ in range(50):
    step(c, v_ego=22.0, v_cruise=25.0)
  assert not c.controlling and c.a_curve is None

  # 2. Once inside/near exit (d_gov <= 15 m), empty map_points must release immediately (zero exit hold).
  tick2 = Tick(live(), [(8.0, 0.015)])
  c2 = csc(Store(), tick2)
  for _ in range(3):
    step(c2, v_ego=12.0, v_cruise=25.0)
  assert c2.controlling
  tick2.reader.set([])
  step(c2, v_ego=12.0, v_cruise=25.0)
  assert not c2.controlling and not c2.planner.engaged
  for _ in range(20):
    step(c2, v_ego=12.0, v_cruise=25.0)
  assert c2.a_curve is None

  # 3. With blinker on (e.g. lane change on a highway bend), map-dropout bridge must stay active.
  tick3 = Tick(live(), [(80.0, 0.015)])
  c3 = csc(Store(), tick3)
  for _ in range(5):
    step(c3, v_ego=22.0, v_cruise=25.0)
  assert c3.controlling and c3._bridge_pts
  tick3.reader.set([])
  step(c3, v_ego=22.0, v_cruise=25.0, blinker=True)
  assert c3.controlling and c3.a_curve is not None and c3.a_curve < 0.0 and c3._bridge_pts


def test_map_dropout_bridge_refuses_off_stale_bad_way_and_exception():
  # Map Curve Speed toggled off: bridge must not hold stale points.
  store = Store(map_curve=True)
  tick = Tick(live(way_id=10, selection="current"), [(80.0, 0.015)])
  c = csc(store, tick)
  for _ in range(5):
    step(c, v_ego=22.0, v_cruise=25.0)
  assert c.controlling and c._bridge_pts
  store.vals["CSCMapCurvature"] = False
  step(c, v_ego=22.0, v_cruise=25.0)
  assert not c.controlling and not c.planner.engaged and c._bridge_pts == []
  for _ in range(25):
    step(c, v_ego=22.0, v_cruise=25.0)
  assert c.a_curve is None

  # Stale GPS / no tile (gate_ok=False): bridge must not hold.
  tick2 = Tick(live(way_id=10, selection="current"), [(80.0, 0.015)])
  c2 = csc(Store(), tick2)
  for _ in range(5):
    step(c2, v_ego=22.0, v_cruise=25.0)
  assert c2.controlling and c2._bridge_pts
  tick2.reader.path.gate_ok = False
  tick2.reader.path.have = False
  tick2.reader.path.points = []
  step(c2, v_ego=22.0, v_cruise=25.0)
  assert not c2.controlling and not c2.planner.engaged and c2._bridge_pts == []
  for _ in range(25):
    step(c2, v_ego=22.0, v_cruise=25.0)
  assert c2.a_curve is None

  # Transient bad_way (fail, way_id=0 with selection, d_w > 15 m): unified with the 2.5 s dropout bridge.
  # Keeps dead-reckoning and cscMapReady=True across a brief (~1 s) off-road GPS jump, does not confirm urgent
  # braking, clears on blinker, and clears once bad_way persists past MAP_DROPOUT_BRIDGE_S (2.5 s).
  for bad_data in (
    MapdV2Data(True, 25.0, 0, 0, 0.0, "", 10, "fail", 0.0, True),
    MapdV2Data(True, 25.0, 0, 0, 0.0, "", 0, "predicted", 0.0, True),
    MapdV2Data(True, 25.0, 0, 0, 0.0, "", 10, "current", 16.0, True),
  ):
    tick3 = Tick(live(way_id=10, selection="current"), [(80.0, 0.015)])
    c3 = csc(Store(), tick3)
    for _ in range(5):
      step(c3, v_ego=22.0, v_cruise=25.0)
    assert c3.controlling and c3._bridge_pts
    tick3.data = bad_data
    for _ in range(15):   # 0.75 s transient jump
      step(c3, v_ego=22.0, v_cruise=25.0)
      assert c3.controlling and c3.map_ready and not c3.planner.urgent
    for _ in range(55):   # exceeds MAP_DROPOUT_BRIDGE_S (2.5 s) and release ramp -> clears cleanly
      step(c3, v_ego=22.0, v_cruise=25.0)
    assert not c3.controlling and not c3.map_ready and c3.a_curve is None and c3._bridge_pts == []

  # Exception in map reader: bridge must clear immediately.
  tick4 = Tick(live(way_id=10, selection="current"), [(80.0, 0.015)])
  c4 = csc(Store(), tick4)
  for _ in range(5):
    step(c4, v_ego=22.0, v_cruise=25.0)
  assert c4.controlling and c4._bridge_pts
  def boom():
    raise RuntimeError("mapd down")
  tick4.get = boom
  step(c4, v_ego=22.0, v_cruise=25.0)
  assert not c4.controlling and not c4.planner.engaged and c4._bridge_pts == []
  for _ in range(25):
    step(c4, v_ego=22.0, v_cruise=25.0)
  assert c4.a_curve is None


def test_map_dropout_bridge_never_triggers_urgent_braking_alone():
  # Live map points demanding < -1.2 m/s^2 trigger urgent braking; bridged points must stay capped at normal_floor.
  tick = Tick(live(way_id=10, selection="current"), [(55.0, 0.025), (60.0, 0.025)])
  c = csc(Store(), tick)
  for _ in range(20):
    step(c, v_ego=24.0, v_cruise=28.0)
  assert c.planner.urgent and c.a_curve < -1.2
  # Drop map -> bridge holds normal braking, but must NOT confirm urgent braking on its own.
  tick.reader.set([])
  step(c, v_ego=24.0, v_cruise=28.0)
  assert c.controlling and not c.planner.urgent and c.a_curve == pytest.approx(c.planner.floor)


def test_controlling_hysteresis_and_learning_during_high_ceiling():
  # High positive a_curve ceiling (between A_CTRL_ON and A_ENGAGE_CEIL) must keep controlling=False
  # so HUD stays off and csc.log_data learning is not skipped.
  lat = 2.0
  vc = 12.0
  k = lat / (vc * vc)
  # At v=17.5, vc=12.0, delay=0.35, a_comf=0.55, T_PRE=2.0:
  # d=260 -> a_approach ~ +0.72 (> A_CTRL_OFF=0.35); d=208 -> ~ +0.26 (in hysteresis); d=180 -> ~ -0.16 (<= A_CTRL_ON=0.15)
  tick = Tick(live(), [(260.0, k)])
  c = csc(Store(), tick)
  calls = []
  orig_log = c.csc.log_data
  def spy(*args, **kwargs):
    calls.append(args)
    return orig_log(*args, **kwargs)
  c.csc.log_data = spy

  # Far enough that a_curve is positive > A_CTRL_OFF (0.35): engaged, but NOT controlling, learning runs.
  step(c, v_ego=17.5, v_cruise=25.0)
  assert c.a_curve is not None and c.a_curve > A.A_CTRL_OFF
  assert not c.controlling and len(calls) == 1

  # Closer: a_curve ramps down <= A_CTRL_ON -> controlling turns ON, learning pauses.
  tick.reader.set([(180.0, k)])
  for _ in range(15):
    step(c, v_ego=17.5, v_cruise=25.0)
  assert c.a_curve is not None and c.a_curve <= A.A_CTRL_ON
  assert c.controlling
  calls_before = len(calls)
  step(c, v_ego=17.5, v_cruise=25.0)
  assert len(calls) == calls_before

  # Hysteresis band (A_CTRL_ON < a_curve <= A_CTRL_OFF): stays ON without flickering.
  tick.reader.set([(208.0, k)])
  step(c, v_ego=17.5, v_cruise=25.0)
  assert c.a_curve is not None and A.A_CTRL_ON < c.a_curve <= A.A_CTRL_OFF
  assert c.controlling

  # Above A_CTRL_OFF: controlling turns OFF cleanly and learning resumes.
  tick.reader.set([(260.0, k)])
  step(c, v_ego=17.5, v_cruise=25.0)
  assert c.a_curve is not None and c.a_curve > A.A_CTRL_OFF
  assert not c.controlling and len(calls) == calls_before + 1
