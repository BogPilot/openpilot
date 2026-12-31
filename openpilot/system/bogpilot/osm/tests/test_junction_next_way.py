"""Synthetic tests for the mapd v2 current-road-only lookahead used by Curve Speed Control."""
import math

from openpilot.system.bogpilot.osm.junction_next_way import RoadGraph, correct_path

LAT0 = 10.0
LON0 = 10.0
M_PER_DEG = math.pi / 180.0 * 6371000.0


def ll(x_m: float, y_m: float):
  return (LAT0 + y_m / M_PER_DEG, LON0 + x_m / (M_PER_DEG * math.cos(math.radians(LAT0))))


def way(wid, pts, name="", ref="", one_way=False, hw="residential"):
  return {"id": wid, "name": name, "ref": ref, "oneWay": one_way, "hw": hw, "nodes": [ll(x, y) for x, y in pts]}


def line(x0, y0, heading_deg, length, step=10.0):
  h = math.radians(heading_deg)
  n = int(length / step)
  return [(x0 + math.sin(h) * step * i, y0 + math.cos(h) * step * i) for i in range(n + 1)]


def arc(cx, cy, r, a0, a1, step_deg=10.0):
  n = max(1, int(abs(a1 - a0) / step_deg))
  return [(cx + r * math.sin(math.radians(a0 + (a1 - a0) * i / n)),
           cy + r * math.cos(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def path_of(graph, seq):
  wid, fwd = seq[0]
  nodes = graph.travel_nodes(graph.ways[wid], fwd)
  for wid, fwd in seq[1:]:
    nodes += graph.travel_nodes(graph.ways[wid], fwd)[1:]
  return nodes


def same(a, b):
  return [tuple(round(v, 6) for v in p) for p in a] == [tuple(round(v, 6) for v in p) for p in b]


class TestSplitContinuation:
  def test_degree_two_split_keeps_extending_through_a_bend(self):
    # the same unnamed road is split in two at a node and bends 70 deg there: still the current road
    first = line(0, -100, 0, 100)
    second = line(0, 0, 70, 150)
    g = RoadGraph([way(1, first), way(2, second)])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert changes == []
    assert same(fixed, nodes)

  def test_split_then_curve_on_next_way_is_kept(self):
    first = line(0, -100, 0, 100)
    curve = arc(60, 0, 60, 270, 360)[1:]
    g = RoadGraph([way(1, first, name="Road"), way(2, [(0, 0)] + curve, name="Road")])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert changes == [] and same(fixed, nodes)


class TestSameNameStraightContinuation:
  def setup_graph(self):
    return RoadGraph([
      way(1, line(0, -100, 0, 100), name="Main"),
      way(2, line(0, 0, 10, 150), name="Main"),
      way(3, line(0, 0, 90, 80), name="Cross"),
      way(4, line(0, 0, 270, 80), name="Cross"),
    ])

  def test_same_name_straight_is_kept(self):
    g = self.setup_graph()
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert changes == [] and same(fixed, nodes)

  def test_cross_street_choice_is_replaced_by_same_name_straight(self):
    g = self.setup_graph()
    nodes = path_of(g, [(1, True), (3, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert len(changes) == 1 and changes[0][2] == 2
    assert same(fixed, path_of(g, [(1, True), (2, True)]))

  def test_same_ref_counts_as_same_road(self):
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), ref="R 5"),
      way(2, line(0, 0, 5, 150), ref="R 5"),
      way(3, line(0, 0, 80, 80), name="Side"),
    ])
    nodes = path_of(g, [(1, True), (3, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert changes and changes[0][2] == 2


class TestTJunctionEnd:
  def test_same_name_turn_at_t_ends_lookahead(self):
    # road turns 90 deg at the T and keeps its name; the driver slows manually
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), name="Bend Road"),
      way(2, line(0, 0, 90, 120), name="Bend Road"),
      way(3, line(0, 0, 0, 120), name="Other Road"),
    ])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert len(changes) == 1 and changes[0][2] == 0
    assert same(fixed, g.travel_nodes(g.ways[1], True))

  def test_only_legal_turn_onto_other_road_ends_lookahead(self):
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), name="End Road"),
      way(2, line(0, 0, 90, 120), name="Cross Road"),
      way(3, list(reversed(line(0, 0, 270, 120))), name="Cross Road", one_way=True),
    ])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert len(changes) == 1 and changes[0][2] == 0
    assert same(fixed, g.travel_nodes(g.ways[1], True))

  def test_blinker_does_not_add_a_turn(self):
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), name="Bend Road"),
      way(2, line(0, 0, 90, 120), name="Bend Road"),
      way(3, line(0, 0, 0, 120), name="Other Road"),
    ])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, _ = correct_path(g, nodes, 1, True, blinker="right")
    assert same(fixed, g.travel_nodes(g.ways[1], True))


