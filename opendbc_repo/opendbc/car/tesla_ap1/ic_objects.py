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
"""

from dataclasses import dataclass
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

