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


@pytest.mark.xfail(
  strict=True,
  reason="Bug #1 (8c148c5a): mapd_v2.Reader._update_junction_path() calls TileStore.graph_for() synchronously on plannerd's 20 Hz loop (12 s freeze on cold tile load)",
)
def test_plannerd_cold_tile_load_no_synchronous_graph_parse():
  """Cold offline tile load during mapd_v2.Reader._update_junction_path() must NOT
  block the 20 Hz plannerd loop (must return within the 50 ms frame budget)."""

  class _SlowColdTileStore:
    """Simulates a cold offline tile parse (real tile takes ~12 s on C3X)."""

    def graph_for(self, _lat: float, _lon: float, _now: float = 0.0):
      time.sleep(0.15)
      return None

  reader = MapdOutReader(mono=lambda: 100.0)
  reader._tiles = _SlowColdTileStore()
  d = SimpleNamespace(way_id=12345, is_forward=True, fresh=True, tile_loaded=True)
  ext = SimpleNamespace(
    position=SimpleNamespace(latitude=10.0, longitude=20.0),
    path=[SimpleNamespace(latitude=10.0 + i * 1e-4, longitude=20.0, curvature=0.0) for i in range(5)],
  )
  sm = {EXT_SERVICE: ext}
  pts = [(10.0 * i, 0.0) for i in range(5)]

  t0 = time.perf_counter()
  reader._update_junction_path(sm, d, (10.0, 20.0), 100.0, 0.05, pts, [1, 2, 3, 4, 5])
  elapsed = time.perf_counter() - t0
  assert elapsed < PLANNER_BUDGET_S, (
    f"Cold tile load blocked plannerd loop for {elapsed*1000:.1f} ms (budget {PLANNER_BUDGET_S*1000:.0f} ms)"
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
