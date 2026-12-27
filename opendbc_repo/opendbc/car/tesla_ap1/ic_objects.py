"""AP1 cluster objects (0x309 DAS_object) drawn by openpilot. Display only.

Test branch bogpilot-IC-discovery. Builds the dashboard object frames from
openpilot's own detections instead of passing the car camera's copy through:
  - vehicles: radarState leadOne/leadTwo plus adjacent left/right leads
  - camera detector (yolod): pedestrians, bicycles and motorcycles, which
    openpilot's driving model does not classify
Nothing here feeds planning, radard, longitudinal or lateral control.

Toggle: file /data/params_bogpilot/ICObjects. On this test branch a missing
file means ON; 0/false/off turns it off. Off, stale inputs (no fresh
radarState for STALE_S) or any exception: nothing is sent, and the panda
forwards the car camera's own 0x309 again after its 100 ms substitution
timeout.

Frame layout (BO_ 777 DAS_object, written down from the earlier parked IC
discovery test on this project; signal bit positions are little-endian):
  mux 0|3 (0 lead, 1 left, 2 right, 3 cut-in, 5 headings)
  object 1: Type 3|3, Relevant 7|1, Dx 8|8 x0.5 m, VxRel 16|4 x4 -30 m/s,
            Dy 20|7 x0.35 -22.05 m (+ right), Id 27|7
  object 2 (not in cut-in): Type 34|3, Relevant 38|1, Dx 39|8, VxRel 47|4,
            Dy 51|7, Id 58|6
  types: 0 none, 1 truck, 2 car, 3 motorcycle, 4 bicycle, 5 pedestrian
Checked on the AP1 cluster (parked type-cycling video): 1 truck, 2 car,
3 motorcycle and 5 pedestrian have their own icons; 0, 4 and 6 all draw a car.
So only 1, 2, 3 and 5 are ever sent for a real object, a detected bicycle is
sent as 3 (motorcycle, the other two-wheeler icon), and an empty slot is always
the "no object" value (Dx raw 255, VxRel 15, Id 127; object 2 Id 0), never
type 0 with a real distance. The panda checks the same rule.
No counter and no checksum. Stock rate is about 33 Hz, one mux per frame.

Mux 4 ROAD_SIGN (parked test only, bogpilot-IC-discovery). Layout from the
Tesla DBCs (zim Model 3 BO_ 777, zim Model S BO_ 1027, Model3CAN, Tinkla
tesla_can_pre1916 and tesla_preap all agree; little-endian bit positions):
  DAS_objectId 0|3 = 4, DAS_roadSignColor 3|3, DAS_roadSignId 6|8,
  DAS_roadSignStopLineDist 14|10 x0.2 -20 m, DAS_roadSignControlActive 24|1,
  DAS_roadSignSource 25|2, DAS_roadSignArrow 27|3, DAS_roadSignOrientation 30|2;
  bits 32-63 unused (sent as 0).
  Color 0 NONE, 1 RED, 2 YELLOW, 3 GREEN, 4 RED_YELLOW. Id 0 STOP_SIGN,
  1 TRAFFIC_LIGHT, 255 SNA (no sign). StopLineDist 1023 SNA. Source 0 NONE,
  1 NAV, 2 VISION. Arrow 0 CIRCLE, 1 LEFT, 2 RIGHT, 3 STRAIGHT, 4 UNKNOWN.
  Orientation 0 UNKNOWN, 1 VERTICAL_3_LIGHT, 2 HORIZONTAL_3_LIGHT.
Test switch: file /data/params_bogpilot/ICSignTest. Missing file or anything
other than 1/true/on means OFF. On, and only while the car is in Park and
standing still, the normal object frames are replaced by mux 4 frames that step
through SIGN_TEST_STEPS (SIGN_STEP_S each, looping). Each step is logged with a
timestamp to /data/params_bogpilot/ICSignTest.log. Out of Park, moving, file
removed or unreadable: normal object frames again. The panda accepts mux 4 only
in Park, standing still, with a fresh gear frame.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DAS_OBJECT = 0x309
IC_OBJECTS_BUS = 0

TYPE_NONE, TYPE_TRUCK, TYPE_CAR, TYPE_MOTORCYCLE, TYPE_BICYCLE, TYPE_PEDESTRIAN = range(6)
# Detector classes openpilot's model does not draw on its own.
DETECTOR_ONLY_TYPES = (TYPE_MOTORCYCLE, TYPE_BICYCLE, TYPE_PEDESTRIAN)
# Types the AP1 cluster draws with their own icon. 0, 4 and 6 all draw a car.
DRAWN_TYPES = (TYPE_TRUCK, TYPE_CAR, TYPE_MOTORCYCLE, TYPE_PEDESTRIAN)

MUX_LEAD, MUX_LEFT, MUX_RIGHT, MUX_CUTIN, MUX_HEADINGS = 0, 1, 2, 3, 5
MUX_ORDER = (MUX_LEAD, MUX_LEFT, MUX_RIGHT, MUX_CUTIN, MUX_HEADINGS)
SEND_EVERY_N_FRAMES = 3   # 100 Hz control loop -> about 33 Hz, the stock rate
STALE_S = 0.3             # radarState is 20 Hz; 6 missed messages = stale
DET_STALE_S = 0.5         # detector runs at 5-10 Hz
LANE_HALF_M = 1.8         # |Dy| under this: own lane
SIDE_MAX_M = 5.4          # one lane over on each side
DX_MAX_M = 127.0          # largest drawable Dx (raw 254; 255 = no object)
ID_MAX = 63               # object 2 Id is 6 bits, so keep every id within it

ICOBJECTS_PATH = Path("/data/params_bogpilot/ICObjects")
_icobjects_path = ICOBJECTS_PATH

MUX_SIGN = 4
ICSIGNTEST_PATH = Path("/data/params_bogpilot/ICSignTest")
ICSIGNTEST_LOG_PATH = Path("/data/params_bogpilot/ICSignTest.log")
_icsigntest_path = ICSIGNTEST_PATH
_icsigntest_log_path = ICSIGNTEST_LOG_PATH
SIGN_STEP_S = 2.5         # seconds per road-sign step, easy to film
SIGN_PARK_MAX_SPEED_MS = 0.1


@dataclass(frozen=True)
class Field:
  start: int
  size: int
  factor: float
  offset: float


MUX_FIELD = Field(0, 3, 1, 0)
OBJ1 = {"Type": Field(3, 3, 1, 0), "Relevant": Field(7, 1, 1, 0), "Dx": Field(8, 8, 0.5, 0),
        "VxRel": Field(16, 4, 4, -30), "Dy": Field(20, 7, 0.35, -22.05), "Id": Field(27, 7, 1, 0)}
OBJ2 = {"Type": Field(34, 3, 1, 0), "Relevant": Field(38, 1, 1, 0), "Dx": Field(39, 8, 0.5, 0),
        "VxRel": Field(47, 4, 4, -30), "Dy": Field(51, 7, 0.35, -22.05), "Id": Field(58, 6, 1, 0)}
HEADING_STARTS = (8, 16, 24, 32, 40, 48, 56)

SIGN = {"Color": Field(3, 3, 1, 0), "Id": Field(6, 8, 1, 0), "StopLineDist": Field(14, 10, 0.2, -20),
        "ControlActive": Field(24, 1, 1, 0), "Source": Field(25, 2, 1, 0), "Arrow": Field(27, 3, 1, 0),
        "Orientation": Field(30, 2, 1, 0)}
SIGN_COLOR_NAMES = ("NONE", "RED", "YELLOW", "GREEN", "RED_YELLOW")
SIGN_ID_STOP, SIGN_ID_TRAFFIC_LIGHT, SIGN_ID_SNA = 0, 1, 255
SIGN_ID_NAMES = {0: "STOP_SIGN", 1: "TRAFFIC_LIGHT", 255: "SNA"}
SIGN_SOURCE_NAMES = ("NONE", "NAV", "VISION")
SIGN_ARROW_NAMES = ("CIRCLE", "LEFT", "RIGHT", "STRAIGHT", "UNKNOWN")
SIGN_ORIENTATION_NAMES = ("UNKNOWN", "VERTICAL_3_LIGHT", "HORIZONTAL_3_LIGHT")
SIGN_DIST_SNA = 1023
# The "no sign" frame (build_sign_frame() defaults): Id SNA, stop line distance SNA, everything else 0.
HEADING_ZERO_RAW = 128
EMPTY1 = {"Type": 0, "Relevant": 0, "Dx": 255, "VxRel": 15, "Dy": 0, "Id": 127}
EMPTY2 = {"Type": 0, "Relevant": 0, "Dx": 255, "VxRel": 15, "Dy": 0, "Id": 0}


@dataclass
class IcObject:
  key: str            # stable source key, e.g. "radar:12" or "det:7"
  das_type: int
  dx_m: float         # forward distance
  dy_right_m: float   # lateral, + right (DAS convention)
  vx_rel_ms: float = 0.0


def to_raw(f: Field, value: float) -> int:
  raw = int(round((float(value) - f.offset) / f.factor))
  return max(0, min(raw, (1 << f.size) - 1))


def from_raw(f: Field, raw: int) -> float:
  return raw * f.factor + f.offset


def _put(word: int, f: Field, raw: int) -> int:
  mask = ((1 << f.size) - 1) << f.start
  return (word & ~mask) | ((int(raw) << f.start) & mask)


def _get(word: int, f: Field) -> int:
  return (word >> f.start) & ((1 << f.size) - 1)


def display_type(das_type: int) -> int:
  """Type actually sent for a real object: bicycle -> motorcycle (two-wheeler icon);
  anything without its own icon (0, 6, 7) -> car, which is what the cluster draws for it."""
  t = int(das_type)
  if t == TYPE_BICYCLE:
    return TYPE_MOTORCYCLE
  return t if t in DRAWN_TYPES else TYPE_CAR


def slot_raws(obj: IcObject, obj_id: int) -> dict:
  return {"Type": display_type(obj.das_type), "Relevant": 1,
          "Dx": min(to_raw(OBJ1["Dx"], obj.dx_m), 254), "VxRel": to_raw(OBJ1["VxRel"], obj.vx_rel_ms),
          "Dy": to_raw(OBJ1["Dy"], obj.dy_right_m), "Id": int(obj_id) & ID_MAX}


def build_frame(mux: int, obj1: dict | None = None, obj2: dict | None = None) -> bytes:
  word = _put(0, MUX_FIELD, mux)
  if mux == MUX_HEADINGS:
    for s in HEADING_STARTS:
      word = _put(word, Field(s, 8, 1, 0), HEADING_ZERO_RAW)
  elif mux in (MUX_LEAD, MUX_LEFT, MUX_RIGHT, MUX_CUTIN):
    for k, f in OBJ1.items():
      word = _put(word, f, (obj1 or EMPTY1)[k])
    if mux != MUX_CUTIN:
      for k, f in OBJ2.items():
        word = _put(word, f, (obj2 or EMPTY2)[k])
  else:
    raise ValueError(f"mux {mux} not built")
  return word.to_bytes(8, "little")


def decode_frame(dat: bytes) -> dict:
  word = int.from_bytes(bytes(dat), "little")
  out = {"mux": _get(word, MUX_FIELD)}
  if out["mux"] in (MUX_LEAD, MUX_LEFT, MUX_RIGHT, MUX_CUTIN):
    out["obj1"] = {k: from_raw(f, _get(word, f)) for k, f in OBJ1.items()}
    if out["mux"] != MUX_CUTIN:
      out["obj2"] = {k: from_raw(f, _get(word, f)) for k, f in OBJ2.items()}
  elif out["mux"] == MUX_SIGN:
    out["sign"] = {k: (_get(word, f) if k in ("Color", "Id", "ControlActive", "Source", "Arrow", "Orientation")
                      else from_raw(f, _get(word, f))) for k, f in SIGN.items()}
    out["sign_dist_raw"] = _get(word, SIGN["StopLineDist"])
  return out


def ic_objects_enabled(stored: str | bytes | None = None) -> bool:
  """Missing file = ON on this test branch. 0/false/off = off."""
  if stored is None:
    try:
      if not _icobjects_path.is_file():
        return True
      stored = _icobjects_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
      return False
  if isinstance(stored, bytes):
    stored = stored.decode(errors="replace")
  return stored.strip().lower() not in ("0", "false", "off")


def zone_of(dy_right_m: float) -> int | None:
  if abs(dy_right_m) < LANE_HALF_M:
    return MUX_LEAD
  if abs(dy_right_m) <= SIDE_MAX_M:
    return MUX_RIGHT if dy_right_m > 0 else MUX_LEFT
  return None


def radar_objects(radar_state) -> list[IcObject]:
  """Vehicles from radarState (leadOne/leadTwo and adjacent leads when present). yRel is + left."""
  out = []
  for name in ("leadOne", "leadTwo", "leadLeft", "leadRight"):
    lead = getattr(radar_state, name, None)
    if lead is None or not getattr(lead, "status", False):
      continue
    out.append(IcObject(f"radar:{name}:{int(getattr(lead, 'radarTrackId', -1))}", TYPE_CAR,
                        float(lead.dRel), -float(lead.yRel), float(lead.vRel)))
  return out


def detector_objects(dets) -> list[IcObject]:
  """Detector boxes for classes the driving model does not classify. dets: iterable with
  trackId, dasType, dRel, yRel (+ left), vRel."""
  out = []
  for d in dets or ():
    if int(d.dasType) not in DETECTOR_ONLY_TYPES:
      continue
    out.append(IcObject(f"det:{int(d.trackId)}", display_type(d.dasType), float(d.dRel), -float(d.yRel), float(getattr(d, "vRel", 0.0))))
  return out


def merge(vehicles: list[IcObject], others: list[IcObject], same_m: float = 2.0) -> list[IcObject]:
  """Vehicles first. A detector pedestrian/bike within same_m of a radar vehicle relabels it
  (the radar point is a person/bike, not a car); otherwise it is added on its own."""
  merged = list(vehicles)
  for o in others:
    hit = next((v for v in merged if v.key.startswith("radar:") and abs(v.dx_m - o.dx_m) < same_m
                and abs(v.dy_right_m - o.dy_right_m) < same_m), None)
    if hit is not None:
      hit.das_type = o.das_type
    else:
      merged.append(o)
  return merged


def assign_slots(objs: list[IcObject]) -> dict[int, list[IcObject]]:
  """Two nearest per zone (lead, left, right), within the drawable range."""
  zones: dict[int, list[IcObject]] = {MUX_LEAD: [], MUX_LEFT: [], MUX_RIGHT: []}
  for o in objs:
    z = zone_of(o.dy_right_m)
    if z is not None and 0.0 < o.dx_m <= DX_MAX_M:
      zones[z].append(o)
  return {z: sorted(v, key=lambda o: o.dx_m)[:2] for z, v in zones.items()}


class StableIds:
  """Keeps the same cluster id for the same source key so icons do not flicker."""

  def __init__(self):
    self.ids: dict[str, int] = {}
    self.next_id = 1

  def get(self, key: str) -> int:
    if key not in self.ids:
      used = set(self.ids.values())
      while self.next_id in used or self.next_id == 0:
        self.next_id = self.next_id % ID_MAX + 1
      self.ids[key] = self.next_id
      self.next_id = self.next_id % ID_MAX + 1
    return self.ids[key]

  def keep_only(self, keys):
    self.ids = {k: v for k, v in self.ids.items() if k in keys}


class IcObjects:
  """Per control step: update(now_s, radar_state, radar_t, dets, dets_t) -> [(addr, bytes)] or []."""

  TOGGLE_POLL_FRAMES = 100

  def __init__(self):
    self.on = False
    self.frame = 0
    self.mux_idx = 0
    self.ids = StableIds()
    self.slots: dict[int, list[IcObject]] = {}

  def poll(self) -> bool:
    if self.frame % self.TOGGLE_POLL_FRAMES == 0:
      self.on = ic_objects_enabled()
    return self.on

  def update(self, now_s: float, radar_state, radar_t: float | None, dets=None, dets_t: float | None = None):
    self.frame += 1
    if not self.on or radar_state is None or radar_t is None or (now_s - radar_t) > STALE_S:
      self.mux_idx = 0
      return []
    if (self.frame - 1) % SEND_EVERY_N_FRAMES != 0:
      return []
    if self.mux_idx == 0:
      fresh_dets = dets if (dets_t is not None and (now_s - dets_t) <= DET_STALE_S) else None
      self.slots = assign_slots(merge(radar_objects(radar_state), detector_objects(fresh_dets)))
      self.ids.keep_only({o.key for v in self.slots.values() for o in v})
    mux = MUX_ORDER[self.mux_idx]
    self.mux_idx = (self.mux_idx + 1) % len(MUX_ORDER)
    objs = self.slots.get(mux, [])
    raws = [slot_raws(o, self.ids.get(o.key)) for o in objs]
    return [(DAS_OBJECT, build_frame(mux, raws[0] if raws else None, raws[1] if len(raws) > 1 else None))]


def build_sign_frame(sign_id: int = SIGN_ID_SNA, color: int = 0, dist_m: float | None = None,
                    control_active: int = 0, source: int = 0, arrow: int = 0, orientation: int = 0) -> bytes:
  """Mux 4 ROAD_SIGN frame. dist_m None = stop line distance SNA (1023)."""
  raws = {"Color": int(color), "Id": int(sign_id),
          "StopLineDist": SIGN_DIST_SNA if dist_m is None else min(to_raw(SIGN["StopLineDist"], dist_m), SIGN_DIST_SNA - 1),
          "ControlActive": int(control_active), "Source": int(source), "Arrow": int(arrow),
          "Orientation": int(orientation)}
  limits = {"Color": 4, "Id": 255, "StopLineDist": 1023, "ControlActive": 1, "Source": 2, "Arrow": 4, "Orientation": 2}
  for k, v in raws.items():
    if not 0 <= v <= limits[k]:
      raise ValueError(f"road sign {k}={v} outside 0..{limits[k]}")
  if raws["Id"] not in SIGN_ID_NAMES:
    raise ValueError(f"road sign Id={raws['Id']} is not STOP_SIGN, TRAFFIC_LIGHT or SNA")
  word = _put(0, MUX_FIELD, MUX_SIGN)
  for k, f in SIGN.items():
    word = _put(word, f, raws[k])
  return word.to_bytes(8, "little")


def _step(name, **kw):
  return (name, kw, build_sign_frame(**kw))


# Parked cycle: every documented road-sign type and every documented value of each
# state field appears at least once, 2.5 s each, then it loops.
SIGN_TEST_STEPS = (
  _step("no_sign"),
  _step("stop_sign", sign_id=SIGN_ID_STOP, dist_m=20.0, source=2),
  _step("stop_sign_close", sign_id=SIGN_ID_STOP, dist_m=5.0, source=2),
  _step("stop_sign_control_active", sign_id=SIGN_ID_STOP, dist_m=10.0, source=2, control_active=1),
  _step("stop_sign_nav", sign_id=SIGN_ID_STOP, dist_m=20.0, source=1),
  _step("stop_sign_source_none", sign_id=SIGN_ID_STOP, dist_m=20.0, source=0),
  _step("traffic_light_red", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, orientation=1),
  _step("traffic_light_yellow", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=2, dist_m=20.0, source=2, orientation=1),
  _step("traffic_light_green", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=3, dist_m=20.0, source=2, orientation=1),
  _step("traffic_light_red_yellow", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=4, dist_m=20.0, source=2, orientation=1),
  _step("traffic_light_color_none", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=0, dist_m=20.0, source=2, orientation=1),
  _step("traffic_light_arrow_left", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, arrow=1, orientation=1),
  _step("traffic_light_arrow_right", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, arrow=2, orientation=1),
  _step("traffic_light_arrow_straight", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=3, dist_m=20.0, source=2, arrow=3, orientation=1),
  _step("traffic_light_arrow_unknown", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, arrow=4, orientation=1),
  _step("traffic_light_horizontal", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, orientation=2),
  _step("traffic_light_orientation_unknown", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=2, orientation=0),
  _step("traffic_light_control_active", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=10.0, source=2, control_active=1, orientation=1),
  _step("traffic_light_nav", sign_id=SIGN_ID_TRAFFIC_LIGHT, color=1, dist_m=20.0, source=1, orientation=1),
  _step("no_sign_end"),
)


def sign_step_text(idx: int) -> str:
  name, kw, frame = SIGN_TEST_STEPS[idx]
  sid = kw.get("sign_id", SIGN_ID_SNA)
  d = decode_frame(frame)
  dist = "SNA" if d["sign_dist_raw"] == SIGN_DIST_SNA else f"{d['sign']['StopLineDist']:.1f}m"
  return " ".join([
    f"step={idx + 1}/{len(SIGN_TEST_STEPS)} name={name} mux4_type={sid}:{SIGN_ID_NAMES[sid]}",
    f"color={kw.get('color', 0)}:{SIGN_COLOR_NAMES[kw.get('color', 0)]}",
    f"control_active={kw.get('control_active', 0)}",
    f"source={kw.get('source', 0)}:{SIGN_SOURCE_NAMES[kw.get('source', 0)]}",
    f"arrow={kw.get('arrow', 0)}:{SIGN_ARROW_NAMES[kw.get('arrow', 0)]}",
    f"orientation={kw.get('orientation', 0)}:{SIGN_ORIENTATION_NAMES[kw.get('orientation', 0)]}",
    f"stop_line={dist} raw_hex={frame.hex()}",
  ])


def ic_sign_test_enabled() -> bool:
  """Missing file = OFF. Only 1/true/on turns the parked road-sign test on."""
  try:
    if not _icsigntest_path.is_file():
      return False
    stored = _icsigntest_path.read_text(encoding="utf-8", errors="replace")
  except OSError:
    return False
  return stored.strip().lower() in ("1", "true", "on")


def _sign_log(text: str) -> None:
  try:
    stamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
    with open(_icsigntest_log_path, "a", encoding="utf-8") as f:
      f.write(f"{stamp} {text}\n")
  except OSError:
    pass


class IcSignTest:
  """Parked mux 4 road-sign cycle, off unless /data/params_bogpilot/ICSignTest says 1/true/on."""

  POLL_FRAMES = 100  # about once a second

  def __init__(self):
    self.enabled = False
    self.active = False
    self.polls = 0
    self.frame = 0
    self.start_s = 0.0
    self.last_idx = -1

  def poll(self) -> bool:
    if self.polls % self.POLL_FRAMES == 0:
      self.enabled = ic_sign_test_enabled()
    self.polls += 1
    return self.enabled

  def stop(self, why: str) -> None:
    if self.active:
      _sign_log(f"road_sign_test stopped ({why})")
    self.active = False
    self.last_idx = -1

  def update(self, now_s: float, parked: bool):
    """Returns mux 4 frames while the test runs, or None when it is not running
    (the caller then sends the normal object frames)."""
    self.frame += 1
    if not self.poll():
      self.stop("ICSignTest off")
      return None
    if not parked:
      self.stop("not in Park or moving")
      return None
    if not self.active:
      self.active = True
      self.start_s = now_s
      self.last_idx = -1
      _sign_log(f"road_sign_test started, {SIGN_STEP_S:.1f} s per step, {len(SIGN_TEST_STEPS)} steps, looping")
    idx = int(max(0.0, now_s - self.start_s) / SIGN_STEP_S) % len(SIGN_TEST_STEPS)
    if idx != self.last_idx:
      self.last_idx = idx
      _sign_log(sign_step_text(idx))
    if (self.frame - 1) % SEND_EVERY_N_FRAMES != 0:
      return []
    return [(DAS_OBJECT, SIGN_TEST_STEPS[idx][2])]
