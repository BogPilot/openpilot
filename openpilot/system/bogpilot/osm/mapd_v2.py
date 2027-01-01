"""mapd v2 glue: engine switch, mapd settings, and the validated mapdOut reader shared by the planner consumers.

Engine: mapd v2 is the only engine (the former Use mapd v2 toggle, param MapdV2, is gone and its saved value is
ignored; startup writes MapdV2 = 1). mapd v2.5.0 (pinned in mapd_v2_manifest.json, installed next to v1 as osm/mapd_v2): msgq interface (mapdOut / mapdIn /
mapdExtendedOut), downloads by cell_fetch.py in a separate low-priority process so speed limits stay live.

BogPilot only READS mapd v2. mapd's own speed limit, map curve and vision curve controls stay OFF in the settings we
write (they are off in mapd's defaults too); the Speed Limit Controller and Curve Speed Control decide. The map curve
lateral acceleration mapd uses for mapCurveSpeed is pinned to MAP_CURVE_LAT_A for every personality, so the planner can
rescale mapCurveSpeed to its own learned cornering limit (CSCMapCurvature).

Reader safety (anything else reads as "no data"): the message must be fresh (<= FRESH_S), valid, from a loaded tile,
backed by a fresh usable GPS fix on the same gpsLocation / gpsLocationExternal services mapd v2 reads (gps_fix.position_usable,
<= GPS_FRESH_S), with a finite speed limit inside MIN/MAX_LIMIT_MS; mapCurveSpeed must be finite and inside MIN/MAX_CURVE_MS.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from openpilot.system.bogpilot.gps_fix import GPS_STALE_S

ENGINE_PARAM = "MapdV2"
CURVE_PARAM = "CSCMapCurvature"
SETTINGS_PARAM = "MapdSettings"                 # mapd v2 reads/writes /data/params/d/MapdSettings itself
PARAMS_DIR = Path("/data/params/d")
MAP_HORIZON_M = 500.0                           # m, mapd gathers at least this much road ahead (MIN_WAY_DIST)
MAP_CURVE_LAT_A = 2.0                           # m/s^2, written to every personality (mapd default 1.9 / 2.2 / 2.4)
# s, curve_target_speed_time_offset: mapd starts reporting a curve this many seconds (at the curve speed) before its
# jerk-limited braking distance. mapd's default is 1.5 s; 10 s lets the curve speed planner start a gentler pull earlier.
# Curves only (the next speed limit has its own offsets). The planner seeds the distance to the curve from this same
# value. The curve planner no longer reads mapd mapCurveSpeed (it uses mapdExtendedOut.path).
MAP_CURVE_TIME_OFFSET = 10.0
FRESH_S = 0.5                                   # mapdOut is published at 20 Hz
EXT_SERVICE = "mapdExtendedOut"                 # mapd v2 path ahead, published at 1 Hz (not logged)
EXT_FRESH_S = 2.5                               # s, no usable mapdExtendedOut for this long: drop the map path (vision only)
MAX_PATH_OFFSET_M = 25.0                        # m, ego farther than this from the path: reject it (vision only)
MAX_WAY_OFFSET_M = 15.0                         # m, distanceFromWayCenter above this drops the map path (vision only)
GPS_FIX_LAG_S = 1.0                             # s, inherent receiver/pipeline lag of gpsLocation fixes
MAX_GPS_AGE_S = 1.5                             # s, cap on monotonic GPS age for forward path compensation
MAP_POS_FILTER_TAU_S = 2.0                      # s, complementary-filter time constant for same-road along-track updates
MAP_POS_SNAP_M = 15.0                           # m, snap immediately when along-road residual exceeds this
MIN_PATH_CURVATURE = 1e-4                       # 1/m, straighter path nodes never limit speed
POLYLINE_MIN_CHORD_M = 14.0                     # m, min arc length on each side for local 3-point Menger curvature
POLYLINE_HEADING_GUARD_MAX_M = 30.0             # m, cap for stepping past chord endpoints in heading-change guard
POLYLINE_SPARSE_CORNER_RAD = math.radians(20.0)  # sparse (>30 m) vertices gentler than this keep true Menger chord
POLYLINE_COLLINEAR_TURN_RAD = math.radians(0.5)  # interior nodes turning less than this are collinear straight splits
EARTH_RADIUS_M = 6371000.0
GPS_SERVICES = ("gpsLocation", "gpsLocationExternal")   # exact msgq services mapd v2 reads
GPS_FRESH_S = GPS_STALE_S                       # matches gps_feed.STALE_S and no_gps_indicator.STALE_S
MIN_LIMIT_MS, MAX_LIMIT_MS = 1.0, 45.0          # same bounds as the v1 reader (map_data.py)
MIN_CURVE_MS, MAX_CURVE_MS = 4.0, 45.0          # mapd reports 0 for "no curve ahead"; below 4 m/s is not a road curve speed


def engine_v2(store=None) -> bool:
  """Always True: mapd v2 is the only map engine. A saved MapdV2 = 0 from an older build is ignored."""
  return True


def settings_json() -> str:
  """mapd v2 settings (schema 2): every mapd control off, BogPilot decides; quiet logging; fixed map-curve lat accel."""
  personality = {"target_speed_jerk": 0.6, "target_speed_accel": 1.2, "curve_target_speed_time_offset": MAP_CURVE_TIME_OFFSET,
                 "speed_limit_increase_target_speed_time_offset": 1.5, "speed_limit_decrease_target_speed_time_offset": 0.75,
                 "map_curve_target_lat_a": MAP_CURVE_LAT_A, "vision_curve_target_lat_a": 2.1,
                 "vision_curve_min_target_v": 4.4702725, "slow_down_for_next_speed_limit": True,
                 "speed_up_for_next_speed_limit": False}
  s = {
    "settings_version": 2, "msgq_queue_size": 0,
    "vision_curve_speed_control_enabled": False, "map_curve_speed_control_enabled": False,
    "speed_limit_control_enabled": False, "external_speed_limit_control_enabled": False,
    "conditional_speed_limit_control_enabled": False, "vision_curve_use_enable_speed": False,
    "speed_limit_use_enable_speed": False, "map_curve_use_enable_speed": False, "enable_speed": 0,
    "default_lane_width": 3.7,
    "subscriber": {"shadow_car_state": True, "shadow_model_v2": False, "shadow_gps_location": False,
                   "shadow_gps_location_external": False, "shadow_selfdrive_state": False},
    "speed_limit": {"press_gas_to_accept_speed_limit": False, "press_gas_to_override_speed_limit": False,
                    "adjust_set_speed_to_accept_speed_limit": False, "accept_speed_limit_timeout": 0,
                    "speed_limit_priority": "map", "speed_limit_change_requires_accept": False,
                    "hold_last_seen_speed_limit": False, "hold_speed_limit_while_changing_set_speed": True,
                    "speed_limit_offset": 0},
    "logger": {"log_level": "error", "log_json": True, "log_source": False},
    "personalities": {k: dict(personality) for k in ("relaxed", "standard", "aggressive")},
  }
  return json.dumps(s, sort_keys=True)


def launch_env(base=None) -> dict:
  """Environment for mapd_v2. gomsgq (v0.1.12) only uses openpilot's /dev/shm/msgq_<name> paths when it sees
  /dev/shm/msgq_logMessage at start (or USE_MSGQ_PREFIX=true); without it mapd would publish to /dev/shm/mapdOut, which
  no openpilot process reads, whenever it starts before logmessaged. Force the openpilot layout."""
  env = dict(os.environ if base is None else base)
  env["USE_MSGQ_PREFIX"] = "true"
  return env


def write_settings(params_dir: Path = PARAMS_DIR) -> bool:
  """Atomic write of MapdSettings before every mapd v2 start (so a setting changed in mapd's TUI never sticks)."""
  try:
    params_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_value_" + SETTINGS_PARAM, dir=params_dir)
    with os.fdopen(fd, "w") as f:
      f.write(settings_json())
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, params_dir / SETTINGS_PARAM)
    return True
  except OSError:
    return False


