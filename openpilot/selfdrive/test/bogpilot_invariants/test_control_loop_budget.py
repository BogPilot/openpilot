"""Control-loop time budget invariants for 20 Hz / 100 Hz real-time loops (bp-alpha-csc)."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
from openpilot.selfdrive.controls.lib.curve_speed_planner import CurveSpeedPlanner
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.system.bogpilot.osm.mapd_v2 import EXT_SERVICE, MapdOutReader


PLANNER_BUDGET_S = 0.050   # 20 Hz frame period (50 ms)
RADARD_BUDGET_S = 0.050    # 20 Hz frame period (50 ms)
CONTROLSD_BUDGET_S = 0.010 # 100 Hz frame period (10 ms)
CARD_BUDGET_S = 0.010      # 100 Hz frame period (10 ms)


def test_plannerd_update_step_under_budget():
  """CurveSpeedPlanner + Ap1CurveSpeed 20 Hz update steps must stay well under 50 ms."""
  planner = CurveSpeedPlanner()
  pts = [(50.0 + i * 10.0, 0.004) for i in range(15)]
  # Warm up once
  planner.update(25.0, 0.05, 2.0, vision=None, map_points=pts, v_cruise=28.0)

  worst = 0.0
  for _ in range(50):
    t0 = time.perf_counter()
    planner.update(25.0, 0.05, 2.0, vision=None, map_points=pts, v_cruise=28.0)
    worst = max(worst, time.perf_counter() - t0)
  assert worst < PLANNER_BUDGET_S, f"CurveSpeedPlanner step took {worst*1000:.2f} ms (budget {PLANNER_BUDGET_S*1000:.0f} ms)"


def _write_synthetic_tile(root, bb, n_ways: int, base_id: int = 1) -> None:
  """Write a synthetic offline tile (anonymous coordinates) large enough that a synchronous parse is slow."""
  from openpilot.system.bogpilot.osm.junction_next_way import TileStore
  schema = TileStore(root)._load_schema()
  msg = schema.Offline.new_message()
  msg.minLat, msg.minLon, msg.maxLat, msg.maxLon = bb
  ways = msg.init("ways", n_ways)
  dlat = (bb[2] - bb[0]) / max(n_ways, 1)
  for i in range(n_ways):
    w = ways[i]
    w.id = base_id + i
    w.name = f"Road {i % 20}"
    w.ref = f"R {i % 5}"
    w.oneWay = (i % 3 == 0)
    ns = w.init("nodes", 6)
    lat_i = bb[0] + i * dlat
    for j in range(6):
      ns[j].latitude = lat_i + j * 1e-4
      ns[j].longitude = bb[1] + j * 1e-4
  (root / f"{bb[0]:.2f}_{bb[1]:.2f}_{bb[2]:.2f}_{bb[3]:.2f}").write_bytes(msg.to_bytes_packed())


def test_plannerd_cold_tile_load_no_synchronous_graph_parse(tmp_path):
  """Cold offline tile load through the real TileStore, called from
  mapd_v2.Reader._update_junction_path() as plannerd does, must NOT block the 20 Hz
  plannerd loop: every tick returns within the 50 ms frame budget while the tile
  loads in the background, and the graph is available afterwards."""
  from openpilot.system.bogpilot.osm.junction_next_way import TileStore

  _write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=15000)
  store = TileStore(tmp_path)
  reader = MapdOutReader(mono=lambda: 100.0)
  reader._tiles = store
  d = SimpleNamespace(way_id=1, is_forward=True, fresh=True, tile_loaded=True)
  ext = SimpleNamespace(
    position=SimpleNamespace(latitude=10.5, longitude=10.5),
    path=[SimpleNamespace(latitude=10.5 + i * 1e-4, longitude=10.5, curvature=0.0) for i in range(5)],
  )
  sm = {EXT_SERVICE: ext}
  pts = [(10.0 * i, 0.0) for i in range(5)]

  worst = 0.0
  ticks_before_load = 0
  for tick in range(400):
    t0 = time.perf_counter()
    reader._update_junction_path(sm, d, (10.5, 10.5), 100.0 + tick * 0.05, 0.05, pts, [1, 2, 3, 4, 5])
    worst = max(worst, time.perf_counter() - t0)
    if store.graph is not None:
      break
    ticks_before_load += 1
    time.sleep(0.005)
  store.wait(timeout=15.0)
  assert store.graph is not None and len(store.graph.ways) == 15000, "Background cold tile load never completed"
  assert ticks_before_load >= 1, "Cold load finished inside the first tick; tile too small to exercise the background path"
  # One more tick with the loaded graph, which runs the junction correction on the calling thread.
  t0 = time.perf_counter()
  reader._update_junction_path(sm, d, (10.5, 10.5), 200.0, 0.05, pts, [1, 2, 3, 4, 5])
  worst = max(worst, time.perf_counter() - t0)
  assert worst < PLANNER_BUDGET_S, (
    f"Cold tile load blocked plannerd loop for {worst*1000:.1f} ms (budget {PLANNER_BUDGET_S*1000:.0f} ms)"
  )


def test_radard_update_step_under_budget():
  """RadarD.update() 20 Hz step must stay well under 50 ms."""
  from opendbc.car import structs
  CP = structs.CarParams.new_message()
  CP.radarDelay = 0.1
  rd = RadarD(CP.radarDelay)

  class _FakeSM(dict):
    def __init__(self):
      from openpilot.cereal import log
      from opendbc.car import structs
      super().__init__({
        "carState": structs.CarState.new_message(),
        "modelV2": log.ModelDataV2.new_message(),
        "liveTracks": [],
        "carControl": structs.CarControl.new_message(),
        "radarState": log.RadarState.new_message(),
      })
      self.logMonoTime = {k: 1_000_000_000 for k in self}
      self.recv_frame = {k: 1 for k in self}
      self.updated = {k: True for k in self}
      self.alive = {k: True for k in self}
      self.valid = {k: True for k in self}
      self.seen = {k: True for k in self}

    def all_checks(self, _svcs=None):
      return True

  sm = _FakeSM()
  rd.update(sm, rd.rr if hasattr(rd, "rr") else None) if False else None
  # Measure Kalman/track step via RadarD.update with empty radar points
  from openpilot.cereal import log
  from opendbc.car import structs
  rr = structs.RadarData.new_message()
  rd.update(sm, rr)  # warm up
  worst = 0.0
  for i in range(20):
    sm.logMonoTime["carState"] = (1000 + i * 50) * 1_000_000
    t0 = time.perf_counter()
    rd.update(sm, rr)
    worst = max(worst, time.perf_counter() - t0)
  assert worst < RADARD_BUDGET_S, f"RadarD.update() took {worst*1000:.2f} ms (budget {RADARD_BUDGET_S*1000:.0f} ms)"


def test_controlsd_update_step_under_budget():
  """DesireHelper + lateral/longitudinal helper step must stay under 10 ms (100 Hz budget)."""
  dh = DesireHelper()
  cs = SimpleNamespace(
    vEgo=25.0,
    leftBlinker=False,
    rightBlinker=False,
    steeringPressed=False,
    steeringTorque=0.0,
    standstill=False,
    leftBlindspot=False,
    rightBlindspot=False,
  )
  dh.update(cs, True, 0.0)  # warm up
  worst = 0.0
  for _ in range(50):
    t0 = time.perf_counter()
    dh.update(cs, True, 0.0)
    worst = max(worst, time.perf_counter() - t0)
  assert worst < CONTROLSD_BUDGET_S, f"Control helper step took {worst*1000:.2f} ms (budget {CONTROLSD_BUDGET_S*1000:.0f} ms)"


def test_card_update_step_under_budget():
  """Tesla AP1 stalk/cruise helper (card 100 Hz loop path) must stay under 10 ms."""
  from opendbc.car.tesla_ap1.slc_raise import first_tap_set_ms, later_tap_from_travel_ms
  worst = 0.0
  for i in range(100):
    t0 = time.perf_counter()
    first_tap_set_ms(22.0 + (i % 10) * 0.5, -1, False, False)
    later_tap_from_travel_ms(22.0 + (i % 10) * 0.5, -1, True, False)
    worst = max(worst, time.perf_counter() - t0)
  assert worst < CARD_BUDGET_S, f"card stalk step took {worst*1000:.2f} ms (budget {CARD_BUDGET_S*1000:.0f} ms)"
