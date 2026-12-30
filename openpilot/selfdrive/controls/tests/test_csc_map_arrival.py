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
  sm.updated = {"mapdOut": True, "gpsLocation": False, "gpsLocationExternal": gps,
                M.EXT_SERVICE: ext}
  sm.valid = {"mapdOut": True, "gpsLocation": True, "gpsLocationExternal": True,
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
  lag_m = 20.0 * M.GPS_FIX_LAG_S
  pts = tr.ahead(20.0, 0.05, clock[0])
  assert pts[0][0] == pytest.approx(119.0 - lag_m)
  for _ in range(19):
    pts = tr.ahead(20.0, 0.05, clock[0])
  assert pts[0][0] == pytest.approx(100.0 - lag_m)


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


def test_polyline_sharp_corner_adjacent_to_long_straight_not_diluted():
  # Sharp corner (~30 deg turn with ~20 m local legs) followed by a 150 m straight; mapd reports diluted k=0.005.
  # Local ENU polyline curvature must preserve the exact 3-point Menger curvature (~0.0259 1/m) without dilution.
  th = math.radians(30.0)
  xy = [
    (-20.0, 0.0),
    (0.0, 0.0),
    (20.0, 0.0),
    (40.0, 0.0),
    (40.0 + 20.0 * math.cos(th), 20.0 * math.sin(th)),
    (40.0 + 170.0 * math.cos(th), 170.0 * math.sin(th)),
  ]
  nodes = [(*ll(x, y), 0.005 if idx == 3 else 0.0) for idx, (x, y) in enumerate(xy)]
  out = M.project_path(LAT0, LON0, nodes)
  assert out is not None and len(out) >= 1
  apex_k = max(abs(k) for _, k in out)
  expected_k = 2.0 * math.sin(th) / (2.0 * 20.0 * math.cos(th / 2.0))
  assert apex_k == pytest.approx(expected_k, rel=1e-3)
  assert apex_k > 2.5 * 0.005


def test_polyline_constant_radius_arc_recovers_true_curvature():
  # Synthetic R=50 m circular arc (k=0.02 1/m) with 15 m node spacing and zero mapd curvature.
  r = 50.0
  xy = [(-20.0, 0.0)] + [(r * math.sin(i * 15.0 / r), r * (1.0 - math.cos(i * 15.0 / r))) for i in range(10)]
  nodes = [(*ll(x, y), 0.0) for x, y in xy]
  out = M.project_path(LAT0, LON0, nodes)
  assert out is not None
  interior_ks = [k for s, k in out if 25.0 <= s <= 105.0]
  assert len(interior_ks) >= 4
  for k in interior_ks:
    assert abs(k) == pytest.approx(1.0 / r, abs=5e-4)


def test_polyline_micro_node_jog_and_single_node_kink_on_straight_stay_flat():
  # 1-2 m micro-node lateral jog (0.5 m) on a straight road must not produce a false curve spike.
  jog_xy = [(-20.0, 0.0), (0.0, 0.0), (20.0, 0.0), (40.0, 0.0), (41.0, 0.5), (42.0, 0.0), (62.0, 0.0), (82.0, 0.0)]
  out_jog = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in jog_xy])
  assert out_jog == []

  # Single-node 0.4 m lateral digitization error on a 15 m-spaced straight highway must also stay flat.
  kink_xy = [(-15.0, 0.0), (0.0, 0.0), (15.0, 0.0), (30.0, 0.0), (45.0, 0.4), (60.0, 0.0), (75.0, 0.0), (90.0, 0.0)]
  out_kink = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in kink_xy])
  assert out_kink == []


def test_polyline_duplicate_collinear_and_short_paths_safe():
  # Duplicate points and collinear vertices must never produce NaN/inf or division by zero.
  dup_xy = [(-20.0, 0.0), (0.0, 0.0), (20.0, 0.0), (20.0, 0.0), (40.0, 0.0), (40.0, 0.0), (60.0, 0.0)]
  out_dup = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in dup_xy])
  assert out_dup == []

  # 2-point path (<3 nodes) still preserves mapd's unsigned curvature.
  out_two = M.project_path(LAT0, LON0, [(*ll(-10.0, 0.0), 0.0), (*ll(50.0, 0.0), -0.015)])
  assert len(out_two) == 1
  assert out_two[0][1] == pytest.approx(0.015)

  # Foldback spike (180 deg reversal) must be rejected cleanly.
  fold_xy = [(-20.0, 0.0), (0.0, 0.0), (20.0, 0.0), (0.0, 0.1), (20.0, 0.0), (40.0, 0.0)]
  out_fold = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in fold_xy])
  assert out_fold is not None
  assert all(math.isfinite(k) for _, k in out_fold)


