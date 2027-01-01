"""mapd v2 plumbing (mapd_v2.py, the v2 manifest, installer install_name, cereal): pure, no mapd binary needed."""
import json
from types import SimpleNamespace

import pytest

from openpilot.system.bogpilot.osm import installer as I
from openpilot.system.bogpilot.osm import mapd_v2 as M
from openpilot.system.bogpilot.osm.storage import OsmStorage
from openpilot.system.bogpilot.osm.tests.test_installer import elf, fetcher, manifest_for


def test_v2_manifest_pinned_and_installs_beside_v1():
  m = I.load_engine_manifest(True)
  assert m["version"] == "v2.5.0" and m["license"] == "MIT" and m["install_name"] == "mapd_v2"
  assert m["sha256"] == "c2ef54ea484c2dff9c595291a740ef3f0b4aca2da5e0eb1f5b2c6e795dba34a0" and m["size"] == 22326256
  assert m["asset_url"] == "https://github.com/pfeiferj/mapd/releases/download/v2.5.0/mapd"
  assert I.load_engine_manifest(False)["version"] == "v1.12.0" and "install_name" not in I.load_engine_manifest(False)
  assert (I.V2_MANIFEST_PATH.parent / m["license_file"]).read_text().startswith("Copyright")


def test_binary_path_and_side_by_side_install(tmp_path):
  st = OsmStorage(tmp_path / "osm")
  b1, b2 = elf(n=4096), elf(n=8192)
  m1, m2 = manifest_for(b1), dict(manifest_for(b2), version="v2.5.0", install_name="mapd_v2")
  assert I.binary_path(st, m1) == st.mapd_path and I.binary_path(st, m2) == st.root / "mapd_v2"
  I.install(st, m1, fetcher(b1))
  I.install(st, m2, fetcher(b2))
  assert I.verify_installed(st, m1) and I.verify_installed(st, m2)
  assert st.version_path.read_text() == "v1.12.0" and (st.root / "mapd_v2_version").read_text() == "v2.5.0"
  for bad in ("../mapd", "/bin/sh", "sh", "mapd/../x"):
    with pytest.raises(I.InstallError):
      I.binary_path(st, dict(m2, install_name=bad))
    assert I.verify_installed(st, dict(m2, install_name=bad)) is False


def test_settings_turn_every_mapd_control_off():
  s = json.loads(M.settings_json())
  assert s["settings_version"] == 2
  for k, v in s.items():
    if k.endswith("_enabled"):
      assert v is False, k
  assert all(p["map_curve_target_lat_a"] == M.MAP_CURVE_LAT_A for p in s["personalities"].values())
  assert s["speed_limit"]["speed_limit_offset"] == 0


def test_curve_lookahead_setting_matches_the_planner_and_leaves_speed_limits_alone():
  from openpilot.selfdrive.controls.lib import curve_speed_planner as C
  s = json.loads(M.settings_json())
  for p in s["personalities"].values():
    assert p["curve_target_speed_time_offset"] == M.MAP_CURVE_TIME_OFFSET
    assert M.MAP_HORIZON_M == C.MAP_HORIZON_M
    assert p["target_speed_accel"] == 1.2 and p["target_speed_jerk"] == 0.6
    assert p["speed_limit_increase_target_speed_time_offset"] == 1.5
    assert p["speed_limit_decrease_target_speed_time_offset"] == 0.75


def test_write_settings_atomic(tmp_path):
  assert M.write_settings(tmp_path)
  assert json.loads((tmp_path / "MapdSettings").read_text())["settings_version"] == 2
  assert [p.name for p in tmp_path.iterdir()] == ["MapdSettings"]


def test_launch_env_forces_openpilot_msgq_paths():
  env = M.launch_env({"PATH": "/bin", "USE_MSGQ_PREFIX": "false"})
  assert env == {"PATH": "/bin", "USE_MSGQ_PREFIX": "true"}


