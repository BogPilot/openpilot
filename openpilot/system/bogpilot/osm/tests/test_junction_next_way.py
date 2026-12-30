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
