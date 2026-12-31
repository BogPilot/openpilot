"""Current-road-only lookahead for the mapd v2 path used by Curve Speed Control.

mapd v2 builds mapdExtendedOut.path from the current way plus the next ways it chains ahead. At a junction it picks one
continuation, which can be a turning leg, and the curve planner then brakes for a bend the car may not drive.

This trims the chained path so the map lookahead only follows the current road:
  - where the way simply continues (the end node joins exactly two ways, or the only legal continuation is the same
    road by name or ref), the lookahead keeps extending, including across way splits;
  - at a real junction the lookahead extends only along a legal continuation with the same name or ref whose heading
    change, measured about JUNCTION_LOOK_M past the node, is under STRAIGHT_DEG;
  - otherwise the lookahead ends at that node, so nothing beyond it can cause map curve braking.
A one-way continuation driven against its allowed direction is never followed (tiles store oneway=-1 ways reversed, so
stored order is the allowed direction). Blinker and navigation never add a turn.

When the path cannot be checked (no tiles, unknown way, path not starting on the current way, any error) the lookahead
is cut at the end of the current way when that end can be located, otherwise the path is left unchanged.
Curvature on the kept part of the path is untouched.

Offline tile loading is strictly non-blocking: TileStore.graph_for() never parses tiles on the calling thread
(plannerd's 20 Hz loop). Cold loads and mid-drive tile-boundary reloads run in a daemon background thread with
cooperative GIL yielding and a compact way representation, swapping the new RoadGraph in atomically when ready.
"""
from __future__ import annotations

from array import array
from collections import defaultdict
import logging
import math
import os
from pathlib import Path
import sys
import threading
import time

JUNCTION_LOOK_M = 25.0        # m, heading measured this far before / past the junction
STRAIGHT_DEG = 45.0           # deg, a same-road continuation at a junction must turn less than this
MAX_CHAIN = 40                # chained ways limit
CHAIN_HORIZON_M = 700.0       # m, chain at least this far ahead
TILE_RELOAD_S = 30.0          # s, minimum interval between tile directory scans after a miss
LOAD_YIELD_EVERY = 400        # ways parsed between cooperative GIL yields in the background loader
LOAD_YIELD_S = 0.001
LOAD_ERR_LOG_S = 60.0
LOADER_NICE = 10              # background tile loader: nice 10, SCHED_OTHER
LOADER_CORES = (0, 1, 2)      # same cores as the mapd download work: off core 7 (modeld, plannerd, radard, dmonitoringmodeld),
                              # core 6 (camerad), core 5 (UI), core 4 (card, controlsd, selfdrived), core 3 (pandad, encoderd)
_LOG = logging.getLogger(__name__)          # s, yield duration so 20 Hz control loops never experience GIL stalls
EARTH_RADIUS_M = 6371000.0

OFFLINE_SCHEMA = """
@0xda3a0d9284ca402f;
enum HighwayClass {
  motorway @0;
  motorwayLink @1;
  trunk @2;
  trunkLink @3;
  primary @4;
  primaryLink @5;
  secondary @6;
  secondaryLink @7;
  tertiary @8;
  tertiaryLink @9;
  unclassified @10;
  residential @11;
  livingStreet @12;
  service @13;
  other @14;
}
struct Way {
  name @0 :Text;
  ref @1 :Text;
  maxSpeed @2 :Float64;
  minLat @3 :Float64;
  minLon @4 :Float64;
  maxLat @5 :Float64;
  maxLon @6 :Float64;
  nodes @7 :List(Coordinates);
  lanes @8 :UInt8;
  advisorySpeed @9 :Float64;
  hazard @10 :Text;
  oneWay @11 :Bool;
  maxSpeedForward @12 :Float64;
  maxSpeedBackward @13 :Float64;
  id @14 :Int64;
  highwayClass @15 :HighwayClass;
  maxSpeedConditional @16 :Text;
  maxSpeedForwardConditional @17 :Text;
  maxSpeedBackwardConditional @18 :Text;
}
struct Coordinates {
  latitude @0 :Float64;
  longitude @1 :Float64;
}
struct Offline {
  minLat @0 :Float64;
  minLon @1 :Float64;
  maxLat @2 :Float64;
  maxLon @3 :Float64;
  ways @4 :List(Way);
  overlap @5 :Float64;
}
"""


