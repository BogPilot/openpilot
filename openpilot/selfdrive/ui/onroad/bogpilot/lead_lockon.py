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


class LeadLockOn:
  """Only latest validated radar leadOne; fail closed on missing data or geometry.

  Drawn engaged or not (BogPilot daily drawLead has no engagement term): ``engaged`` is accepted for callers and
  ignored. The remaining gates are the redesign switch, openpilot longitudinal, the user's HideLeadMarker and the
  data checks (fresh services, a present lead, finite geometry, a clean on-screen projection).

  ``local`` distinguishes mici's camera-local projection from tizi's screen
  projection. No default dimensions or guessed camera coordinates are used.
  ``style`` exists for headless tests; production uses the already ported painter.
  """
  def __init__(self, clock=time.monotonic, style=None):
    self.clock = clock
    self._style = style
    self.target = None
    self.adjacent: list[AdjacentTarget] = []
    self.adjacent_painted: list[int] = []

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
    self.adjacent = []
    if hide_marker or not (enabled and longitudinal):   # engagement is not a condition
      return None
    try:
      now = self.clock()
      # Calibration is a low-rate service; model/radar/carState must be recent.
      for service, max_age in (("radarState", 0.5), ("modelV2", 0.5),
                               ("carState", 0.5), ("selfdriveState", 0.5), ("extrinsicsCalibration", 5.0)):
        if not self._service_ok(sm, service, now, started_frame, max_age):
          return None
      ego = float(sm["carState"].vEgo)
      if adjacent:
        self.adjacent = self._adjacent(renderer, sm, now, started_frame, ego, local, metric)
      lead = sm["radarState"].leadOne
      d, y, v = float(lead.dRel), float(lead.yRel), float(lead.vRel)
      if not lead.present or not _finite(d, y, v, ego) or d <= 0 or ego < 0:
        return None
      box = self._project_box(renderer, d, y, d, local, bottom_lift=float(getattr(self.style, "LEAD_BOTTOM_LIFT", 0.0)))
      if box is None:
        return None
      view = renderer._rect
      self.target = LockTarget(box, self.style.rect(view.x, view.y, view.width, view.height), d, v, ego, started_frame, now + 0.5)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      return None
    return self.target

  def _adjacent(self, renderer, sm, now, started_frame, ego, local, metric):
    """Fail closed per side: bogpilotRadarState must be valid/alive/current-drive/<=0.5 s (same rule as radarState)."""
    out = []
    try:
      if not self._service_ok(sm, "bogpilotRadarState", now, started_frame, 0.5) or not _finite(ego) or ego < 0:
        return out
      frs = sm["bogpilotRadarState"]
      for side, lead in enumerate((frs.leadLeft, frs.leadRight)):
        if not lead.status:
          continue
        d, y, v = float(lead.dRel), float(lead.yRel), float(lead.vLead)
        if not _finite(d, y, v) or d <= 0:
          continue
        # earlier-build drawLead: box sized by d_rel + |yRel| for adjacent leads, projected at the lead's own (dRel, -yRel)
        box = self._project_box(renderer, d, y, d + abs(y), local)
        if box is None:
          continue
        n = math.floor(max(0.0, v) * (3.6 if metric else 2.2369362920544) + 0.5)   # Qt qRound (half away from 0)
        speed = str(int(n)) if n >= self.style.ADJ_SPEED_MIN else ""
        out.append(AdjacentTarget(side, box, d, v, speed))
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      return []
    return out

  def _project_box(self, renderer, d, y, size_d, local, bottom_lift=0.0):
    """Stock calibrated projection of (d, -y) at the model path's road height; None when not cleanly on screen.

    Same road height lookup as stock _update_leads: the last path point at or before the lead's distance (the first
    point when none is), and a ground height of 0 when the path is missing or unusable. A stopped car has a flat path
    and a creeping car a short one, so the lead's distance is not required to lie inside a rising path."""
    try:
      points = renderer._path.raw_points
      idx = 0
      for i, p in enumerate(points):
        x = float(p[0])
        if math.isfinite(x) and x <= d:
          idx = i
      z = 0.0
      if len(points) > 0 and math.isfinite(float(points[idx][2])):
        z = float(points[idx][2])
      z += float(renderer._path_offset_z)
      if not _finite(z):
        return None
      # Stock _map_to_screen accepts negative homogeneous depth. Reject points
      # behind the camera here, before calling its actual calibrated projection.
      transform = renderer._car_space_transform
      depth = sum(float(transform[2][i]) * value for i, value in enumerate((d, -y, z)))
      if not math.isfinite(depth) or depth <= 1e-6:
        return None
      point = renderer._map_to_screen(d, -y, z)
      if point is None:
        # Stock only projects inside its clip region (500 px around the picture). A car a few feet ahead has its road
        # contact point far below that, so project it with the same calibrated matrix; the checks below still require
        # it to be ahead of the camera and within the picture's width.
        point = (sum(float(transform[0][i]) * v for i, v in enumerate((d, -y, z))) / depth,
                 sum(float(transform[1][i]) * v for i, v in enumerate((d, -y, z))) / depth)
      if not _finite(*point):
        return None
      view = renderer._rect
      if not _finite(view.x, view.y, view.width, view.height) or min(view.width, view.height) <= 0:
        return None
      cx, cy = point
      if local:
        cx, cy = cx + view.x, cy + view.y
      # A very close lead's road contact point is below the bottom of the picture: its box sits on the bottom edge
      # (the painter clamps it there) instead of vanishing. Left, right and top stay strict.
      if not (view.x <= cx <= view.x + view.width and view.y <= cy):
        return None
      # bottom_lift (primary box only, from the style): the box's outline and glow reach about 11 px past its edge, so a
      # box resting on the bottom edge is lifted enough to stay whole inside the picture.
      box = self.style.lead_lock_box(cx, cy, size_d, view.x + view.width, view.y + view.height - bottom_lift, view.x)
      # Painter's outline/glow extends past its nominal box; never clamp a lead
      # from outside the view onto a visible side or top edge. The bottom edge is the one place the box rests.
      if not _inside(box, view, 24, bottom=False):
        return None
      return box
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
      return None

  def paint(self, renderer, target, *, keepouts=()):
    """Returns painted box for label adapter, or None. Never call above alerts.

    keepouts are screen-space reserved rectangles (DM/alert/HUD). Suppression,
    not movement, preserves the lock's real projected road contact location.
    """
    if (target is None or target is not self.target or self.clock() > target.expires
        or _bounds(renderer._rect) != _bounds(target.view)):
      return None
    R = self.style
    footprint = R.rect(target.box.x - 24, target.box.y - 24, target.box.width + 48, target.box.height + 48)
    if any(_overlaps(footprint, k) for k in keepouts):
      return None
    # Explicit scissor: painter restores its parent after per-corner scissors.
    import pyray as rl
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
    Suppressed (never moved) over reserved rects or the primary box. Returns painted sides."""
    self.adjacent_painted = []
    if not self.adjacent:
      return []
    R = self.style
    view = renderer._rect
    blocked = list(keepouts)
    if primary is not None:
      blocked.append(R.rect(primary.x - 24, primary.y - 24, primary.width + 48, primary.height + 48))
    import pyray as rl
    for a in self.adjacent:
      fp = R.rect(a.box.x - 24, a.box.y - 24, a.box.width + 48, a.box.height + 48)
      if any(_overlaps(fp, k) for k in blocked):
        continue
      color = R.lead_distance_color(a.d_rel, True, v_ego)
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


def _box_keepouts(frame):
  """Box reservations: hud_compose's lead_keepouts (everything but the alert), else the full keepouts."""
  k = getattr(frame, "lead_keepouts", None)
  return k if k is not None else getattr(frame, "keepouts", ())