def test_engine_is_always_mapd_v2():
  # mapd v2 is the only engine: a saved MapdV2 = 0 (the removed Use mapd v2 toggle) or an unreadable store changes nothing
  assert M.engine_v2() is True
  assert M.engine_v2(SimpleNamespace(get_bool=lambda k: k == "MapdV2")) is True
  assert M.engine_v2(SimpleNamespace(get_bool=lambda k: False)) is True
  assert M.engine_v2(SimpleNamespace(get_bool=lambda k: (_ for _ in ()).throw(OSError()))) is True


def out(**kw):
  d = dict(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=15.0, nextSpeedLimitDistance=300.0, mapCurveSpeed=12.0, roadName="Main")
  d.update(kw)
  return SimpleNamespace(**d)


def test_parse_bounds():
  assert M.parse(out()) == M.MapdV2Data(True, 20.0, 15.0, 300.0, 12.0, "Main", tile_loaded=True)
  assert M.parse(out(tileLoaded=False)) == M.MapdV2Data(fresh=True)
  d = M.parse(out(speedLimit=float("nan"), nextSpeedLimit=0.0, mapCurveSpeed=1e9))
  assert (d.speed_limit, d.next_speed_limit, d.next_distance, d.curve_speed) == (0.0, 0.0, 0.0, 0.0)
  assert M.parse(object()) == M.NO_V2


def gps(**kw):
  d = dict(hasFix=True, latitude=1.0, longitude=2.0, horizontalAccuracy=2.5, source="ublox")
  d.update(kw)
  return SimpleNamespace(**d)


class FakeSM:
  def __init__(self, gps_svc="gpsLocationExternal", with_gps=True):
    self.gps_svc = gps_svc
    self.msg, self.valid_flag, self.new = out(), True, False
    self.gps_msg, self.gps_valid, self.gps_new = gps(), True, with_gps
    self.updated = {"mapdOut": False, "gpsLocation": False, "gpsLocationExternal": False}
    self.valid = {"mapdOut": True, "gpsLocation": True, "gpsLocationExternal": True}

  def update(self, _t):
    self.updated["mapdOut"], self.valid["mapdOut"], self.new = self.new, self.valid_flag, False
    for svc in M.GPS_SERVICES:
      if svc == self.gps_svc:
        self.updated[svc], self.valid[svc] = self.gps_new, self.gps_valid
      else:
        self.updated[svc] = False
    self.gps_new = False

  def __getitem__(self, k):
    return self.msg if k == "mapdOut" else self.gps_msg


def test_reader_freshness_and_invalid():
  sm, t = FakeSM(), [0.0]
  r = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: t[0])
  assert r.update() == M.NO_V2
  sm.new = True
  assert r.update().speed_limit == 20.0
  t[0] += M.FRESH_S - 0.01
  assert r.update().fresh
  t[0] += 0.02
  assert r.update() == M.NO_V2                                # stale
  sm.new, sm.valid_flag = True, False
  assert r.update() == M.NO_V2
  assert M.MapdOutReader(sm_factory=lambda: (_ for _ in ()).throw(RuntimeError())).update() == M.NO_V2