class TestOneWay:
  def test_against_one_way_is_never_followed(self):
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), name="Main"),
      # stored heading south and ending at the junction: leaving northbound goes against it
      way(2, list(reversed(line(0, 0, 0, 120))), name="Main", one_way=True),
      way(3, line(0, 0, 90, 80), name="Side"),
    ])
    c2 = [c for c in g.candidates(1, True) if c["id"] == 2][0]
    assert not c2["legal"]
    choice, _ = g.road_continuation(1, True)
    assert choice is None

  def test_opposing_split_leg_is_replaced_by_straight_same_road(self):
    approach = line(0, -120, 0, 120)
    straight = line(0, 0, 0, 150)
    loop = [(5 + 5 * math.cos(math.radians(a)), 5 * math.sin(math.radians(a))) for a in range(180, 361, 15)] + [(10, -60)]
    g = RoadGraph([
      way(1, approach, name="Split Road", one_way=True, hw="tertiary"),
      way(2, straight, name="Split Road", hw="tertiary"),
      way(3, loop, name="Split Road", one_way=True, hw="residential"),
    ])
    nodes = path_of(g, [(1, True), (3, True)])
    fixed, changes = correct_path(g, nodes, 1, True)
    assert len(changes) == 1 and changes[0][1] == 3 and changes[0][2] == 2
    assert same(fixed, path_of(g, [(1, True), (2, True)]))


class TestUnchecked:
  def test_no_graph_leaves_path_unchanged(self):
    g = RoadGraph([way(1, line(0, -100, 0, 100)), way(2, line(0, 0, 0, 100))])
    nodes = path_of(g, [(1, True), (2, True)])
    fixed, changes = correct_path(None, nodes, 1, True)
    assert changes == [] and fixed == nodes

  def test_path_not_matching_chain_is_cut_at_current_way_end(self):
    g = RoadGraph([
      way(1, line(0, -100, 0, 100), name="Main"),
      way(2, line(0, 0, 0, 100), name="Main"),
    ])
    nodes = path_of(g, [(1, True), (2, True)])
    # corrupt a chained node so the chain cannot be matched
    bad = list(nodes)
    bad[-1] = ll(500, 500)
    fixed, changes = correct_path(g, bad, 1, True)
    assert changes and changes[0][3] == "unchecked"
    assert same(fixed, path_of(g, [(1, True), (2, True)]))


