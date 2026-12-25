"""mapd v2 mapdExtendedOut.path reader: ENU projection, path[0] behind ego, 25 m offset reject, 20 Hz countdown,
2.5 s staleness, fail closed on stale mapdOut / GPS / unloaded tile. Synthetic geometry only."""
import math
from types import SimpleNamespace

import pytest

from openpilot.system.bogpilot.osm import mapd_v2 as M

LAT0, LON0 = 0.5, 0.5   # synthetic origin (not a real location)
MLAT = math.pi / 180.0 * M.EARTH_RADIUS_M


def ll(x, y, lat0=LAT0, lon0=LON0):
  """Local meters (east x, north y) -> (lat, lon) around the synthetic origin."""
  return lat0 + y / MLAT, lon0 + x / (MLAT * math.cos(math.radians(lat0)))


def straight_nodes(xs, k=0.0, y=0.0):
  return [(*ll(x, y), k) for x in xs]


def test_path_start_behind_ego_is_projected_and_distances_are_ahead():
  # path starts 300 m behind ego and runs east; curved nodes at 100 m and 250 m ahead, one straight node at 150 m
  nodes = straight_nodes([-300.0, -100.0]) + [(*ll(100.0, 0.0), 0.01), (*ll(150.0, 0.0), 0.0), (*ll(250.0, 0.0), -0.02)]
  out = M.project_path(LAT0, LON0, nodes)
  assert [round(s, 3) for s, _ in out] == [100.0, 250.0]
  assert out[0][1] == pytest.approx(0.01) and out[1][1] == pytest.approx(0.02)   # |curvature|


def test_nodes_behind_ego_are_dropped_and_horizon_is_500m():
  nodes = [(*ll(-50.0, 0.0), 0.05)] + [(*ll(x, 0.0), 0.01) for x in (20.0, 480.0, 520.0)]
  out = M.project_path(LAT0, LON0, nodes)
  assert [round(s, 3) for s, _ in out] == [20.0, 480.0]


def test_offset_over_25m_is_rejected():
  near = straight_nodes([-100.0, 100.0, 200.0], k=0.01, y=20.0)
  assert M.project_path(LAT0, LON0, near) is not None
  far = straight_nodes([-100.0, 100.0, 200.0], k=0.01, y=26.0)
  assert M.project_path(LAT0, LON0, far) is None


def test_bad_position_or_short_path_rejected():
  assert M.project_path(0.0, 0.0, straight_nodes([0.0, 10.0])) is None
  assert M.project_path(LAT0, LON0, straight_nodes([10.0])) is None
  assert M.project_path(float("nan"), LON0, straight_nodes([0.0, 10.0])) is None


def _ext(nodes, pos=(LAT0, LON0)):
  return SimpleNamespace(position=SimpleNamespace(latitude=pos[0], longitude=pos[1]),
                         path=[SimpleNamespace(latitude=a, longitude=b, curvature=k) for a, b, k in nodes])


class SM:
  def __init__(self):
    self.updated = {}
    self.valid = {}
    self.msgs = {}

  def __getitem__(self, k):
    return self.msgs[k]

  def update(self, _):
    pass


def _reader(tile=True, gps=True):
  sm = SM()
  r = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: clock[0])
  return sm, r


clock = [100.0]


def _feed(sm, r, ext=True, tile=True, gps=True):
  sm.updated = {"mapdOut": True, "gpsLocation": False, "gpsLocationExternal": gps, M.CAR_STATE_SERVICE: False,
                M.EXT_SERVICE: ext}
  sm.valid = {"mapdOut": True, "gpsLocation": True, "gpsLocationExternal": True, M.CAR_STATE_SERVICE: True,
              M.EXT_SERVICE: True}
  sm.msgs["mapdOut"] = SimpleNamespace(tileLoaded=tile, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                                       mapCurveSpeed=0.0, roadName="", wayId=7, waySelectionType="current",
                                       distanceFromWayCenter=0.0)
  sm.msgs["gpsLocationExternal"] = SimpleNamespace(hasFix=True, latitude=LAT0, longitude=LON0, horizontalAccuracy=3.0,
                                                   source="ublox")
  sm.msgs[M.EXT_SERVICE] = _ext([(*ll(-200.0, 0.0), 0.0), (*ll(120.0, 0.0), 0.02), (*ll(300.0, 0.0), 0.0)])
  return r.update()


def test_reader_extracts_path_and_counts_down_at_20hz():
  clock[0] = 100.0
  sm, r = _reader()
  _feed(sm, r)
  tr = r.path
  assert tr.candidate is not None and tr.candidate[0][0] == pytest.approx(120.0)
  tr.accept(clock[0])
  pts = tr.ahead(20.0, 0.05, clock[0])
  assert pts[0][0] == pytest.approx(119.0)
  for _ in range(19):
    pts = tr.ahead(20.0, 0.05, clock[0])
  assert pts[0][0] == pytest.approx(100.0)


def test_path_goes_stale_after_2_5s():
  clock[0] = 100.0
  sm, r = _reader()
  _feed(sm, r)
  r.path.accept(clock[0])
  assert r.path.ahead(10.0, 0.05, clock[0] + 2.4)
  assert r.path.ahead(10.0, 0.05, clock[0] + 2.6) == []
  assert not r.path.have


def test_unloaded_tile_drops_path():
  clock[0] = 100.0
  sm, r = _reader()
  _feed(sm, r)
  r.path.accept(clock[0])
  assert r.path.have
  _feed(sm, r, ext=False, tile=False)
  assert r.path.ahead(10.0, 0.05, clock[0]) == []


def test_extract_path_ahead_reads_message():
  out = M.extract_path_ahead(_ext([(*ll(-200.0, 0.0), 0.0), (*ll(80.0, 0.0), 0.02)]))
  assert out[0][0] == pytest.approx(80.0)