def _key(lat: float, lon: float) -> tuple[int, int]:
  return (round(lat * 1e6), round(lon * 1e6))


def _angdiff(a: float, b: float) -> float:
  return (a - b + 180.0) % 360.0 - 180.0


class _CompactWay:
  """Memory-compact way record (flat double array for nodes, interned strings) used by RoadGraph."""
  __slots__ = ("id", "name", "ref", "one_way", "coords")

  def __init__(self, wid: int, name: str, ref: str, one_way: bool, coords: array):
    self.id = wid
    self.name = sys.intern(name) if name else ""
    self.ref = sys.intern(ref) if ref else ""
    self.one_way = one_way
    self.coords = coords

  def __len__(self) -> int:
    return len(self.coords) // 2

  def start_key(self) -> tuple[int, int]:
    c = self.coords
    return _key(c[0], c[1])

  def end_key(self) -> tuple[int, int]:
    c = self.coords
    return _key(c[-2], c[-1])

  def node_list(self, forward: bool = True) -> list[tuple[float, float]]:
    c = self.coords
    n = len(c)
    if forward:
      return [(c[i], c[i + 1]) for i in range(0, n, 2)]
    return [(c[i], c[i + 1]) for i in range(n - 2, -1, -2)]


def _to_compact(w) -> _CompactWay | None:
  if isinstance(w, _CompactWay):
    return w if len(w) >= 2 else None
  ns = w["nodes"]
  if len(ns) < 2:
    return None
  c = array("d")
  for lat, lon in ns:
    c.append(float(lat))
    c.append(float(lon))
  return _CompactWay(int(w["id"]), str(w.get("name") or ""), str(w.get("ref") or ""), bool(w.get("oneWay", False)), c)