class LeadLockOnLayer:
  """HUD composer adapter. Raw current renderer and SubMaster are required.

  enabled() validates placement before painting the lock-on box. Boxes are drawn under every alert
  (the alert is painted after them, on top); they keep clear of the HUD, the DM and the pill, not of the alert
  (frame.lead_keepouts). Speed labels still keep clear of the alert (label_keepouts).
  C4 projection is supported by the core, but compact integration stays opt-in.
  """
  name = "lead_lockon"
  replaces = frozenset({"lead_chevron"})
  supports_compact = False

  def __init__(self):
    self.lock = LeadLockOn()

  def reset(self):
    self.lock.target = None
    self.lock.adjacent = []
    self.lock.adjacent_painted = []

  def update(self, frame):
    self.reset()
    if getattr(frame, "mici", False):
      return
    renderer, sm = getattr(frame, "model_renderer", None), getattr(frame, "sm", None)
    if renderer is None or sm is None:
      return
    self.lock.update(renderer, sm, frame.started_frame,
                     enabled=bool(frame.redesign), engaged=bool(getattr(frame, "engaged", False)),
                     longitudinal=bool(frame.longitudinal),
                     hide_marker=bool(getattr(frame, "hide_lead_marker", True)),
                     adjacent=bool(getattr(frame, "adjacent_leads", False)), metric=bool(getattr(frame, "is_metric", False)))

  def _primary_ok(self, frame):
    target = self.lock.target
    if target is None:
      return False
    box = target.box
    footprint = self.lock.style.rect(box.x - 24, box.y - 24, box.width + 48, box.height + 48)
    return not any(_overlaps(footprint, k) for k in _box_keepouts(frame))

  def enabled(self, frame):
    self.update(frame)
    return self._primary_ok(frame) or bool(self.lock.adjacent)

  def draw(self, frame):
    """Adjacent boxes first (daily order: left, right, then leadOne); returns the PRIMARY box or None.
    The stock lead chevron is never painted, whether or not the lock-on itself is painted."""
    primary = self.lock.target.box if self._primary_ok(frame) else None
    ego = self.lock.target.v_ego if self.lock.target is not None else float(frame.sm["carState"].vEgo)
    self.lock.paint_adjacent(frame.model_renderer, keepouts=_box_keepouts(frame),
                             label_keepouts=getattr(frame, "label_keepouts", ()), rhd=bool(getattr(frame, "rhd", False)),
                             v_ego=ego, primary=primary)
    if primary is None:
      return None
    return self.lock.paint(frame.model_renderer, self.lock.target, keepouts=_box_keepouts(frame))


def make_layer(mici=False):
  return None if mici else LeadLockOnLayer()