def _finite_in(x, lo, hi) -> float:
  try:
    x = float(x)
  except (TypeError, ValueError):
    return 0.0
  return x if math.isfinite(x) and lo <= x <= hi else 0.0


@dataclass(frozen=True)
class MapdV2Data:
  fresh: bool = False
  speed_limit: float = 0.0        # m/s, 0 = none
  next_speed_limit: float = 0.0   # m/s, 0 = none
  next_distance: float = 0.0      # m
  curve_speed: float = 0.0        # m/s, mapd mapCurveSpeed at MAP_CURVE_LAT_A, 0 = no curve ahead
  road_name: str = ""
  way_id: int = 0                 # mapd's matched OSM way (0 = none); only compared, never logged
  way_selection: str = ""         # mapd waySelectionType: current, predicted, possible, extended, fail ("" = unknown)
  way_center_distance: float = 0.0  # m, mapd distanceFromWayCenter
  tile_loaded: bool = False       # mapdOut.tileLoaded
  highway_class: str = ""         # mapd highwayClass ("" = unknown)
  is_forward: bool | None = None  # mapd isForward (None = unknown)


NO_V2 = MapdV2Data()


def parse(msg) -> MapdV2Data:
  """mapdOut -> MapdV2Data (pure; msg is a capnp MapdOut or a test double)."""
  try:
    if not bool(msg.tileLoaded):
      return MapdV2Data(fresh=True)
    sl = _finite_in(msg.speedLimit, MIN_LIMIT_MS, MAX_LIMIT_MS)
    nsl = _finite_in(msg.nextSpeedLimit, MIN_LIMIT_MS, MAX_LIMIT_MS)
    nd = _finite_in(msg.nextSpeedLimitDistance, 0.0, 1.0e5) if nsl else 0.0
    cv = _finite_in(msg.mapCurveSpeed, MIN_CURVE_MS, MAX_CURVE_MS)
    try:
      way_id = int(msg.wayId)
      way_selection = str(msg.waySelectionType or "")
      way_center = float(msg.distanceFromWayCenter)
      way_center = way_center if math.isfinite(way_center) else 0.0
    except Exception:
      way_id, way_selection, way_center = 0, "", 0.0   # older mapdOut without the way fields: no way tracking
    try:
      highway_class = str(getattr(msg, "highwayClass", "") or "")
      if highway_class == "unknown":
        highway_class = ""
    except Exception:
      highway_class = ""
    try:
      is_forward = bool(msg.isForward) if (way_id != 0 and hasattr(msg, "isForward")) else None
    except Exception:
      is_forward = None
    return MapdV2Data(True, sl, nsl, nd, cv, str(msg.roadName or "")[:64], way_id, way_selection, way_center, True,
                      highway_class, is_forward)
  except Exception:
    return NO_V2


def gps_fix_usable(msg) -> bool:
  """True iff a GpsLocationData message carries a usable fix for mapd v2 (same rule as gps_feed / no-GPS icon)."""
  try:
    from openpilot.system.bogpilot.gps_fix import position_usable
    return position_usable(msg.hasFix, msg.latitude, msg.longitude, msg.horizontalAccuracy, getattr(msg, "source", None))
  except Exception:
    return False