class RoadGraph:
  """Ways of one offline tile area, indexed by way id and by end node."""

  def __init__(self, ways, yield_every: int = 0):
    """yield_every > 0 (background loader only): sleep LOAD_YIELD_S every yield_every ways so a long build releases
    the GIL in short stretches instead of holding it for the whole graph."""
    self.ways: dict[int, _CompactWay] = {}
    self.ends: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, w in enumerate(ways):
      cw = _to_compact(w)
      if cw is not None and cw.id not in self.ways:
        self.ways[cw.id] = cw
      if yield_every and i % yield_every == yield_every - 1:
        time.sleep(LOAD_YIELD_S)
    for i, cw in enumerate(self.ways.values()):
      sk = cw.start_key()
      ek = cw.end_key()
      self.ends[sk].append(cw.id)
      if ek != sk:
        self.ends[ek].append(cw.id)
      if yield_every and i % yield_every == yield_every - 1:
        time.sleep(LOAD_YIELD_S)

  @staticmethod
  def _xy(p, lat0, lon0):
    k = math.pi / 180.0 * EARTH_RADIUS_M
    return ((p[1] - lon0) * math.cos(math.radians(lat0)) * k, (p[0] - lat0) * k)

  @staticmethod
  def travel_nodes(w, forward: bool):
    if isinstance(w, _CompactWay):
      return w.node_list(forward)
    return list(w["nodes"]) if forward else list(reversed(w["nodes"]))

  def _heading(self, nodes, arrival: bool, look: float = JUNCTION_LOOK_M):
    """nodes in travel order. arrival=True: heading arriving at the last node; False: heading leaving the first node."""
    pts = [self._xy(p, nodes[0][0], nodes[0][1]) for p in nodes]
    acc, j = 0.0, 0
    if arrival:
      j = len(pts) - 1
      while j > 0 and acc < look:
        acc += math.dist(pts[j], pts[j - 1])
        j -= 1
      if j == len(pts) - 1:
        return None
      a, b = pts[j], pts[-1]
    else:
      while j < len(pts) - 1 and acc < look:
        acc += math.dist(pts[j], pts[j + 1])
        j += 1
      if j == 0:
        return None
      a, b = pts[0], pts[j]
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360.0

  def candidates(self, way_id: int, forward: bool):
    w = self.ways.get(way_id)
    if w is None:
      return []
    tn = self.travel_nodes(w, forward)
    end = _key(*tn[-1])
    din = self._heading(tn, arrival=True)
    out = []
    if din is None:
      return []
    for cid in self.ends.get(end, ()):
      if cid == way_id:
        continue
      c = self.ways[cid]
      cfwd = c.start_key() == end
      legal = not ((not cfwd) and c.one_way)
      cn = self.travel_nodes(c, cfwd)
      if _key(*cn[0]) != end:
        continue
      dout = self._heading(cn, arrival=False)
      if dout is None:
        continue
      out.append({"id": cid, "forward": cfwd, "legal": legal, "turn": _angdiff(dout, din), "way": c})
    return out

  @staticmethod
  def _same_road(a: _CompactWay, b: _CompactWay) -> bool:
    if a.name and a.name == b.name:
      return True
    if a.ref and b.ref:
      ra = {x.strip() for x in a.ref.split(";")}
      rb = {x.strip() for x in b.ref.split(";")}
      return bool(ra & rb)
    return False

  def incident(self, node_key) -> set[int]:
    return set(self.ends.get(node_key, ()))

  def road_continuation(self, way_id: int, forward: bool):
    """Return (choice, reason). choice is the candidate the current road continues onto, or None to end lookahead."""
    w = self.ways.get(way_id)
    if w is None:
      return None, "unknown"
    tn = self.travel_nodes(w, forward)
    end = _key(*tn[-1])
    legal = [c for c in self.candidates(way_id, forward) if c["legal"]]
    if not legal:
      return None, "end"
    if len(self.incident(end)) <= 2 or (len(legal) == 1 and self._same_road(w, legal[0]["way"])):
      # the way simply continues (split or only same-road continuation)
      same = [c for c in legal if self._same_road(w, c["way"])]
      pick = min(same or legal, key=lambda c: abs(c["turn"]))
      return pick, "continues"
    straight = [c for c in legal if self._same_road(w, c["way"]) and abs(c["turn"]) < STRAIGHT_DEG]
    if not straight:
      return None, "junction"
    return min(straight, key=lambda c: abs(c["turn"])), "same_road"


def _demote_loader_thread() -> None:
  """Run the calling background tile-loader thread as a low-priority SCHED_OTHER thread on LOADER_CORES.

  A new thread inherits its creator's scheduling policy and CPU affinity. plannerd runs SCHED_FIFO 51 pinned to core 7,
  so without this the loader ran FIFO 51 on core 7 and starved dmonitoringmodeld (FIFO 5, core 7) for the whole tile
  parse. On Linux, sched_setscheduler / setpriority(PRIO_PROCESS) / sched_setaffinity with id 0 act on the calling
  thread only, so plannerd's main thread keeps FIFO 51 on core 7. Lowering one's own priority needs no privilege.
  Best effort: every failure (non-Linux, permission) is ignored and logged at most once per LOAD_ERR_LOG_S."""
  global _LOADER_PRIO_LAST_LOG
  problems = []
  try:
    os.sched_setscheduler(0, os.SCHED_OTHER, os.sched_param(0))
  except Exception as exc:  # AttributeError off Linux, OSError on refusal
    problems.append(f"scheduler: {exc}")
  try:
    os.setpriority(os.PRIO_PROCESS, 0, LOADER_NICE)
  except Exception as exc:
    problems.append(f"nice: {exc}")
  try:
    # Do not read the current thread's affinity here: it inherited plannerd's {7}.
    n = os.cpu_count() or 1
    cores = {c for c in LOADER_CORES if c < n}
    if not cores:
      cores = {c for c in range(n) if c != 7}
    if cores:
      try:
        os.sched_setaffinity(0, cores)
      except OSError:
        if n <= 8:
          raise
        # restricted cpuset: let the kernel keep whatever subset of the other cores is permitted
        os.sched_setaffinity(0, {c for c in range(n) if c != 7})
  except Exception as exc:
    problems.append(f"affinity: {exc}")
  if problems:
    now = time.monotonic()
    if now - _LOADER_PRIO_LAST_LOG >= LOAD_ERR_LOG_S:
      _LOADER_PRIO_LAST_LOG = now
      _LOG.warning("mapd offline tile loader priority not fully lowered: %s", "; ".join(problems))