class TestTileStoreNonBlocking:
  """Regression tests for Item 1: TileStore must never block plannerd's 20 Hz loop on cold load or tile crossings."""

  @staticmethod
  def _write_synthetic_tile(root, bb, n_ways: int, base_id: int = 1):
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
    fname = f"{bb[0]:.2f}_{bb[1]:.2f}_{bb[2]:.2f}_{bb[3]:.2f}"
    (root / fname).write_bytes(msg.to_bytes_packed())

  def test_cold_tile_load_never_blocks_20hz_loop(self, tmp_path):
    import time
    from openpilot.system.bogpilot.osm.junction_next_way import TileStore

    # Build a synthetic tile large enough that synchronous capnp parsing takes well over 50 ms
    self._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=15000, base_id=1)
    store = TileStore(tmp_path)

    # Simulate 20 Hz plannerd loop ticks while the cold tile loads in the background
    max_step_ms = 0.0
    t_start = time.monotonic()
    graph = None
    for tick in range(200):
      t0 = time.monotonic()
      graph = store.graph_for(10.5, 10.5, now=100.0 + tick * 0.05)
      dt_ms = (time.monotonic() - t0) * 1000.0
      if dt_ms > max_step_ms:
        max_step_ms = dt_ms
      if graph is not None:
        break
      time.sleep(0.01)
    store.wait(timeout=15.0)
    graph = store.graph_for(10.5, 10.5, now=200.0)
    assert graph is not None and len(graph.ways) == 15000
    assert max_step_ms < 25.0, f"plannerd tick blocked for {max_step_ms:.1f} ms during cold tile load"
    assert time.monotonic() - t_start < 15.0

  def test_mid_drive_tile_boundary_crossing_preloads_without_stall_or_gap(self, tmp_path):
    import time
    from openpilot.system.bogpilot.osm.junction_next_way import TileStore

    # Three adjacent tiles along latitude: [10,11], [11,12], [12,13]
    self._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=200, base_id=1000)
    self._write_synthetic_tile(tmp_path, (11.0, 10.0, 12.0, 11.0), n_ways=200, base_id=2000)
    self._write_synthetic_tile(tmp_path, (12.0, 10.0, 13.0, 11.0), n_ways=200, base_id=3000)
    store = TileStore(tmp_path)

    # Cold load in tile 0 ([10,11]) -> loads tile 0 + touching tile 1 ([11,12])
    assert store.graph_for(10.5, 10.5, now=1.0) is None
    store.wait(timeout=10.0)
    g0 = store.graph_for(10.5, 10.5, now=2.0)
    assert g0 is not None and 1000 in g0.ways and 2000 in g0.ways and 3000 not in g0.ways

    # Cross into tile 1 ([11,12]): must NOT stall, must still return existing graph immediately (zero gap),
    # and must trigger a background preload that pulls in tile 2 ([12,13]).
    t0 = time.monotonic()
    g_cross = store.graph_for(11.5, 10.5, now=3.0)
    dt_ms = (time.monotonic() - t0) * 1000.0
    assert dt_ms < 25.0, f"tile crossing blocked for {dt_ms:.1f} ms"
    assert g_cross is g0, "mid-drive tile crossing must keep serving the loaded neighborhood while preloading"
    store.wait(timeout=10.0)
    g1 = store.graph_for(11.5, 10.5, now=4.0)
    assert g1 is not None and 3000 in g1.ways



  def test_bg_load_logs_errors_rate_limited(self, tmp_path, caplog):
    import logging
    from openpilot.system.bogpilot.osm.junction_next_way import LOAD_ERR_LOG_S, TileStore
    store = TileStore(tmp_path)
    def boom(lat, lon):
      raise RuntimeError("corrupt tile")
    store._load_sync = boom
    with caplog.at_level(logging.WARNING):
      store._bg_load(0.0, 0.0, 100.0)
      store._bg_load(0.0, 0.0, 105.0)
      store._bg_load(0.0, 0.0, 100.0 + LOAD_ERR_LOG_S + 1.0)
    msgs = [r.message for r in caplog.records if "corrupt tile" in r.message]
    assert len(msgs) == 2

  def test_schema_load_does_not_remove_import_hook_or_leak_tempfile(self, monkeypatch):
    import glob, tempfile
    import openpilot.system.bogpilot.osm.junction_next_way as jnw
    monkeypatch.setattr(jnw, "_OFFLINE_SCHEMA_MOD", None)
    before = set(glob.glob(f"{tempfile.gettempdir()}/offline_schema_*.capnp"))
    called_remove = []
    import capnp
    if hasattr(capnp, "remove_import_hook"):
      monkeypatch.setattr(capnp, "remove_import_hook", lambda: called_remove.append(True))
    mod = jnw._get_offline_schema()
    after = set(glob.glob(f"{tempfile.gettempdir()}/offline_schema_*.capnp"))
    assert mod is not None
    assert called_remove == []
    assert after == before