JUNCTION_ANSWER_TIMEOUT_S = 2.0   # s, publish a junction sample unchanged if the tile worker has not answered


class MapdOutReader:
  """Private, non-polling SubMaster on mapdOut + GPS services, created on first use. update() once per planner tick.

  Fail-closed on GPS: mapd v2 reads gpsLocation / gpsLocationExternal directly and can snap to nearby streets when the
  receiver has no fix or multi-kilometer accuracy. Drop mapdOut whenever no usable GPS fix arrived within GPS_FRESH_S."""

  def __init__(self, sm_factory=None, mono=time.monotonic):
    self._factory = sm_factory
    self._sm = None
    self._failed = False
    self._mono = mono
    self._gps_ok_t = None
    self._gps_pos: tuple[float, float] | None = None
    self._gps_pos_t: float | None = None
    self._last_t = None
    self._last = NO_V2
    self.data = NO_V2
    self.path = MapPathTracker()
    # Current-road-only lookahead: the same path trimmed where the current road ends at a junction. Identical to
    # self.path whenever the lookahead already follows the current road.
    self.junction_path = MapPathTracker()
    self.junction_changed = False
    self.junction_turn = 0.0      # deg, signed turn of the replaced continuation (left negative)
    self._junction_cand = (False, 0.0)
    self.junction_path.junction_changed = False
    self.junction_path.junction_turn = 0.0
    self._tiles = None            # injected TileStore (tests): synchronous in-process correction
    self._tile_worker = None      # offline tile worker process client, started on the first junction request
    self._tile_root = None        # offline tile directory for the worker (None = default)
    self._junction_wait = None    # junction sample waiting for the worker's answer
    self._junction_queued = None  # newer junction sample waiting until the worker is free

  def _make(self):
    if self._sm is None and not self._failed:
      try:
        if self._factory is not None:
          self._sm = self._factory()
        else:
          from openpilot.cereal import messaging
          self._sm = messaging.SubMaster(["mapdOut", EXT_SERVICE, *GPS_SERVICES])
      except Exception:
        self._failed = True
    return self._sm

  def update(self) -> MapdV2Data:
    sm = self._make()
    now = self._mono()
    if sm is None:
      self.data = NO_V2
      return self.data
    try:
      sm.update(0)
      any_gps_good = False
      any_gps_bad = False
      for svc in GPS_SERVICES:
        if sm.updated.get(svc):
          if sm.valid.get(svc) and gps_fix_usable(sm[svc]):
            any_gps_good = True
            try:
              lat, lon = float(sm[svc].latitude), float(sm[svc].longitude)
              if math.isfinite(lat) and math.isfinite(lon) and not (lat == 0.0 and lon == 0.0):
                self._gps_pos = (lat, lon)
                self._gps_pos_t = now
            except Exception:
              pass
          else:
            any_gps_bad = True
      if any_gps_good:
        self._gps_ok_t = now
      elif any_gps_bad:
        self._gps_ok_t = None
        self._gps_pos = None
        self._gps_pos_t = None

      gps_fresh = self._gps_ok_t is not None and 0.0 <= now - self._gps_ok_t <= GPS_FRESH_S
      if not gps_fresh:
        self._last, self._last_t = NO_V2, None
      elif sm.updated["mapdOut"]:
        if sm.valid["mapdOut"]:
          self._last, self._last_t = parse(sm["mapdOut"]), now
        else:
          self._last, self._last_t = NO_V2, None
    except Exception:
      self._gps_ok_t = None
      self._gps_pos = None
      self._gps_pos_t = None
      self._last, self._last_t = NO_V2, None
    self.data = self._last if (self._last_t is not None and 0.0 <= now - self._last_t <= FRESH_S) else NO_V2
    try:
      self._update_path(sm, now)
    except Exception:
      self.path.drop_candidate()
      self._drop_junction_candidate()
    return self.data

  def _apply_junction_result(self, pos, now, lag_s, pts, node_ids, changed: bool, turn: float, fixed,
                             driven_m: float = 0.0) -> None:
    jp = self.junction_path
    jp.gate_ok = self.path.gate_ok
    if changed:
      try:
        rebuilt = _project_path_with_ids(pos[0], pos[1], [(a, b, 0.0) for a, b in fixed])
      except Exception:
        rebuilt = None
        changed = False
        turn = 0.0
      if changed:
        if rebuilt is None:
          # the kept lookahead is too short to project: no map curve ahead
          jp.new_candidate([], now, lag_s=lag_s, node_ids=[])
        else:
          jp.new_candidate(rebuilt[0], now, lag_s=lag_s, node_ids=rebuilt[1])
    if not changed:
      jp.new_candidate(pts, now, lag_s=lag_s, node_ids=node_ids)
    if driven_m > 0.0:
      # the answer arrived after the sample: count the distance driven meanwhile, as the ticks in between would have
      jp.candidate_driven += driven_m
    self._junction_cand = (changed, turn)
    jp._pending = self._junction_cand

  def _junction_worker(self):
    if self._tile_worker is None:
      from openpilot.system.bogpilot.osm.tile_worker import TileWorkerClient
      self._tile_worker = TileWorkerClient() if self._tile_root is None else TileWorkerClient(self._tile_root)
    return self._tile_worker

  def _send_junction_sample(self, sample) -> bool:
    pos, now, lag_s, pts, node_ids, way_id, is_forward, nodes = sample
    try:
      worker = self._junction_worker()
      req_id = worker.submit(pos[0], pos[1], now, way_id, is_forward, nodes)
    except Exception:
      req_id = None
    if req_id is None:
      return False
    self._junction_wait = (req_id, sample)
    return True

  def _resolve_junction_wait(self, resp, now_apply: float) -> None:
    _req_id, sample = self._junction_wait
    self._junction_wait = None
    pos, now, lag_s, pts, node_ids = sample[:5]
    driven = 0.0
    try:
      dt = float(now_apply) - float(now)
      if dt > 0.0:
        driven = max(0.0, float(self.junction_path._last_v)) * dt
    except (TypeError, ValueError):
      driven = 0.0
    changed, turn, fixed = False, 0.0, ()
    try:
      if resp is not None and resp.get("ready") and resp.get("changed"):
        changed, turn, fixed = True, float(resp.get("turn", 0.0)), resp.get("fixed", [])
    except Exception:
      changed, turn, fixed = False, 0.0, ()
    self._apply_junction_result(pos, now, lag_s, pts, node_ids, changed, turn, fixed, driven)

  def _poll_junction_worker(self) -> None:
    """Take the worker's answers without blocking. Called once per reader update (20 Hz)."""
    worker = self._tile_worker
    if worker is None:
      return
    try:
      answers = dict(worker.poll())
    except Exception:
      answers = {}
    now_apply = self._mono()
    if self._junction_wait is not None:
      req_id = self._junction_wait[0]
      if req_id in answers:
        self._resolve_junction_wait(answers[req_id], now_apply)
      elif not worker.alive() and worker.in_flight is None:
        # the worker died and the loss was already reported, or it never started: behave as with no tiles
        self._resolve_junction_wait(None, now_apply)
      elif now_apply - self._junction_wait[1][1] > JUNCTION_ANSWER_TIMEOUT_S:
        self._resolve_junction_wait(None, now_apply)
    if self._junction_wait is None and self._junction_queued is not None:
      sample = self._junction_queued
      self._junction_queued = None
      if not self._send_junction_sample(sample):
        pos, now, lag_s, pts, node_ids = sample[:5]
        self._apply_junction_result(pos, now, lag_s, pts, node_ids, False, 0.0, ())

  def _update_junction_path(self, sm, d, gps_pos, now, lag_s, pts, node_ids) -> None:
    """Mirror the new path sample into junction_path, trimmed to the current road when the offline tiles allow it.

    With an injected TileStore (tests) the correction runs here, in process. Otherwise the offline tiles live in the
    tile worker process: the sample is sent there without blocking, and the junction candidate is published when the
    answer arrives (normally within one 20 Hz tick). Until the tiles are loaded, or if the worker is unavailable, the
    sample is published unchanged, exactly as with no tiles."""
    jp = self.junction_path
    jp.gate_ok = self.path.gate_ok
    if self._tiles is None and self._tile_worker is None and self._junction_wait is None:
      use_worker = True
    else:
      use_worker = self._tiles is None
    if use_worker:
      sample = None
      try:
        if d.way_id and d.is_forward is not None:
          ext = sm[EXT_SERVICE]
          pos = gps_pos
          if pos is None:
            pos = (float(ext.position.latitude), float(ext.position.longitude))
          nodes = [(float(p.latitude), float(p.longitude)) for p in ext.path]
          sample = (pos, now, lag_s, pts, node_ids, int(d.way_id), bool(d.is_forward), nodes)
      except Exception:
        sample = None
      if sample is None:
        self._junction_wait = None
        self._junction_queued = None
        self._apply_junction_result((0.0, 0.0), now, lag_s, pts, node_ids, False, 0.0, ())
        return
      if self._junction_wait is not None:
        self._junction_queued = sample
        return
      if not self._send_junction_sample(sample):
        pos = sample[0]
        self._apply_junction_result(pos, now, lag_s, pts, node_ids, False, 0.0, ())
      return

    changed, turn = False, 0.0
    try:
      if d.way_id and d.is_forward is not None:
        if self._tiles is None:
          from openpilot.system.bogpilot.osm.junction_next_way import TileStore
          self._tiles = TileStore()
        ext = sm[EXT_SERVICE]
        pos = gps_pos
        if pos is None:
          pos = (float(ext.position.latitude), float(ext.position.longitude))
        graph = self._tiles.graph_for(pos[0], pos[1], now)
        if graph is not None:
          from openpilot.system.bogpilot.osm.junction_next_way import correct_path
          nodes = [(p.latitude, p.longitude, p.curvature) for p in ext.path]
          fixed, changes = correct_path(graph, [(a, b) for a, b, _k in nodes], d.way_id, d.is_forward)
          if changes:
            rebuilt = _project_path_with_ids(pos[0], pos[1], [(a, b, 0.0) for a, b in fixed])
            changed = True
            turn = float(changes[0][4])
            if rebuilt is None:
              # the kept lookahead is too short to project: no map curve ahead
              jp.new_candidate([], now, lag_s=lag_s, node_ids=[])
            else:
              jp.new_candidate(rebuilt[0], now, lag_s=lag_s, node_ids=rebuilt[1])
    except Exception:
      changed = False
    if not changed:
      jp.new_candidate(pts, now, lag_s=lag_s, node_ids=node_ids)
    self._junction_cand = (changed, turn)
    jp._pending = self._junction_cand

  def _drop_junction_candidate(self) -> None:
    self._junction_wait = None
    self._junction_queued = None
    self.junction_path.gate_ok = self.path.gate_ok
    self.junction_path.drop_candidate()
    self._junction_cand = (False, 0.0)
    self.junction_path._pending = self._junction_cand

  def _update_path(self, sm, now) -> None:
    """Take a new mapdExtendedOut sample (1 Hz) when mapdOut is fresh, its tile is loaded and GPS is fresh."""
    self._poll_junction_worker()
    d = self.data
    if not (d.fresh and d.tile_loaded):
      self.path.gate_ok = False
      self.junction_path.gate_ok = False
      return
    self.path.gate_ok = True
    bad_way = (d.way_selection == "fail"
               or (d.way_id == 0 and d.way_selection != "")
               or d.way_center_distance > MAX_WAY_OFFSET_M)
    if bad_way:
      self.path.drop_candidate()
      self._drop_junction_candidate()
      return
    if sm is None or not sm.updated.get(EXT_SERVICE):
      return
    if not sm.valid.get(EXT_SERVICE):
      self.path.drop_candidate()
      self._drop_junction_candidate()
      return
    gps_pos = None
    lag_s = 0.0
    if self._gps_pos is not None and self._gps_pos_t is not None:
      age = now - self._gps_pos_t
      if 0.0 <= age <= GPS_FRESH_S:
        gps_pos = self._gps_pos
        lag_s = min(age, MAX_GPS_AGE_S) + GPS_FIX_LAG_S
    extracted = extract_path_ahead_with_ids(sm[EXT_SERVICE], pos_override=gps_pos)
    if extracted is None:
      self.path.drop_candidate()
      self._drop_junction_candidate()
      return
    pts, node_ids = extracted
    self.path.new_candidate(pts, now, lag_s=lag_s, node_ids=node_ids)
    self._update_junction_path(sm, d, gps_pos, now, lag_s, pts, node_ids)