def test_reader_gates_on_gps_fix_and_accuracy():
  # Cold start: no GPS fix ever received -> mapdOut is ignored.
  sm, t = FakeSM(with_gps=False), [0.0]
  r = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: t[0])
  sm.new = True
  assert r.update() == M.NO_V2

  # No-fix / multi-km cold-start accuracy (136 km .. 4,295 km) and poor accuracy (> 30 m): all rejected.
  bad_fixes = [
    gps(hasFix=False, horizontalAccuracy=4_294_967.5),
    gps(hasFix=False, horizontalAccuracy=136_000.0),
    gps(hasFix=False, horizontalAccuracy=2.0),
    gps(hasFix=True, horizontalAccuracy=13_000.0),
    gps(hasFix=True, horizontalAccuracy=60.0),
    gps(hasFix=True, horizontalAccuracy=30.1),
    gps(hasFix=True, horizontalAccuracy=0.0, source="ublox"),
    gps(hasFix=True, horizontalAccuracy=-1.0),
    gps(hasFix=True, horizontalAccuracy=float("nan")),
    gps(hasFix=True, horizontalAccuracy=float("inf")),
    gps(hasFix=True, latitude=0.0, longitude=0.0, horizontalAccuracy=2.0),
  ]
  for bad in bad_fixes:
    t[0] += 0.1
    sm.gps_msg, sm.gps_valid, sm.gps_new = bad, True, True
    sm.new = True
    assert r.update() == M.NO_V2

  # Valid locked fix (~2 m .. 15 m .. 30 m): mapdOut is accepted.
  for acc in (2.0, 15.0, 30.0):
    t[0] += 0.1
    sm.gps_msg, sm.gps_valid, sm.gps_new = gps(hasFix=True, horizontalAccuracy=acc), True, True
    sm.new = True
    d = r.update()
    assert d.fresh and d.speed_limit == 20.0 and d.curve_speed == 12.0

  # Losing GPS fix mid-drive immediately clears held mapdOut (does not hold stale curve/limit).
  t[0] += 0.1
  sm.gps_msg, sm.gps_valid, sm.gps_new = gps(hasFix=False, horizontalAccuracy=136_000.0), True, True
  assert r.update() == M.NO_V2

  # Re-acquire good fix, then GPS goes silent past GPS_FRESH_S -> expires cleanly even if mapdOut keeps arriving.
  t[0] += 0.1
  sm.gps_msg, sm.gps_valid, sm.gps_new = gps(hasFix=True, horizontalAccuracy=3.0), True, True
  sm.new = True
  assert r.update().fresh
  t[0] += M.GPS_FRESH_S + 0.05
  sm.new = True
  assert r.update() == M.NO_V2


def test_reader_accepts_qcomdiag_zero_accuracy_fix():
  sm, t = FakeSM(gps_svc="gpsLocation", with_gps=False), [0.0]
  r = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: t[0])
  sm.gps_msg = gps(hasFix=True, horizontalAccuracy=0.0, source="qcomdiag")
  sm.gps_valid, sm.gps_new, sm.new = True, True, True
  d = r.update()
  assert d.fresh and d.curve_speed == 12.0


def test_shared_tick_reads_once_per_period():
  calls, t = [], [0.0]
  r = SimpleNamespace(update=lambda: calls.append(1) or M.NO_V2, data=M.NO_V2)
  tick = M.SharedTick(r, mono=lambda: t[0])
  tick.get()
  tick.get()
  t[0] += 0.05
  tick.get()
  assert len(calls) == 2


def test_cereal_mapd_v2_round_trip():
  from openpilot.cereal import custom, log, messaging
  from openpilot.cereal.services import SERVICE_LIST
  assert SERVICE_LIST["mapdOut"].frequency == 20.0 and "mapdIn" in SERVICE_LIST and "mapdExtendedOut" in SERVICE_LIST
  assert "mapdCli" not in SERVICE_LIST
  from openpilot.cereal.services import QueueSize
  for svc in ("mapdOut", "mapdExtendedOut", "mapdIn"):            # mapd v2.5.0 settings/const.go: QUEUE_SIZE_MEDIUM
    assert SERVICE_LIST[svc].queue_size == QueueSize.MEDIUM == 2 * 1024 * 1024
  for svc in ("carState", "selfdriveState", "gpsLocation", "gpsLocationExternal"):   # QUEUE_SIZE_SMALL in mapd
    assert SERVICE_LIST[svc].queue_size == QueueSize.SMALL == 250 * 1024
  assert SERVICE_LIST["modelV2"].queue_size == QueueSize.BIG
  m = messaging.new_message("mapdOut")
  m.mapdOut.speedLimit, m.mapdOut.mapCurveSpeed, m.mapdOut.tileLoaded, m.mapdOut.roadName = 20.0, 12.0, True, "Main"
  b = m.to_bytes()
  with log.Event.from_bytes(b) as e:
    assert e.which() == "mapdOut"
    assert M.parse(e.mapdOut) == M.MapdV2Data(True, 20.0, 0.0, 0.0, 12.0, "Main", 0, "current", 0.0, True)
  assert custom.MapdOut.schema.node.id == 0xa4f1eb3323f5f582
  assert custom.MapdIn.schema.node.id == 0xc86a3d38d13eb3ef
  assert custom.MapdExtendedOut.schema.node.id == 0xa30662f84033036c
  fields = log.Event.schema.fields
  assert fields["mapdOut"].proto.ordinal.explicit == 145 and fields["mapdIn"].proto.ordinal.explicit == 144


