"""Camera-layer adapter for the ported BogPilot lock painter; never a lead source.

Caller owns composition: update after current camera transforms, paint before HUD
and safety alerts. No smoothing: a lost/switched lead cannot retain old geometry.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time


@dataclass(frozen=True)
class AdjacentTarget:
  """bogpilotRadarState.leadLeft / leadRight (radard bogpilot_radar: closest moving radar track between that side's
  lane lines, excluding the leadOne/leadTwo track ids). Daily annotated_camera.cc drawLead(adjacent=true)."""
  side: int            # 0 = left (car frame), 1 = right; independent of RHD
  box: object
  d_rel: float
  v_lead: float
  speed: str           # absolute speed, number only, display units ("" when below ADJ_SPEED_MIN: box only)


@dataclass(frozen=True)
class SecondTarget:
  """radarState.leadTwo, the second car ahead: drawn on the frames stock 0.11.2 draws its second lead chevron, as a
  muted BogPilot lock box with the absolute speed (number only), under the primary box and never on top of it."""
  box: object
  d_rel: float
  v_lead: float
  speed: str           # absolute speed, number only, display units ("" when below ADJ_SPEED_MIN or unknown: box only)


@dataclass(frozen=True)
class LockTarget:
  box: object
  view: object
  d_rel: float
  v_rel: float
  v_ego: float
  drive: int
  expires: float


def _finite(*values):
  return all(math.isfinite(float(v)) for v in values)


def _bounds(r):
  return r.x, r.y, r.x + r.width, r.y + r.height


def _inside(box, view, margin=0, bottom=True):
  x, y, right, bot = _bounds(box)
  l, t, r, b = _bounds(view)
  return (_finite(x, y, right, bot, l, t, r, b) and box.width > 0 and box.height > 0
          and l + margin <= x and t + margin <= y and right <= r - margin and (not bottom or bot <= b - margin))


def _overlaps(a, b):
  l, t, r, bottom = _bounds(a)
  x, y, right, bot = _bounds(b)
  return l < right and x < r and t < bot and y < bottom


# Offsets far beyond any screen: the box keeps its true projected position (partly off screen it is cut by the scissor),
# instead of being clamped or hidden at the picture edge.
_NO_CLAMP = 1.0e6
# Gap kept between the second-car box and the main box; a second box closer than this is the same car (or would cover
# the main box) and is left out.
SECOND_CLEARANCE = 12.0


def _speed(sm):
  """Ego speed for colour only: never negative (a stopped car's filtered speed rings a hair below zero) and always finite."""
  try:
    v = float(sm["carState"].vEgo)
  except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
    return 0.0
  return max(v, 0.0) if math.isfinite(v) else 0.0


class LeadLockOn:
  """Drop-in for stock's radar lead chevron, fed by the same data.

  Main (leadOne) box: drawn on exactly the frames stock 0.11.2 draws its chevron (model_renderer._update_leads): openpilot
  longitudinal control, radarState valid, leadOne present, a model and calibration received this drive, and the stock
  calibrated projection inside its clip region. Nothing else can hide it: not ego speed, not feed age, not the screen
  edge, not a HUD reservation. Our own checks only change where and how it looks (position, label placement, layering).

  Side (leadLeft / leadRight) boxes: gated on bogpilotRadarState (0.5 s) and finite lead data only, projected with the
  last model road shape and calibration the renderer holds, cut by the screen edge like the picture, and painted first
  so every other element (primary box, HUD, labels, alerts) draws over them.

  Drawn engaged or not (BogPilot daily drawLead has no engagement term): ``engaged`` is accepted for callers and
  ignored. The remaining gates are the redesign switch, openpilot longitudinal and the user's HideLeadMarker.

  Second (leadTwo) box: the stock second-chevron conditions (same as the main box, for leadTwo), painted muted under the
  main box. It is left out only when it would sit on the main box (radard often reports the same car twice), so it
  never covers or replaces the main lead box.

  ``local`` distinguishes mici's camera-local projection from tizi's screen
  projection. No default dimensions or guessed camera coordinates are used.
  ``style`` exists for headless tests; production uses the already ported painter.
  """
  def __init__(self, clock=time.monotonic, style=None):
    self.clock = clock
    self._style = style
    self.target = None
    self.second = None
    self.adjacent: list[AdjacentTarget] = []
    self.adjacent_painted: list[int] = []
    self.second_painted = False

  @property
  def style(self):
    if self._style is None:
      from openpilot.selfdrive.ui.onroad.bogpilot import redesign
      self._style = redesign
    return self._style

  @staticmethod
  def _service_ok(sm, service, now, started_frame, max_age):
    age = now - sm.recv_time[service]
    return bool(sm.valid[service] and sm.alive[service] and sm.recv_frame[service] > started_frame
                and math.isfinite(age) and 0 <= age <= max_age)

  def update(self, renderer, sm, started_frame, *, enabled, longitudinal, engaged=None, local=False, hide_marker=False,
             adjacent=False, metric=False):
    self.target = None
    self.second = None
    self.adjacent = []
    if hide_marker or not (enabled and longitudinal):   # engagement is not a condition
      return None
    now = self.clock()
    if adjacent:
      self.adjacent = self._adjacent(renderer, sm, now, started_frame, local, metric)
    try:
      # Stock model_renderer._render: no model or calibration received since this drive started means no leads at all.
      if sm.recv_frame["extrinsicsCalibration"] < started_frame or sm.recv_frame["modelV2"] < started_frame:
        return None
      # Stock: radar_state = sm["radarState"] if sm.valid["radarState"] else None
      if not sm.valid["radarState"]:
        return None
      radar = sm["radarState"]
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      return None
    try:
      lead = radar.leadOne
      placed = self._lead_box(renderer, lead, local)
      if placed is not None:
        box, view, d = placed
        v = float(lead.vRel)
        self.target = LockTarget(box, view, d, v if math.isfinite(v) else 0.0, _speed(sm), started_frame, now + 0.5)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      self.target = None
    # Stock draws leadTwo with the same conditions as leadOne, independently of it. A failure here never touches the
    # main box.
    try:
      self.second = self._second(renderer, getattr(radar, "leadTwo", None), local, metric)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      self.second = None
    return self.target

  def _lead_box(self, renderer, lead, local):
    """(box, view, dRel) for a radarState lead on the frames stock draws its chevron, else None."""
    if lead is None or not lead.present:
      return None
    d, y = float(lead.dRel), float(lead.yRel)
    if not _finite(d, y) or d <= 0:
      return None
    point = self._stock_point(renderer, d, y)
    if point is None:
      return None
    view = renderer._rect
    if not _finite(view.x, view.y, view.width, view.height) or min(view.width, view.height) <= 0:
      return None
    cx, cy = point
    if local:
      cx, cy = cx + view.x, cy + view.y
    # Lifted off the bottom so the outline of a box resting on the bottom edge stays inside the picture; every other
    # direction is unclamped (a box near an edge is cut by the picture, never moved onto it and never dropped).
    lift = float(getattr(self.style, "LEAD_BOTTOM_LIFT", 0.0))
    box = self.style.lead_lock_box(cx, cy, d, _NO_CLAMP, view.y + view.height - lift, -_NO_CLAMP)
    return box, self.style.rect(view.x, view.y, view.width, view.height), d

  def _second(self, renderer, lead, local, metric):
    """leadTwo box, or None when stock draws no second chevron or the box would sit on the main box."""
    placed = self._lead_box(renderer, lead, local)
    if placed is None:
      return None
    box, _view, d = placed
    if self.target is not None:
      t = self.target.box
      pad = SECOND_CLEARANCE
      if _overlaps(box, self.style.rect(t.x - pad, t.y - pad, t.width + 2 * pad, t.height + 2 * pad)):
        return None
    try:
      v = float(lead.vLead)
    except (AttributeError, TypeError, ValueError):
      v = float("nan")
    speed = ""
    if math.isfinite(v):
      n = math.floor(max(0.0, v) * (3.6 if metric else 2.2369362920544) + 0.5)   # Qt qRound (half away from 0)
      speed = str(int(n)) if n >= getattr(self.style, "ADJ_SPEED_MIN", 5) else ""
    return SecondTarget(box, d, v if math.isfinite(v) else 0.0, speed)

  def _adjacent(self, renderer, sm, now, started_frame, local, metric):
    """Gated on bogpilotRadarState (valid/alive/current-drive/<=0.5 s) and each side's own finite lead data only. The road
    shape and calibration are whatever the renderer last received; with none ever received nothing is drawn."""
    out = []
    try:
      if not self._service_ok(sm, "bogpilotRadarState", now, started_frame, 0.5):
        return out
      frs = sm["bogpilotRadarState"]
      for side, lead in enumerate((frs.leadLeft, frs.leadRight)):
        if not lead.status:
          continue
        d, y, v = float(lead.dRel), float(lead.yRel), float(lead.vLead)
        if not _finite(d, y, v) or d <= 0:
          continue
        # earlier-build drawLead: box sized by d_rel + |yRel| for adjacent leads, projected at the lead's own (dRel, -yRel)
        box = self._project_side_box(renderer, d, y, d + abs(y), local)
        if box is None:
          continue
        n = math.floor(max(0.0, v) * (3.6 if metric else 2.2369362920544) + 0.5)   # Qt qRound (half away from 0)
        speed = str(int(n)) if n >= self.style.ADJ_SPEED_MIN else ""
        out.append(AdjacentTarget(side, box, d, v, speed))
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      return []
    return out

  @staticmethod
  def _stock_point(renderer, d, y):
    """Stock _update_leads projection: the road height is the model path's z at the last point at or before the lead's
    distance (the first point when none is) plus the calibrated camera height, then the renderer's own _map_to_screen,
    which only accepts points inside its clip region (the picture plus 500 px on every side). None when stock draws no
    chevron: no model path yet, no usable height, or outside that region."""
    points = renderer._path.raw_points
    if len(points) == 0:
      return None
    idx = 0
    for i, p in enumerate(points):
      x = float(p[0])
      if math.isfinite(x) and x <= d:
        idx = i
    z = float(points[idx][2]) + float(renderer._path_offset_z)
    if not math.isfinite(z):
      return None
    point = renderer._map_to_screen(d, -y, z)
    if point is None or not _finite(*point):
      return None
    return point

  def _project_side_box(self, renderer, d, y, size_d, local):
    """Side box: the stock projection, unclamped in every direction (cut by the picture, like the picture itself)."""
    point = self._stock_point(renderer, d, y)
    if point is None:
      return None
    view = renderer._rect
    if not _finite(view.x, view.y, view.width, view.height) or min(view.width, view.height) <= 0:
      return None
    cx, cy = point
    if local:
      cx, cy = cx + view.x, cy + view.y
    return self.style.lead_lock_box(cx, cy, size_d, _NO_CLAMP, _NO_CLAMP, -_NO_CLAMP)

  def paint(self, renderer, target, *, keepouts=()):
    """Returns painted box for label adapter, or None. Never call above alerts.

    ``keepouts`` is accepted for callers and ignored: the box is never suppressed or moved for a HUD reservation. It is
    painted before the HUD, labels, driver monitor and alerts, so those draw over it where they overlap.
    """
    if target is None or target is not self.target or _bounds(renderer._rect) != _bounds(target.view):
      return None
    R = self.style
    # Explicit scissor: painter restores its parent after per-corner scissors.
    import raylib_nb as rl
    view = target.view
    rl.begin_scissor_mode(int(view.x), int(view.y), int(view.width), int(view.height))
    try:
      R.paint_lead_lock(target.box, "", R.lead_distance_color(target.d_rel, False, target.v_ego), view)
    finally:
      rl.end_scissor_mode()
    return target.box

  def paint_adjacent(self, renderer, *, keepouts=(), label_keepouts=(), rhd=False, v_ego=0.0, primary=None):
    """Daily drawLead(adjacent=true): muted lock box coloured by leadDistanceColor(dRel, adjacent, vEgo) and the
    absolute speed (number only) inside it, moved beside the box when the corner icons would cover it.
    Never suppressed for a reserved rect or the primary box: call this before the primary box and the HUD so they draw
    over it (``keepouts`` and ``primary`` are accepted for callers and ignored). A left and a right box never stack on
    each other. Returns painted sides."""
    self.adjacent_painted = []
    if not self.adjacent:
      return []
    R = self.style
    view = renderer._rect
    blocked = []
    import raylib_nb as rl
    for a in self.adjacent:
      fp = R.rect(a.box.x - 24, a.box.y - 24, a.box.width + 48, a.box.height + 48)
      if any(_overlaps(fp, k) for k in blocked):
        continue
      color = R.lead_distance_color(a.d_rel, True, max(float(v_ego), 0.0))
      rl.begin_scissor_mode(int(view.x), int(view.y), int(view.width), int(view.height))
      try:
        R.paint_lead_lock(a.box, "", color, view)
        if a.speed:
          R.paint_adjacent_speed(a.box, a.speed, color, list(label_keepouts), rhd, view)
      finally:
        rl.end_scissor_mode()
      blocked.append(fp)   # left and right never stack on each other
      self.adjacent_painted.append(a.side)
    return list(self.adjacent_painted)

  def paint_second(self, renderer, *, label_keepouts=(), rhd=False, v_ego=0.0):
    """Second car ahead (leadTwo): muted lock box coloured like a side box, with its absolute speed inside or beside it.
    Painted after the side boxes and before the main box, so the main box always draws on top."""
    self.second_painted = False
    s = self.second
    if s is None:
      return False
    R = self.style
    view = renderer._rect
    import raylib_nb as rl
    color = R.lead_distance_color(s.d_rel, True, max(float(v_ego), 0.0))
    rl.begin_scissor_mode(int(view.x), int(view.y), int(view.width), int(view.height))
    try:
      R.paint_lead_lock(s.box, "", color, view)
      if s.speed and hasattr(R, "paint_adjacent_speed"):
        R.paint_adjacent_speed(s.box, s.speed, color, list(label_keepouts), rhd, view)
    finally:
      rl.end_scissor_mode()
    self.second_painted = True
    return True


class LeadLockOnLayer:
  """HUD composer adapter. Raw current renderer and SubMaster are required.

  Draw order inside the layer: side boxes (and their speeds) first, then the primary box; the composer paints the HUD,
  labels, driver monitor and alerts after the layer, so every one of them draws over the boxes and nothing is hidden
  for overlapping them (the boxes are a layer under the rest of the UI). Speed labels still place themselves clear of
  the HUD reservations (label_keepouts). C4 projection is supported by the core, but compact integration stays opt-in.
  """
  name = "lead_lockon"
  replaces = frozenset({"lead_chevron"})
  # The lead box draws at any road-view width (left sidebar and Developer Sidebar both open leave 1500 px on a comma 3X):
  # the lead marker is never dropped because the picture is narrow.
  supports_compact = True

  def __init__(self):
    self.lock = LeadLockOn()

  def reset(self):
    self.lock.target = None
    self.lock.second = None
    self.lock.adjacent = []
    self.lock.adjacent_painted = []
    self.lock.second_painted = False

  def update(self, frame):
    self.reset()
    if getattr(frame, "mici", False):
      return
    renderer, sm = getattr(frame, "model_renderer", None), getattr(frame, "sm", None)
    if renderer is None or sm is None:
      return
    self.lock.update(renderer, sm, frame.started_frame,
                     enabled=bool(frame.redesign or getattr(frame, "stock_lead", False)),
                     engaged=bool(getattr(frame, "engaged", False)),
                     longitudinal=bool(frame.longitudinal),
                     # missing value: shown (fail visible, rc8 D4)
                     hide_marker=bool(getattr(frame, "hide_lead_marker", False)),
                     adjacent=bool(getattr(frame, "adjacent_leads", False)), metric=bool(getattr(frame, "is_metric", False)))

  def _primary_ok(self, frame):
    return self.lock.target is not None   # HUD reservations never hide the box: the HUD draws over it

  def enabled(self, frame):
    self.update(frame)
    return self._primary_ok(frame) or bool(self.lock.adjacent) or self.lock.second is not None

  def draw(self, frame):
    """Side boxes first (bottom layer, daily order: left, right), then the second car ahead, then the primary box;
    returns the PRIMARY box or None. The stock lead chevron is never painted, whether or not the lock-on is painted."""
    ego = self.lock.target.v_ego if self.lock.target is not None else _speed(frame.sm)
    keep = getattr(frame, "label_keepouts", ())
    rhd = bool(getattr(frame, "rhd", False))
    self.lock.paint_adjacent(frame.model_renderer, label_keepouts=keep, rhd=rhd, v_ego=ego)
    self.lock.paint_second(frame.model_renderer, label_keepouts=keep, rhd=rhd, v_ego=ego)
    if self.lock.target is None:
      return None
    return self.lock.paint(frame.model_renderer, self.lock.target)


def make_layer(mici=False):
  return None if mici else LeadLockOnLayer()