_SHARED: dict = {}


def shared_reader() -> MapdOutReader:
  """One reader per process (plannerd: the Speed Limit Controller and Curve Speed Control share it)."""
  r = _SHARED.get(os.getpid())
  if r is None:
    r = _SHARED[os.getpid()] = MapdOutReader()
  return r


class SharedTick:
  """Calls reader.update() at most once per `period` so two consumers in one planner tick read the same sample."""

  def __init__(self, reader: MapdOutReader | None = None, mono=time.monotonic, period: float = 0.02):
    self.reader = reader
    self._mono, self._period, self._t = mono, period, None

  def get(self) -> MapdV2Data:
    r = self.reader or shared_reader()
    now = self._mono()
    if self._t is None or now - self._t >= self._period:
      self._t = now
      return r.update()
    return r.data



def _enu(lat, lon, lat0, lon0):
  k = math.pi / 180.0 * EARTH_RADIUS_M
  return (lon - lon0) * math.cos(math.radians(lat0)) * k, (lat - lat0) * k


def _signed_angle(v1: tuple[float, float], v2: tuple[float, float]) -> float:
  m1 = math.hypot(v1[0], v1[1])
  m2 = math.hypot(v2[0], v2[1])
  if m1 <= 1e-6 or m2 <= 1e-6:
    return 0.0
  return math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1])