def test_reader_requires_gps_location_not_car_gps_ok_shortcut():
  assert not hasattr(M, "CAR_STATE_SERVICE")
  sm, t = FakeSM(with_gps=False), [0.0]
  r = M.MapdOutReader(sm_factory=lambda: sm, mono=lambda: t[0])
  # No usable fix on gpsLocation / gpsLocationExternal -> mapdOut MUST be rejected.
  sm.gps_msg = gps(hasFix=False, horizontalAccuracy=68.4, source="ublox")
  sm.gps_new = True
  sm.new = True
  assert r.update() == M.NO_V2
  # Car-sourced fix published on gpsLocation (by qcomgpsd/ubloxd fallback) -> mapdOut accepted.
  t[0] += 0.5
  sm.gps_msg = gps(hasFix=True, horizontalAccuracy=2.2, source="car")
  sm.gps_new = True
  sm.new = True
  d = r.update()
  assert d.fresh and d.speed_limit == 20.0 and d.curve_speed == 12.0
  # gpsLocation goes silent past GPS_FRESH_S -> expires cleanly.
  t[0] += M.GPS_FRESH_S + 0.05
  sm.new = True
  assert r.update() == M.NO_V2


def test_no_gps_indicator_staleness_matches_mapd_v2():
  from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_indicator as NG
  assert NG.STALE_S == M.GPS_FRESH_S


def test_polyline_curvatures_long_straight_before_curve_no_dilution():
  import math
  from openpilot.system.bogpilot.osm import mapd_v2
  # A 61m straight OSM segment entering a 26-deg curve (~50m radius) must not dilute curvature across the whole straight.
  xy = [(0.0, 0.0)]
  th = 0.0
  for length, dth_deg in [(61.1, 0.0), (8.1, -8.0), (11.5, -12.0), (12.4, -6.0), (50.0, 0.0)]:
    th += math.radians(dth_deg)
    x, y = xy[-1]
    xy.append((x + length * math.cos(th), y + length * math.sin(th)))
  ks = mapd_v2._polyline_curvatures(xy)
  # Apex vertex (index 2) should preserve true curve curvature (~0.018..0.022 1/m, not diluted ~0.008 1/m).
  assert ks[2] > 0.015


def test_polyline_curvatures_sparse_highway_no_inflation():
  import math
  from openpilot.system.bogpilot.osm import mapd_v2
  # Sparse-node motorway vertices (>30m on both sides) with 4-5 deg polygon deflection must not inflate to 40 mph curves.
  xy = [(0.0, 0.0)]
  th = 0.0
  for length, dth_deg in [(216.0, 0.0), (38.0, -4.1), (285.0, 4.7), (100.0, 0.0)]:
    th += math.radians(dth_deg)
    x, y = xy[-1]
    xy.append((x + length * math.cos(th), y + length * math.sin(th)))
  ks = mapd_v2._polyline_curvatures(xy)
  assert max(abs(k) for k in ks) < 0.0015
  # Single gentle 4.1 deg bend between two 70m motorway segments (~1000m radius) stays gentle.
  xy2 = [(0.0, 0.0), (72.0, 0.0), (72.0 + 66.0 * math.cos(math.radians(4.1)), 66.0 * math.sin(math.radians(4.1)))]
  ks2 = mapd_v2._polyline_curvatures(xy2)
  assert abs(ks2[1]) < 0.0015