def test_reader_projects_with_freshest_gps_and_applies_bounded_lag():
  # Stale ext.position at x=0, fresher gpsLocation at x=+25 m arriving 0.4 s before mapdExtendedOut.
  clock[0] = 200.0
  sm, r = _reader()
  sm.updated = {"mapdOut": True, "gpsLocation": True, "gpsLocationExternal": False,
                M.EXT_SERVICE: False}
  sm.valid = {k: True for k in sm.updated}
  sm.msgs["mapdOut"] = SimpleNamespace(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                                       mapCurveSpeed=0.0, roadName="", wayId=7, waySelectionType="current",
                                       distanceFromWayCenter=2.0)
  gps_lat, gps_lon = ll(25.0, 0.0)
  sm.msgs["gpsLocation"] = SimpleNamespace(hasFix=True, latitude=gps_lat, longitude=gps_lon, horizontalAccuracy=3.0,
                                           source="qcom")
  r.update()

  clock[0] = 200.4
  sm.updated = {"mapdOut": True, "gpsLocation": False, "gpsLocationExternal": False,
                M.EXT_SERVICE: True}
  sm.msgs[M.EXT_SERVICE] = _ext([(*ll(-100.0, 0.0), 0.0), (*ll(120.0, 0.0), 0.02), (*ll(300.0, 0.0), 0.0)],
                                pos=(LAT0, LON0))
  r.update()
  tr = r.path
  assert tr.candidate is not None
  assert tr.candidate[0][0] == pytest.approx(95.0, abs=0.05)   # projected from gps (+25 m), not ext.position (0 m)
  tr.accept(clock[0])
  pts1 = tr.ahead(20.0, 0.05, clock[0])
  expected_lag = 20.0 * (0.4 + M.GPS_FIX_LAG_S)
  assert pts1[0][0] == pytest.approx(95.0 - expected_lag - 1.0, abs=0.05)
  # Next tick advances only by v * dt (no double-counting of lag_s)
  pts2 = tr.ahead(20.0, 0.05, clock[0] + 0.05)
  assert pts2[0][0] == pytest.approx(pts1[0][0] - 1.0, abs=1e-6)

  # Stale gps_age above MAX_GPS_AGE_S is clamped to MAX_GPS_AGE_S so it cannot overshoot wildly.
  clock[0] = 200.0 + M.MAX_GPS_AGE_S + 0.8
  r.update()
  assert tr.candidate_lag_s == pytest.approx(M.MAX_GPS_AGE_S + M.GPS_FIX_LAG_S)


def test_reader_drops_candidate_on_wsel_fail_or_high_way_offset_while_keeping_gate_ok():
  clock[0] = 300.0
  sm, r = _reader()
  _feed(sm, r)
  r.path.accept(clock[0])
  assert r.path.ahead(10.0, 0.05, clock[0])

  # High distanceFromWayCenter (> MAX_WAY_OFFSET_M) drops candidate so bad path is not adopted,
  # while keeping gate_ok=True so MapWayHopGuard can dead-reckon across a single off-road GPS jump.
  sm.msgs["mapdOut"].distanceFromWayCenter = M.MAX_WAY_OFFSET_M + 5.0
  sm.updated[M.EXT_SERVICE] = False
  r.update()
  assert r.path.gate_ok and r.path.candidate is None
  assert r.path.ahead(10.0, 0.05, clock[0] + 0.05)

  # Restore and verify waySelectionType == "fail" drops candidate while keeping gate_ok=True
  _feed(sm, r)
  r.path.accept(clock[0] + 0.1)
  assert r.path.ahead(10.0, 0.05, clock[0] + 0.1)
  sm.msgs["mapdOut"].waySelectionType = "fail"
  sm.msgs["mapdOut"].wayId = 0
  sm.updated[M.EXT_SERVICE] = False
  r.update()
  assert r.path.gate_ok and r.path.candidate is None


def test_polyline_single_node_kink_suppressed_while_sharp_corner_preserved():
  # Gentle sweep with an isolated 12 m segment kink (12.7 deg turn followed by a 0 deg continuation)
  # must be smoothed across the 14 m chord window instead of spiking sharply.
  th_kink = math.radians(12.7)
  kink_xy = [
    (-20.0, 0.0),
    (0.0, 0.0),
    (20.8, 0.0),
    (20.8 + 12.1 * math.cos(th_kink), 12.1 * math.sin(th_kink)),
    (20.8 + 23.1 * math.cos(th_kink), 23.1 * math.sin(th_kink)),
    (20.8 + 44.0 * math.cos(th_kink), 44.0 * math.sin(th_kink)),
  ]
  out_kink = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in kink_xy])
  assert out_kink is not None
  k_kink = max((abs(k) for _, k in out_kink), default=0.0)
  assert k_kink < 0.0105   # suppressed below 0.0135 spike (raises target speed > 31 mph at 2.0 m/s^2)

  # Genuine sharp corner (22 deg turn with 22.8 m in / 17.8 m out followed by 150 m straight) stays un-diluted.
  th_sharp = math.radians(22.0)
  sharp_xy = [
    (-20.0, 0.0),
    (0.0, 0.0),
    (22.8, 0.0),
    (22.8 + 17.8 * math.cos(th_sharp), 17.8 * math.sin(th_sharp)),
    (22.8 + 167.8 * math.cos(th_sharp), 167.8 * math.sin(th_sharp)),
  ]
  out_sharp = M.project_path(LAT0, LON0, [(*ll(x, y), 0.0) for x, y in sharp_xy])
  assert out_sharp is not None
  k_sharp = max(abs(k) for _, k in out_sharp)
  assert k_sharp > 0.017   # preserves sharp ~23 mph corner without 150 m straight dilution