def _point_at_arc_back(xy: list[tuple[float, float]], segs: list[float], j: int, dist: float) -> tuple[tuple[float, float], float]:
  """Interpolate a point at exact arc-length dist backward from vertex j along polyline xy."""
  ib = j
  rem = dist
  while ib > 0 and rem > segs[ib - 1]:
    rem -= segs[ib - 1]
    ib -= 1
  if ib == 0:
    return xy[0], dist - rem
  seg_len = segs[ib - 1]
  frac = rem / seg_len if seg_len > 1e-9 else 0.0
  x1, y1 = xy[ib]
  x0, y0 = xy[ib - 1]
  return (x1 + (x0 - x1) * frac, y1 + (y0 - y1) * frac), dist


def _point_at_arc_fwd(xy: list[tuple[float, float]], segs: list[float], j: int, dist: float) -> tuple[tuple[float, float], float]:
  """Interpolate a point at exact arc-length dist forward from vertex j along polyline xy."""
  n = len(xy)
  ifw = j
  rem = dist
  while ifw < n - 1 and rem > segs[ifw]:
    rem -= segs[ifw]
    ifw += 1
  if ifw == n - 1:
    return xy[-1], dist - rem
  seg_len = segs[ifw]
  frac = rem / seg_len if seg_len > 1e-9 else 0.0
  x0, y0 = xy[ifw]
  x1, y1 = xy[ifw + 1]
  return (x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac), dist