def test_mixed_dense_sparse_single_node_3m_offset_dipole_is_rejected():
  from openpilot.system.bogpilot.osm.mapd_v2 import _polyline_curvatures
  pts = [(0.0, 0.0), (80.0, 0.0), (160.0, 0.0), (175.0, 3.0), (255.0, 0.0), (335.0, 0.0), (415.0, 0.0)]
  ks = _polyline_curvatures(pts)
  assert all(abs(k) < 1e-6 for k in ks)
  pts_s = [(0, 0), (20, 0), (40, 0), (59, 5), (76, 15), (90, 30), (104, 45), (121, 55), (140, 60), (160, 60)]
  ks_s = _polyline_curvatures(pts_s)
  assert min(ks_s) < -0.008 and max(ks_s) > 0.008
def test_polyline_curvatures_collinear_nodes_on_coarse_polygon_no_inflation():
  import math
  from openpilot.system.bogpilot.osm.mapd_v2 import _polyline_curvatures
  # Synthetic coarse-polygon arterial curve (~7.7 deg and ~11.0 deg bends between 60-170 m straight chords)
  # with collinear intersection/driveway nodes (<= 0.05 deg) placed 10-25 m from the bends.
  # Collinear nodes must not make one side look densely spaced and trigger 14 m chord clamping.
  xy = [(0.0, 0.0)]
  th = 0.0
  segs = [
    (100.0, 0.0), (20.0, 0.0), (48.0, 0.01),
    (20.5, -7.7), (39.0, 0.02), (128.0, 0.0),
    (44.0, 0.0), (31.5, -0.01), (22.0, 0.0),
    (13.0, -11.0), (70.0, 0.02),
    (49.0, -8.0), (5.7, -0.03), (6.3, 0.05),
    (50.6, -13.3), (34.0, 0.0),
  ]
  for length, dth_deg in segs:
    th += math.radians(dth_deg)
    x, y = xy[-1]
    xy.append((x + length * math.cos(th), y + length * math.sin(th)))
  ks = _polyline_curvatures(xy)
  # True circumcircle curvature of the tightest bend (13.3 deg across 61 m + 85 m chords) is ~0.0032 1/m (~56 mph).
  # Without collinear collapse and the raised sparse-corner threshold, these vertices spiked to 0.0077-0.0166 1/m (25-36 mph).
  assert max(abs(k) for k in ks) < 0.0045
  # The 13.3 deg bend at index 14 still preserves its true gentle curvature (~0.0032 1/m, right turn positive).
  assert 0.0020 < ks[14] < 0.0045


def test_polyline_curvatures_sharp_single_vertex_corner_still_clamps():
  import math
  from openpilot.system.bogpilot.osm.mapd_v2 import _polyline_curvatures
  # A genuine sharp 45 deg single-vertex corner between two 60 m straight segments must still clamp to protect the turn.
  th = math.radians(-45.0)
  xy = [(0.0, 0.0), (60.0, 0.0), (60.0 + 60.0 * math.cos(th), 60.0 * math.sin(th))]
  ks = _polyline_curvatures(xy)
  assert ks[1] > 0.025
def test_polyline_curvatures_hard_right_turn_before_signal_still_slows():
  import math
  from openpilot.system.bogpilot.osm.mapd_v2 import _polyline_curvatures
  # Synthetic anonymized geometry of a known-good hard right turn (~38 deg, ~26 m radius, ~16 mph at 2.0 m/s^2)
  # following a 66 m straight approach: must keep high curvature so CSC still slows properly.
  xy = [(0.0, 0.0)]
  th = 0.0
  for length, dth_deg in [(58.0, 0.0), (66.3, 8.4), (19.5, -37.7), (7.2, -2.8)]:
    th += math.radians(dth_deg)
    x, y = xy[-1]
    xy.append((x + length * math.cos(th), y + length * math.sin(th)))
  ks = _polyline_curvatures(xy)
  # Apex at index 2 is a sharp right turn (positive in roadCurvature convention): k ~ 0.038 1/m (~16 mph).
  assert ks[2] > 0.030
