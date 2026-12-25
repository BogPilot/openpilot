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