_LOADER_PRIO_LAST_LOG = -1e9
_OFFLINE_SCHEMA_MOD = None
_OFFLINE_SCHEMA_LOCK = threading.Lock()


def _get_offline_schema():
  global _OFFLINE_SCHEMA_MOD
  if _OFFLINE_SCHEMA_MOD is not None:
    return _OFFLINE_SCHEMA_MOD
  with _OFFLINE_SCHEMA_LOCK:
    if _OFFLINE_SCHEMA_MOD is not None:
      return _OFFLINE_SCHEMA_MOD
    import capnp
    schema_path = Path(__file__).with_name("offline.capnp")
    parser = capnp.SchemaParser()
    mod = parser.load(str(schema_path))
    _OFFLINE_SCHEMA_MOD = mod
    return mod


def _in_bounds(lat: float, lon: float, b: tuple[float, float, float, float] | None) -> bool:
  return b is not None and b[0] <= lat <= b[2] and b[1] <= lon <= b[3]


class TileStore:
  """Non-blocking lazy loader for mapd offline tiles under <osm root>/offline.

  graph_for() never performs disk I/O or capnp parsing on the calling thread: on a cold miss or when the vehicle leaves
  the current home tile, it dispatches a single daemon background thread that parses the home tile plus touching
  neighbors with cooperative GIL yielding, then swaps the new RoadGraph in atomically. While reloading across a tile
  boundary, the previously loaded 3x3 graph continues serving lookups seamlessly if it still covers (lat, lon).
  """

  def __init__(self, root: Path | str = "/data/media/0/osm/offline"):
    self.root = Path(root)
    self.graph: RoadGraph | None = None
    self.bounds: tuple[float, float, float, float] | None = None
    self._home_bounds: tuple[float, float, float, float] | None = None
    self._schema = None
    self._last_miss_scan = -1e9
    self._last_err_log = -1e9
    self._lock = threading.Lock()
    self._loading = False
    self._loader_thread: threading.Thread | None = None

  def _load_schema(self):
    return _get_offline_schema()

  def _load_sync(self, lat: float, lon: float) -> tuple[RoadGraph, tuple[float, float, float, float], tuple[float, float, float, float]] | None:
    found = []
    for dirpath, _dirs, names in os.walk(self.root):
      for n in names:
        parts = n.split("_")
        if len(parts) != 4:
          continue
        try:
          mn_lat, mn_lon, mx_lat, mx_lon = (float(p) for p in parts)
        except ValueError:
          continue
        found.append((Path(dirpath) / n, (mn_lat, mn_lon, mx_lat, mx_lon)))
    home = [bb for _p, bb in found if _in_bounds(lat, lon, bb)]
    if not home:
      return None
    # the containing tile plus every tile touching it, so ways crossing a tile edge keep their continuations
    h = home[0]
    files = [(p, bb) for p, bb in found
             if bb[0] <= h[2] + 1e-6 and bb[2] >= h[0] - 1e-6 and bb[1] <= h[3] + 1e-6 and bb[3] >= h[1] - 1e-6]
    schema = self._load_schema()
    ways: list[_CompactWay] = []
    bounds = None
    parsed = 0
    for path, bb in files:
      raw = path.read_bytes()
      msg = schema.Offline.from_bytes_packed(raw, traversal_limit_in_words=2 ** 60)
      for w in msg.ways:
        coords = array("d")
        for node in w.nodes:
          coords.append(float(node.latitude))
          coords.append(float(node.longitude))
        if len(coords) >= 4:
          ways.append(_CompactWay(int(w.id), str(w.name or ""), str(w.ref or ""), bool(w.oneWay), coords))
        parsed += 1
        if parsed % LOAD_YIELD_EVERY == 0:
          time.sleep(LOAD_YIELD_S)
      bounds = bb if bounds is None else (min(bounds[0], bb[0]), min(bounds[1], bb[1]), max(bounds[2], bb[2]), max(bounds[3], bb[3]))
    if bounds is None:
      return None
    return RoadGraph(ways, yield_every=LOAD_YIELD_EVERY), bounds, h

  def _bg_load(self, lat: float, lon: float, now: float) -> None:
    if threading.current_thread() is not threading.main_thread():
      _demote_loader_thread()
    try:
      result = self._load_sync(lat, lon)
    except Exception as exc:
      result = None
      if now - self._last_err_log >= LOAD_ERR_LOG_S:
        self._last_err_log = now
        _LOG.warning("mapd offline tile load failed: %s", exc)
    with self._lock:
      if result is not None:
        self.graph, self.bounds, self._home_bounds = result
      else:
        self._last_miss_scan = now
      self._loading = False

  def wait(self, timeout: float | None = None) -> None:
    """Wait for any in-flight background tile load to complete (tests only; never call on a control loop)."""
    t = self._loader_thread
    if t is not None and t.is_alive():
      t.join(timeout=timeout)

  def graph_for(self, lat: float, lon: float, now: float = 0.0) -> RoadGraph | None:
    with self._lock:
      graph = self.graph
      bounds = self.bounds
      home_bounds = self._home_bounds
      if graph is not None and _in_bounds(lat, lon, home_bounds):
        return graph
      current = graph if (graph is not None and _in_bounds(lat, lon, bounds)) else None
      if self._loading:
        return current
      # Only rate-limit retries after a miss; crossing into a new tile triggers an immediate background preload.
      if current is None and now - self._last_miss_scan < TILE_RELOAD_S:
        return None
      self._loading = True
      t = threading.Thread(target=self._bg_load, args=(lat, lon, now), name="bp-tile-load", daemon=True)
      self._loader_thread = t
    t.start()
    return current


