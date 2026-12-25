"""Transient mapd way hops (MapWayHopGuard in ap1_curve_speed.py) and the map point snap-back they used to cause.
Synthetic ways and speeds, no mapd."""
import math

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import ap1_curve_speed as A
from openpilot.selfdrive.controls.lib.ap1_curve_speed import MapWayHopGuard
from openpilot.selfdrive.controls.lib.curve_speed_planner import CurveSpeedPlanner, MIN_DISTANCE
from openpilot.selfdrive.controls.tests.test_csc_map_curvature import Store, Tick, csc, step
from openpilot.system.bogpilot.osm.mapd_v2 import MapdV2Data, parse

MPH = 0.44704
LAT = 1.85
WAY_A, WAY_B = 11, 22     # synthetic way ids
FAST, SLOW = 22.3 * MPH, 16.2 * MPH


def feed(g, seq):
  """seq: (speed, way, selection, ticks). Returns outputs per tick."""
  out = []
  for speed, way, sel, n in seq:
    for _ in range(n):
      out.append(g.update(speed, way, sel, DT_MDL))
  return out


def test_transient_hop_to_unconfirmed_way_holds_prior_speed():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  held = feed(g, [(FAST, WAY_B, "possible", 1), (SLOW, WAY_B, "possible", 15), (SLOW, WAY_B, "extended", 8),
                  (SLOW, WAY_A, "possible", 1)])
  assert all(x == pytest.approx(FAST) for x in held)
  assert g.update(FAST, WAY_A, "possible", DT_MDL) == pytest.approx(FAST)
  assert g.update(FAST, WAY_A, "current", DT_MDL) == pytest.approx(FAST)


def test_hop_confirmed_current_on_new_way_accepts_new_speed():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  assert g.update(SLOW, WAY_B, "possible", DT_MDL) == pytest.approx(FAST)      # unconfirmed: held
  assert g.update(SLOW, WAY_B, "current", DT_MDL) == pytest.approx(SLOW)       # confirmed turn: accepted at once
  assert g.update(SLOW, WAY_B, "current", DT_MDL) == pytest.approx(SLOW)


def test_startup_without_prior_current_way_passes_through():
  g = MapWayHopGuard()
  out = feed(g, [(FAST, WAY_A, "possible", 5), (SLOW, WAY_B, "extended", 5), (SLOW, WAY_B, "possible", 5)])
  assert out[:5] == [pytest.approx(FAST)] * 5 and out[5:] == [pytest.approx(SLOW)] * 10


def test_sustained_unconfirmed_way_is_accepted_after_timeout():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  n = int(A.WAY_HOP_CONFIRM_S / DT_MDL) + 2
  out = feed(g, [(SLOW, WAY_B, "extended", n + 10)])
  assert out[0] == pytest.approx(FAST)
  assert out[-1] == pytest.approx(SLOW)
  first_accept = next(i for i, x in enumerate(out) if x == pytest.approx(SLOW))
  assert first_accept * DT_MDL == pytest.approx(A.WAY_HOP_CONFIRM_S, abs=2 * DT_MDL)


def test_drop_to_no_curve_is_not_held_and_same_way_changes_pass():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  assert g.update(0.0, WAY_B, "possible", DT_MDL) == 0.0                 # curve cleared: never held
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  assert g.update(SLOW, WAY_A, "possible", DT_MDL) == pytest.approx(SLOW)  # same way, only selection changed
  assert g.update(SLOW * 0.9, WAY_A, "current", DT_MDL) == pytest.approx(SLOW * 0.9)


def test_moderate_lower_value_on_other_way_passes():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 20)])
  mild = FAST * 0.9
  assert g.update(mild, WAY_B, "possible", DT_MDL) == pytest.approx(mild)


def test_missing_way_fields_pass_through():
  g = MapWayHopGuard()
  feed(g, [(FAST, WAY_A, "current", 5)])
  assert g.update(SLOW, 0, "", DT_MDL) == pytest.approx(SLOW)


def test_parse_carries_way_fields():
  class Msg:
    tileLoaded = True
    speedLimit = 0.0
    nextSpeedLimit = 0.0
    nextSpeedLimitDistance = 0.0
    mapCurveSpeed = 10.0
    roadName = ""
    wayId = WAY_A
    waySelectionType = "possible"
    distanceFromWayCenter = 4.0
  d = parse(Msg())
  assert d.way_id == WAY_A and d.way_selection == "possible" and d.way_center_distance == pytest.approx(4.0)
  assert MapdV2Data(True, 25.0, 0, 0, 12.0).way_selection == ""


def _data(speed, way, sel):
  return MapdV2Data(True, 25.0, 0, 0, speed, "", way, sel, 4.0)


def test_ap1_reads_guarded_speed_once_per_tick():
  tick = Tick(_data(FAST, WAY_A, "current"))
  c = csc(Store(), tick)
  for _ in range(20):
    step(c)
  assert c.planner.map_point.speed == pytest.approx(FAST)
  tick.data = _data(SLOW, WAY_B, "possible")
  for _ in range(20):
    step(c)
  assert c.planner.map_point.speed == pytest.approx(FAST)          # held through the unconfirmed hop
  assert c.planner.map_point.distance > 50.0
  tick.data = _data(FAST, WAY_A, "current")
  step(c)
  assert c.planner.map_point.speed == pytest.approx(FAST) and c.planner.map_point.distance > 50.0


def test_planner_snap_back_without_guard_restores_distance():
  """Fix 1 alone: the slower value reaches the planner and then snaps back while far ahead."""
  p = CurveSpeedPlanner()
  v = 12.5
  for _ in range(40):
    p.update(v, DT_MDL, LAT, 0.35, vision=None, map_speed=FAST * 0.96, map_speed_raw=FAST)
  for _ in range(22):
    p.update(v, DT_MDL, LAT, 0.35, vision=None, map_speed=SLOW * 0.96, map_speed_raw=SLOW)
  a = p.update(v, DT_MDL, LAT, 0.35, vision=None, map_speed=FAST * 0.96, map_speed_raw=FAST)
  assert p.map_point.distance > 60.0 and p.map_point.distance > MIN_DISTANCE
  for _ in range(20):
    a = p.update(v, DT_MDL, LAT, 0.35, vision=None, map_speed=FAST * 0.96, map_speed_raw=FAST)
  assert a > -0.8