def _polyline_curvatures(xy: list[tuple[float, float]]) -> list[float]:
  """Local 3-point Menger curvature (1/m, signed) on an ENU polyline without long-straight arc-length dilution.

  Interpolates endpoints at exact POLYLINE_MIN_CHORD_M of arc length on each side of each interior vertex so a long
  straight OSM segment adjacent to a curve cannot overshoot the window and dilute the curve curvature, while still
  ignoring closely-spaced micro-nodes and capping curvature by the net heading change across the window so isolated
  lateral digitization jogs on straight roads cannot spike.

  Sign is the daily roadCurvature convention the curve icon reads (cluster_layout: left = roadCurvature < 0): a left turn
  (counter-clockwise heading change, positive _signed_angle in ENU) is negative, a right turn positive."""
  n = len(xy)
  ks = [0.0] * n
  if n < 3:
    return ks
  segs = [math.hypot(xy[i + 1][0] - xy[i][0], xy[i + 1][1] - xy[i][1]) for i in range(n - 1)]
  d_min = POLYLINE_MIN_CHORD_M
  d_half = d_min * 0.5
  d_guard = POLYLINE_HEADING_GUARD_MAX_M
  for j in range(1, n - 1):
    ib, sb = j, 0.0
    while ib > 0 and sb < d_min:
      ib -= 1
      sb += segs[ib]
    ifw, sf = j, 0.0
    while ifw < n - 1 and sf < d_min:
      sf += segs[ifw]
      ifw += 1
    if sb < d_min or sf < d_min:
      continue
    # When BOTH adjacent segments overshoot d_guard (sparse-node polyline such as a highway), keep the
    # actual OSM vertices instead of shrinking both legs to d_min (which inflates small 3-5 deg polygon
    # vertices by 5x-10x into phantom low-speed curves). Only interpolate a long straight when the other
    # side has dense curve nodes (<= d_guard).
    v1x, v1y = xy[j][0] - xy[ib][0], xy[j][1] - xy[ib][1]
    v2x, v2y = xy[ifw][0] - xy[j][0], xy[ifw][1] - xy[j][1]
    th_raw = abs(math.atan2(v1x * v2y - v1y * v2x, v1x * v2x + v1y * v2y))
    # Measure effective straight run past collinear interior nodes (driveways, way splits) so a collinear node
    # <= d_guard from a coarse-polygon vertex does not make that side look like a dense curve and clamp the
    # opposite long straight to d_min. Only treat a side as sparse when no real curve vertex lies inside (ib, ifw).
    def _is_collinear(idx: int) -> bool:
      if idx <= 0 or idx >= n - 1:
        return False
      return abs(_signed_angle((xy[idx][0] - xy[idx - 1][0], xy[idx][1] - xy[idx - 1][1]),
                               (xy[idx + 1][0] - xy[idx][0], xy[idx + 1][1] - xy[idx][1]))) < POLYLINE_COLLINEAR_TURN_RAD
    single_bend = sum(not _is_collinear(k) for k in range(ib + 1, ifw)) <= 1
    sb_straight, kb = sb, ib
    while kb > 0 and sb_straight <= d_guard and _is_collinear(kb):
      kb -= 1
      sb_straight += segs[kb]
    sf_straight, kf = sf, ifw
    while kf < n - 1 and sf_straight <= d_guard and _is_collinear(kf):
      sf_straight += segs[kf]
      kf += 1
    both_sparse = (single_bend and sb_straight > d_guard and sf_straight > d_guard and th_raw < POLYLINE_SPARSE_CORNER_RAD)
    if sb > d_guard and not both_sparse:
      (p1x, p1y), sb_eff = _point_at_arc_back(xy, segs, j, d_min)
    else:
      p1x, p1y, sb_eff = xy[ib][0], xy[ib][1], sb
    p2x, p2y = xy[j]
    if sf > d_guard and not both_sparse:
      (p3x, p3y), sf_eff = _point_at_arc_fwd(xy, segs, j, d_min)
    else:
      p3x, p3y, sf_eff = xy[ifw][0], xy[ifw][1], sf
    v_a = (p2x - p1x, p2y - p1y)
    v_b = (p3x - p2x, p3y - p2y)
    a = math.hypot(v_a[0], v_a[1])
    b = math.hypot(v_b[0], v_b[1])
    c = math.hypot(p3x - p1x, p3y - p1y)
    denom = a * b * c
    if c < d_half or denom <= 1e-6:
      continue
    area2 = abs(v_a[0] * (p3y - p1y) - v_a[1] * (p3x - p1x))
    k_m = 2.0 * area2 / denom
    th_local = _signed_angle(v_a, v_b)
    has_in = (sb > d_guard and not both_sparse) or (ib > 0)
    has_out = (sf > d_guard and not both_sparse) or (ifw < n - 1)
    if has_in and has_out:
      if sb > d_guard and not both_sparse:
        v_in = v_a
      else:
        ib0, sb0 = ib, 0.0
        while ib0 > 0 and sb0 < d_half:
          ib0 -= 1
          sb0 += segs[ib0]
        v_in = (p1x - xy[ib0][0], p1y - xy[ib0][1])
      if sf > d_guard and not both_sparse:
        v_out = v_b
      else:
        ifw1, sf1 = ifw, 0.0
        while ifw1 < n - 1 and sf1 < d_half:
          sf1 += segs[ifw1]
          ifw1 += 1
        v_out = (xy[ifw1][0] - p3x, xy[ifw1][1] - p3y)
      th_net = _signed_angle(v_in, v_out)
      if th_local * th_net <= 0.0:
        k_m = 0.0
      else:
        k_m = min(k_m, 2.0 * abs(th_net) / c)
    if math.isfinite(k_m) and k_m > 0.0:
      # left turn (counter-clockwise, th_local > 0) is negative, the daily roadCurvature convention
      ks[j] = -k_m if th_local > 0.0 else k_m
  # Suppress isolated opposite-sign dipole pairs whose net heading change is near zero (< 0.06 rad ~ 3.4 deg).
  i = 1
  while i < n - 2:
    if ks[i] * ks[i + 1] < 0.0:
      left_same = (i > 1 and ks[i - 1] * ks[i] > 0.0)
      right_same = (i + 2 < n - 1 and ks[i + 2] * ks[i + 1] > 0.0)
      if not left_same and not right_same:
        v_before = (xy[i][0] - xy[i - 1][0], xy[i][1] - xy[i - 1][1])
        v_after = (xy[i + 2][0] - xy[i + 1][0], xy[i + 2][1] - xy[i + 1][1])
        if abs(_signed_angle(v_before, v_after)) < 0.06:
          ks[i] = 0.0
          ks[i + 1] = 0.0
          i += 2
          continue
    i += 1
  # Isolated lateral-offset node: the vertex turns by >= 6 deg, the next vertex turns back by >= 6 deg,
  # the road heading after the pair is within 3.4 deg of the heading before it, and neither neighbour
  # continues the turn. Both curvatures of the pair are dropped. Real corners keep their heading change.
  turn = [0.0] * n
  for j in range(1, n - 1):
    turn[j] = _signed_angle((xy[j][0] - xy[j - 1][0], xy[j][1] - xy[j - 1][1]),
                            (xy[j + 1][0] - xy[j][0], xy[j + 1][1] - xy[j][1]))
  min_turn = math.radians(6.0)
  i = 1
  while i < n - 2:
    t1, t2 = turn[i], turn[i + 1]
    if abs(t1) >= min_turn and abs(t2) >= min_turn and t1 * t2 < 0.0 and abs(t1 + t2) < 0.06:
      before_same = i > 1 and turn[i - 1] * t1 > 0.0 and abs(turn[i - 1]) >= min_turn
      after_same = i + 2 < n - 1 and turn[i + 2] * t2 > 0.0 and abs(turn[i + 2]) >= min_turn
      if not before_same and not after_same:
        ks[i] = 0.0
        ks[i + 1] = 0.0
        i += 2
        continue
    i += 1
  return ks