def _path_way_sequence(graph: RoadGraph, nodes, way_id: int, forward: bool):
  """Split the published path node keys into the current way and the chained next ways.

  Returns list of (way_id, forward, start_index, end_index) with indices into nodes, or None when the path does not
  start on the current way."""
  w = graph.ways.get(way_id)
  if w is None or len(nodes) < 2:
    return None
  tn = [_key(*p) for p in graph.travel_nodes(w, forward)]
  if nodes[0] != tn[0]:
    return None
  seq = [(way_id, forward, 0, len(tn) - 1)]
  i = len(tn) - 1
  if i >= len(nodes) or nodes[i] != tn[-1]:
    return None
  guard = 0
  while i < len(nodes) - 1 and guard < MAX_CHAIN:
    guard += 1
    cur_id, cur_fwd = seq[-1][0], seq[-1][1]
    found = None
    for c in graph.candidates(cur_id, cur_fwd):
      cn = [_key(*p) for p in graph.travel_nodes(graph.ways[c["id"]], c["forward"])]
      if len(cn) < 2 or i + 1 >= len(nodes) or nodes[i + 1] != cn[1]:
        continue
      # match as many nodes as possible
      k = 0
      while k < len(cn) and i + k < len(nodes) and nodes[i + k] == cn[k]:
        k += 1
      if k < len(cn) and i + k < len(nodes):
        continue  # the chained way diverges from the published path before either ends
      if found is None or k > found[1]:
        found = (c, k)
    if found is None:
      break
    c, k = found
    seq.append((c["id"], c["forward"], i, i + len(graph.ways[c["id"]]) - 1))
    i = i + len(graph.ways[c["id"]]) - 1
  return seq


