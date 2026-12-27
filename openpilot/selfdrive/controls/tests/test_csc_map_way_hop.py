"""MapWayHopGuard on mapdExtendedOut.path: hold the last accepted path while mapd is on a different, unconfirmed way
(up to 2 s), adopt when mapd confirms a way, startup passes through. Synthetic."""
from openpilot.selfdrive.controls.lib.ap1_curve_speed import MapWayHopGuard, WAY_HOP_CONFIRM_S
from openpilot.system.bogpilot.osm.mapd_v2 import MapPathTracker, parse
from types import SimpleNamespace

DT = 0.05


def sample(tr, pts, now):
  tr.gate_ok = True
  tr.new_candidate(list(pts), now)


def confirmed(g, tr, pts, now, way=1):
  sample(tr, pts, now)
  g.update(tr, way, "current", DT, now)


def test_transient_hop_holds_last_confirmed_path_and_counts_down():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  assert tr.ahead(20.0, DT, 0.0)[0][0] < 150.0
  # hop to another way, unconfirmed, with a tighter curve close ahead
  sample(tr, [(30.0, 0.05)], 0.5)
  held = None
  for i in range(20):   # 1 s
    g.update(tr, 2, "possible", DT, 0.5 + i * DT)
    held = tr.ahead(20.0, DT, 0.5 + i * DT)
  assert held and held[0][1] == 0.01          # still the confirmed road's curve
  # snap back: confirmed again, next sample adopted
  sample(tr, [(120.0, 0.01)], 1.6)
  g.update(tr, 1, "current", DT, 1.6)
  out = tr.ahead(0.0, DT, 1.6)
  assert out[0][1] == 0.01 and out[0][0] == 120.0


def test_hop_confirmed_current_on_new_way_accepts_new_path():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.2)
  g.update(tr, 2, "possible", DT, 0.2)
  sample(tr, [(30.0, 0.05)], 0.4)
  g.update(tr, 2, "current", DT, 0.4)
  assert tr.ahead(0.0, DT, 0.4)[0][1] == 0.05


def test_startup_without_prior_current_way_passes_through():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(30.0, 0.05)], 0.0)
  g.update(tr, 5, "possible", DT, 0.0)
  assert tr.ahead(0.0, DT, 0.0)[0][1] == 0.05


def test_sustained_unconfirmed_way_is_accepted_after_timeout():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.1)
  adopted = False
  t = 0.1
  for _ in range(int(WAY_HOP_CONFIRM_S / DT) + 3):
    g.update(tr, 2, "extended", DT, t)
    t += DT
    if tr.points and tr.points[0][1] == 0.05:
      adopted = True
      break
  assert adopted


def test_missing_way_fields_pass_through():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(150.0, 0.01)], 0.0)
  sample(tr, [(30.0, 0.05)], 0.2)
  g.update(tr, 0, "", DT, 0.2)
  assert tr.ahead(0.0, DT, 0.2)[0][1] == 0.05


def test_parse_carries_way_fields_and_tile_loaded():
  msg = SimpleNamespace(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                        mapCurveSpeed=12.0, roadName="Main", wayId=42, waySelectionType="possible",
                        distanceFromWayCenter=3.0)
  d = parse(msg)
  assert d.way_id == 42 and d.way_selection == "possible" and d.tile_loaded
  msg.tileLoaded = False
  assert not parse(msg).tile_loaded


def test_wsel_fail_way_id_zero_and_high_dw_clear_immediately():
  g, tr = MapWayHopGuard(), MapPathTracker()
  confirmed(g, tr, [(100.0, 0.02)], 0.0, way=1)
  assert tr.ahead(10.0, DT, 0.0)

  # waySelectionType == "fail" clears immediately
  g.update(tr, 0, "fail", DT, 0.05)
  assert tr.ahead(10.0, DT, 0.05) == []

  # Restore and test wayId == 0 with non-empty selection
  confirmed(g, tr, [(100.0, 0.02)], 0.1, way=1)
  g.update(tr, 0, "possible", DT, 0.15)
  assert tr.ahead(10.0, DT, 0.15) == []

  # Restore and test distanceFromWayCenter > MAX_WAY_OFFSET_M
  confirmed(g, tr, [(100.0, 0.02)], 0.2, way=1)
  g.update(tr, 1, "extended", DT, 0.25, way_center_distance=22.0)
  assert tr.ahead(10.0, DT, 0.25) == []


def test_arterial_to_local_downgrade_not_accepted_on_first_current():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(150.0, 0.005)], 0.0)
  g.update(tr, 10, "current", DT, 0.0, way_center_distance=2.0, highway_class="tertiary", is_forward=True)
  assert tr.ahead(15.0, DT, 0.0)[0][1] == 0.005

  # Side-road hop onto residential with high dW (7.8 m) and flipped isForward, even on "current"
  sample(tr, [(12.0, 0.032)], 0.5)
  g.update(tr, 20, "current", DT, 0.5, way_center_distance=7.8, highway_class="residential", is_forward=False)
  out = tr.ahead(15.0, DT, 0.5)
  assert out and out[0][1] == 0.005   # held confirmed road, side-road sharp curve NOT accepted

  # Next tick dW jumps to 22 m -> clears tracker immediately (side-road curve never fed)
  g.update(tr, 20, "extended", DT, 0.55, way_center_distance=22.0, highway_class="residential", is_forward=False)
  assert tr.ahead(15.0, DT, 0.55) == []


def test_legitimate_arterial_to_local_turn_confirms_after_timeout():
  g, tr = MapWayHopGuard(), MapPathTracker()
  sample(tr, [(150.0, 0.005)], 0.0)
  g.update(tr, 10, "current", DT, 0.0, way_center_distance=2.0, highway_class="primary", is_forward=True)
  sample(tr, [(80.0, 0.02)], 0.1)
  t = 0.1
  adopted = False
  for _ in range(int(WAY_HOP_CONFIRM_S / DT) + 3):
    g.update(tr, 20, "current", DT, t, way_center_distance=7.2, highway_class="residential", is_forward=False)
    t += DT
    if tr.points and tr.points[0][1] == 0.02:
      adopted = True
      break
  assert adopted and g.confirmed_way == 20


def test_parse_carries_highway_class_and_is_forward():
  msg = SimpleNamespace(tileLoaded=True, speedLimit=20.0, nextSpeedLimit=0.0, nextSpeedLimitDistance=0.0,
                        mapCurveSpeed=12.0, roadName="Main", wayId=42, waySelectionType="current",
                        distanceFromWayCenter=3.5, highwayClass="tertiary", isForward=True)
  d = parse(msg)
  assert d.highway_class == "tertiary" and d.is_forward is True and d.way_center_distance == 3.5