def _project_path_with_ids(
  lat0: float, lon0: float, nodes
) -> tuple[list[tuple[float, float]], list[tuple[int, int]]] | None:
  """Internal projection returning ([(s, signed curvature)], [(lat_e6, lon_e6)]) for shared-node matching."""
  try:
    lat0 = float(lat0)
    lon0 = float(lon0)
  except (TypeError, ValueError):
    return None
  if not (math.isfinite(lat0) and math.isfinite(lon0)) or (lat0 == 0.0 and lon0 == 0.0):
    return None
  pts = []
  ids = []
  try:
    for n in nodes:
      lat, lon, k = float(n[0]), float(n[1]), float(n[2])
      if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
      pts.append((_enu(lat, lon, lat0, lon0), abs(k) if math.isfinite(k) else 0.0))
      ids.append((round(lat * 1e6), round(lon * 1e6)))
  except (TypeError, ValueError, IndexError):
    return None
  if len(pts) < 2:
    return None
  best = None
  for i in range(len(pts) - 1):
    (ax, ay), _ = pts[i]
    (bx, by), _ = pts[i + 1]
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 <= 0.0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
    d = math.hypot(ax + t * dx, ay + t * dy)
    if best is None or d < best[0]:
      best = (d, i, t)
  d_perp, i, t = best
  if d_perp > MAX_PATH_OFFSET_M:
    return None
  # local ENU polyline curvature avoids mapd's long-straight arc-length dilution; keep max with mapd's value
  k_local = _polyline_curvatures([xy for xy, _ in pts])
  # arc length from the projected point forward
  (ax, ay), _ = pts[i]
  (bx, by), _ = pts[i + 1]
  s = (1.0 - t) * math.hypot(bx - ax, by - ay)   # projected point -> node i+1
  out = []
  out_ids = []
  j = i + 1
  while j < len(pts):
    if s > MAP_HORIZON_M:
      break
    # magnitude: the larger of mapd's own curvature and the local polyline curvature; sign: the local polyline turn
    # direction (mapd's curvature is unsigned). No local direction (straight / guarded node): positive.
    k_eff = max(pts[j][1], abs(k_local[j]))
    if k_local[j] < 0.0:
      k_eff = -k_eff
    if s > 0.0 and abs(k_eff) > MIN_PATH_CURVATURE:
      out.append((s, k_eff))
      out_ids.append(ids[j])
    if j + 1 < len(pts):
      (x0, y0), _ = pts[j]
      (x1, y1), _ = pts[j + 1]
      s += math.hypot(x1 - x0, y1 - y0)
    j += 1
  return out, out_ids


def project_path(lat0: float, lon0: float, nodes) -> list[tuple[float, float]] | None:
  """nodes: iterable of (lat, lon, curvature). Returns [(s, signed curvature)] for nodes ahead of ego within
  MAP_HORIZON_M, s measured along the path from the projection of ego onto it. None = unusable path.

  mapdExtendedOut.path[0] is the start of the current OSM way, often far behind ego, so ego (the origin of the local
  tangent plane at out.position) is projected onto the polyline first."""
  res = _project_path_with_ids(lat0, lon0, nodes)
  return None if res is None else res[0]


def extract_path_ahead_with_ids(
  ext, pos_override: tuple[float, float] | None = None
) -> tuple[list[tuple[float, float]], list[tuple[int, int]]] | None:
  """mapdExtendedOut -> ([(s, signed curvature)], [(lat_e6, lon_e6)]) ahead of ego, or None when unusable."""
  try:
    if pos_override is not None:
      lat0, lon0 = pos_override
    else:
      pos = ext.position
      lat0, lon0 = pos.latitude, pos.longitude
    nodes = [(p.latitude, p.longitude, p.curvature) for p in ext.path]
  except Exception:
    return None
  return _project_path_with_ids(lat0, lon0, nodes)


def extract_path_ahead(ext, pos_override: tuple[float, float] | None = None) -> list[tuple[float, float]] | None:
  """mapdExtendedOut -> [(s, signed curvature)] ahead of ego, or None when unusable (left turn negative)."""
  res = extract_path_ahead_with_ids(ext, pos_override=pos_override)
  return None if res is None else res[0]