def _current_way_end(graph: RoadGraph, keys, way_id: int, forward: bool):
  w = graph.ways.get(way_id)
  if w is None or len(keys) < 2:
    return None
  tn = [_key(*p) for p in graph.travel_nodes(w, forward)]
  if keys[0] != tn[0]:
    return None
  i = len(tn) - 1
  if i >= len(keys) or keys[i] != tn[-1]:
    return None
  return i


def _extend_along_road(graph: RoadGraph, base_nodes: list[tuple[float, float]], cur_id: int, cid: int, cfwd: bool):
  rebuilt = list(base_nodes)
  seen = {cur_id}
  for _ in range(MAX_CHAIN):
    rebuilt += graph.travel_nodes(graph.ways[cid], cfwd)[1:]
    seen.add(cid)
    total = sum(math.dist(RoadGraph._xy(a, rebuilt[0][0], rebuilt[0][1]), RoadGraph._xy(b, rebuilt[0][0], rebuilt[0][1]))
                for a, b in zip(rebuilt, rebuilt[1:]))
    if total > CHAIN_HORIZON_M:
      break
    nxt, _r = graph.road_continuation(cid, cfwd)
    if nxt is None or nxt["id"] in seen:
      break
    cid, cfwd = nxt["id"], nxt["forward"]
  return rebuilt


def correct_path(graph: RoadGraph | None, path_nodes, way_id: int, forward: bool | None, blinker: str | None = None):
  """Return (nodes, changes). nodes is the current-road lookahead [(lat, lon)]; changes lists
  (cut or branch index, mapd next way, kept next way or 0 when the lookahead ends, reason, turn).

  path_nodes: [(lat, lon)] of mapdExtendedOut.path in order. Unchanged when the lookahead already follows the
  current road. blinker is ignored (kept for call compatibility)."""
  nodes_ll = [(float(a), float(b)) for a, b in path_nodes]
  if graph is None or forward is None or way_id == 0:
    return nodes_ll, []
  keys = [_key(a, b) for a, b in nodes_ll]
  seq = _path_way_sequence(graph, keys, way_id, bool(forward))
  if seq is None:
    end = _current_way_end(graph, keys, way_id, bool(forward))
    if end is not None and end < len(nodes_ll) - 1 and end >= 1:
      return nodes_ll[:end + 1], [(end, 0, 0, "unchecked", 0.0)]
    return nodes_ll, []
  if len(seq) < 2 and seq[0][3] >= len(nodes_ll) - 1:
    return nodes_ll, []
  cur_id, cur_fwd = seq[0][0], seq[0][1]
  for idx in range(1, len(seq)):
    nid, nfwd, s_i, _e = seq[idx]
    choice, reason = graph.road_continuation(cur_id, cur_fwd)
    if choice is None:
      turn = next((c["turn"] for c in graph.candidates(cur_id, cur_fwd) if c["id"] == nid), 0.0)
      return nodes_ll[:s_i + 1], [(s_i, nid, 0, reason, turn)]
    if choice["id"] != nid:
      turn = next((c["turn"] for c in graph.candidates(cur_id, cur_fwd) if c["id"] == nid), 0.0)
      rebuilt = _extend_along_road(graph, nodes_ll[:s_i + 1], cur_id, choice["id"], choice["forward"])
      return rebuilt, [(s_i, nid, choice["id"], reason, turn)]
    cur_id, cur_fwd = nid, nfwd
  # the chain could not be followed to the end of the published path: keep only what was verified, and extend it
  # along the current road ourselves when the road continues
  last_end = seq[-1][3]
  if last_end < len(nodes_ll) - 1:
    verified = nodes_ll[:last_end + 1]
    choice, _r = graph.road_continuation(cur_id, cur_fwd)
    if choice is None or len(verified) < 2:
      return verified, [(last_end, 0, 0, "unchecked", 0.0)]
    rebuilt = _extend_along_road(graph, verified, cur_id, choice["id"], choice["forward"])
    return rebuilt, [(last_end, 0, choice["id"], "unchecked", 0.0)]
  return nodes_ll, []