class MapPathTracker:
  """Latest usable map path candidate and the accepted path, counted down with wheel speed (v_ego * dt) at 20 Hz.

  When a new path is accepted on the same road (matching shared OSM node identities), any small along-road difference
  between the new GPS projection and the wheel-speed dead-reckoned position is eased in with a first-order complementary
  filter (time constant MAP_POS_FILTER_TAU_S) rather than snapping. Large jumps (> MAP_POS_SNAP_M), road changes, or
  initial acquisitions snap immediately."""

  def __init__(self):
    self.gate_ok = False
    self.candidate = None        # latest extracted [(s, k)] (None = unusable / none)
    self.candidate_ids: list[tuple[int, int]] | None = None
    self.candidate_seq = 0       # increments on every new mapdExtendedOut sample
    self.candidate_t = None      # monotonic time of the latest sample
    self.points: list[tuple[float, float]] = []
    self.point_ids: list[tuple[int, int]] | None = None
    self.s_driven = 0.0
    self.s_offset = 0.0          # m: remaining complementary-filter along-road correction (decays toward 0)
    self.accepted_lag_s = 0.0
    self.accepted_t = None
    self.have = False
    self.candidate_driven = 0.0  # m driven since the latest candidate arrived (held candidates are adopted later)
    self.candidate_lag_s = 0.0   # s of GPS age + receiver lag to advance once on first ahead() call
    self._last_v = 0.0

  def new_candidate(self, pts, now, lag_s: float = 0.0, node_ids=None) -> None:
    self.candidate = pts
    self.candidate_ids = list(node_ids) if node_ids is not None else None
    self.candidate_seq += 1
    self.candidate_t = now
    self.candidate_driven = 0.0
    try:
      lag = float(lag_s)
    except (TypeError, ValueError):
      lag = 0.0
    self.candidate_lag_s = lag if math.isfinite(lag) and lag > 0.0 else 0.0

  def drop_candidate(self) -> None:
    self.candidate = None
    self.candidate_ids = None
    self.candidate_seq += 1
    self.candidate_t = None
    self.candidate_lag_s = 0.0

  def _along_road_residual(self) -> float | None:
    """Median (d_old - d_new) across shared map nodes ahead, or None if no shared nodes match."""
    if (not self.have or not self.points or self.point_ids is None
        or self.candidate is None or self.candidate_ids is None
        or len(self.points) != len(self.point_ids)
        or len(self.candidate) != len(self.candidate_ids)):
      return None
    old_lag_m = self._last_v * self.accepted_lag_s
    new_lag_m = self._last_v * self.candidate_lag_s
    old_d: dict[tuple[int, int], float] = {}
    for (s_old, _), nid in zip(self.points, self.point_ids):
      d = s_old - self.s_driven - old_lag_m + self.s_offset
      if d > 0.0 and nid not in old_d:
        old_d[nid] = d
    if not old_d:
      return None
    deltas: list[float] = []
    for (s_new, _), nid in zip(self.candidate, self.candidate_ids):
      d_prev = old_d.get(nid)
      if d_prev is None:
        continue
      d_new = s_new - self.candidate_driven - new_lag_m
      if d_new > 0.0:
        deltas.append(d_prev - d_new)
    if not deltas:
      return None
    deltas.sort()
    n = len(deltas)
    return deltas[n // 2] if n % 2 else 0.5 * (deltas[n // 2 - 1] + deltas[n // 2])

  def accept(self, now, same_road: bool = True) -> None:
    if self.candidate is None:
      self.clear()
      return
    new_offset = 0.0
    if same_road:
      residual = self._along_road_residual()
      if residual is not None and abs(residual) <= MAP_POS_SNAP_M:
        new_offset = residual
    self.points = list(self.candidate)
    self.point_ids = list(self.candidate_ids) if self.candidate_ids is not None else None
    self.s_driven = self.candidate_driven
    self.s_offset = new_offset
    self.accepted_lag_s = self.candidate_lag_s
    self.accepted_t = self.candidate_t if self.candidate_t is not None else now
    self.have = True

  def clear(self) -> None:
    self.points = []
    self.point_ids = None
    self.s_driven = 0.0
    self.s_offset = 0.0
    self.accepted_lag_s = 0.0
    self.accepted_t = None
    self.have = False

  def ahead(self, v_ego: float, dt: float, now: float) -> list[tuple[float, float]]:
    """Advance the accepted path by the distance driven this tick and return [(d, k)] with d > 0."""
    try:
      v = max(float(v_ego), 0.0)
      step = max(float(dt), 0.0)
    except (TypeError, ValueError):
      v, step = 0.0, 0.0
    if not (math.isfinite(v) and math.isfinite(step)):
      v, step = 0.0, 0.0
    self._last_v = v
    if self.candidate_lag_s > 0.0:
      self.candidate_driven += v * self.candidate_lag_s
      self.candidate_lag_s = 0.0
    self.candidate_driven += v * step
    if not self.have:
      return []
    if not self.gate_ok or self.accepted_t is None or not (0.0 <= now - self.accepted_t <= EXT_FRESH_S):
      self.clear()
      return []
    if self.accepted_lag_s > 0.0:
      self.s_driven += v * self.accepted_lag_s
      self.accepted_lag_s = 0.0
    self.s_driven += v * step
    if self.s_offset != 0.0 and step > 0.0:
      self.s_offset *= math.exp(-step / MAP_POS_FILTER_TAU_S)
      if abs(self.s_offset) < 1e-3:
        self.s_offset = 0.0
    shift = self.s_driven - self.s_offset
    return [(s - shift, k) for s, k in self.points if s - shift > 0.0]
