"""comma 4 BogPilot layout painters (pyray). Geometry comes from c4_layout; every colour below is named."""
from __future__ import annotations

from dataclasses import dataclass

import pyray as rl

from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot.redesign import CSC_AMBER, paint_curve_glyph
from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
from openpilot.selfdrive.ui.onroad.bogpilot.style import (C, W, MUTED, ACTUAL_GREEN, draw_text_in_rect_centred, fill_circle,
                                                           fill_rounded, panel, rect_lrtb, stroke_circle, stroke_rounded,
                                                           text_width)

PILL_FILL = C(14, 17, 22, 190)            # wide-layout record / panel fill
PILL_STROKE = C(255, 255, 255, 40)
PILL_TEXT = C(255, 255, 255, 245)
PILL_DIVIDER = C(255, 255, 255, 40)
LIMIT_FILL, LIMIT_STROKE = C(244, 244, 242, 238), C(20, 20, 20, 255)
LIMIT_LABEL, LIMIT_INK = C(55, 55, 55, 255), C(14, 14, 14, 255)
SET_PX, SPEED_PX, LABEL_PX, LIMIT_LABEL_PX, LIMIT_PX = 24, 34, 10, 8, 20

# CSC slot: the 3X redesign.paint_speed_row colours (amber 255,176,32; fill alpha 46; pen alpha 210; label 255,205,110),
# sizes scaled by C4.CSC_SCALE (speed 70 -> 20; the glyph is drawn at 20 / 16 px, a little over its 13 / 12 px scale, so the
# arrowhead and the pen stay legible at 300 PPI; the 26 px label -> 9 px, the smallest readable size here).
CSC_FILL = C(255, 176, 32, 46)
CSC_PEN = C(255, 176, 32, 210)
CSC_LABEL_INK = C(255, 205, 110, 245)
CSC_TRAINING_LABEL_INK = C(255, 205, 110, 220)
CSC_GLYPH_PX, CSC_GLYPH_STROKE, CSC_SPEED_PX, CSC_LABEL_PX = 20, 2.2, 20, 9
CSC_LABEL_GLYPH_PX, CSC_LABEL_SPEED_PX = 16, 18
CSC_TRAIN_GLYPH_PX, CSC_TRAIN_GLYPH_STROKE, CSC_TRAIN_SPEED_PX = 14, 1.8, 18
CSC_TRAIN_LABEL_PX = 8          # 'training' is wider than 'from N' and must clear the pulsing outline

BUTTON_FILL, BUTTON_RIM = C(14, 17, 22, 200), C(255, 255, 255, 60)
STRIPE = C(245, 245, 245, 240)
TRAFFIC = C(232, 70, 80)                  # redesign.paint_personality Traffic Mode colour
# take control: the stock wheel_critical.png colours (top -> bottom), white stripes, red '!' with a white border
CRIT_TOP, CRIT_BOTTOM = (255, 200, 1), (255, 114, 0)
CRIT_RIM, CRIT_STRIPE = C(255, 255, 255, 120), C(255, 255, 255, 255)
EXCL_RED, EXCL_BORDER = C(224, 32, 42, 255), C(255, 255, 255, 255)

# record button (wide-layout paint_record_button colours)
REC_FILL, REC_RING, REC_DOT = C(14, 17, 22, 190), C(255, 255, 255, 60), C(225, 60, 60, 240)
REC_SQUARE = C(225, 60, 60, 235)

# lead boxes and speed labels
LEAD_SHADOW = C(0, 0, 0, 60)
LABEL_BG_PRIMARY, LABEL_BG_ADJ = C(20, 22, 26, 190), C(20, 22, 26, 165)
LABEL_INK_PRIMARY = C(255, 255, 255, 255)
ACCENTS = {"red": C(255, 0, 0, 255), "amber": C(255, 188, 0, 255)}


@dataclass(frozen=True)
class PillInputs:
  set_speed: str            # "70" or the cruise-off dash
  speed: str
  unit: str
  engaged: bool
  show_limit: bool
  limit: str
  # CSC MAX slot (redesign.SpeedRowInputs csc_* fields, filled from the same cluster_layout.csc_slot as the 3X)
  csc_active: bool = False
  csc_training: bool = False
  csc_left: bool = True
  csc_speed: str = ""
  csc_label: str = ""
  csc_pulse: float = 0.0


def _o(r, ox, oy):
  return (r[0] + ox, r[1] + oy, r[2] + ox, r[3] + oy)


def _centred(text, cx, cy, px, color, weight):
  draw_text_in_rect_centred(text, rl.Rectangle(cx - 60, cy - px, 120, 2 * px), px, color, weight)


def _paint_max_cell(inp: PillInputs, ox: float, oy: float):
  """The MAX cell: set speed over "MAX", or the amber CSC slot (compact redesign.paint_speed_row csc branch).
  Returns the CSC slot rect when drawn, else None."""
  cx = ox + C4.PILL_SET_CX
  sx0, sy0, sx1, sy1 = _o(C4.PILL_CSC_SLOT, ox, oy)
  slot = rl.Rectangle(sx0, sy0, sx1 - sx0, sy1 - sy0)
  if inp.csc_active:
    # reduced speed target in the amber slot; "from N" (the set speed) under it when it differs
    fill_rounded(slot, C4.CSC_SLOT_RADIUS, CSC_FILL)
    stroke_rounded(slot, C4.CSC_SLOT_RADIUS, C4.CSC_SLOT_PEN, CSC_PEN)
    if inp.csc_label:
      paint_curve_glyph(cx, oy + 17, CSC_LABEL_GLYPH_PX, CSC_AMBER, inp.csc_left, CSC_GLYPH_STROKE)
      _centred(inp.csc_speed, cx, oy + 35, CSC_LABEL_SPEED_PX, CSC_AMBER, W.DEMI)
      _centred(inp.csc_label, cx, oy + 49, CSC_LABEL_PX, CSC_LABEL_INK, W.DEMI)
    else:
      paint_curve_glyph(cx, oy + 19, CSC_GLYPH_PX, CSC_AMBER, inp.csc_left, CSC_GLYPH_STROKE)
      _centred(inp.csc_speed, cx, oy + 42, CSC_SPEED_PX, CSC_AMBER, W.DEMI)
    return (sx0, sy0, sx1, sy1)
  if inp.csc_training:
    # learning: pulsing amber outline and a dimmer glyph, the set speed stays readable
    k = max(0.0, min(1.0, inp.csc_pulse))
    stroke_rounded(slot, C4.CSC_SLOT_RADIUS, C4.CSC_SLOT_PEN + k, C(255, 176, 32, int(70 + 140 * k)))
    paint_curve_glyph(cx, oy + 17, CSC_TRAIN_GLYPH_PX, C(255, 176, 32, 200), inp.csc_left, CSC_TRAIN_GLYPH_STROKE)
    _centred(inp.set_speed, cx, oy + 34, CSC_TRAIN_SPEED_PX, PILL_TEXT, W.BOLD)
    _centred(inp.csc_label, cx, oy + 48, CSC_TRAIN_LABEL_PX, CSC_TRAINING_LABEL_INK, W.DEMI)
    return (sx0, sy0, sx1, sy1)
  _centred(inp.set_speed, cx, oy + 27, SET_PX, PILL_TEXT, W.BOLD)
  _centred("MAX", cx, oy + 47, LABEL_PX, ACTUAL_GREEN if inp.engaged else MUTED, W.DEMI)
  return None


def paint_pill(inp: PillInputs, ox: float = 0.0, oy: float = 0.0):
  """MAX (set speed) | current speed + unit | LIMIT tile in one capsule. Returns the rects drawn."""
  x0, y0, x1, y1 = _o(C4.PILL, ox, oy)
  panel(rect_lrtb(x0, y0, x1, y1), C4.PILL_RADIUS, PILL_FILL, PILL_STROKE, 1.0)
  out = {"speed pill": (x0, y0, x1, y1)}
  slot = _paint_max_cell(inp, ox, oy)
  if slot is not None:
    out["csc slot"] = slot
  dx = ox + C4.PILL_DIVIDER_X
  rl.draw_line_ex(rl.Vector2(dx + 0.5, oy + 14), rl.Vector2(dx + 0.5, oy + 50), 1.0, PILL_DIVIDER)
  _centred(inp.speed, ox + C4.PILL_SPEED_CX, oy + 27, SPEED_PX, PILL_TEXT, W.BOLD)
  _centred(inp.unit, ox + C4.PILL_SPEED_CX, oy + 49, LABEL_PX, MUTED, W.DEMI)
  if inp.show_limit:
    lx0, ly0, lx1, ly1 = _o(C4.PILL_LIMIT, ox, oy)
    panel(rect_lrtb(lx0, ly0, lx1, ly1), 6, LIMIT_FILL, LIMIT_STROKE, 1.0)
    _centred("LIMIT", (lx0 + lx1) / 2, oy + 18, LIMIT_LABEL_PX, LIMIT_LABEL, W.BOLD)
    _centred(inp.limit, (lx0 + lx1) / 2, oy + 37, LIMIT_PX, LIMIT_INK, W.BOLD)
    out["limit tile"] = (lx0, ly0, lx1, ly1)
  return out


def _gradient_disc(cx, cy, r, top, bottom):
  """Vertical top -> bottom gradient disc, one 1 px row at a time (no shader)."""
  y = cy - r
  while y < cy + r:
    yc = y + 0.5
    dy = yc - cy
    half = (r * r - dy * dy) ** 0.5 if abs(dy) < r else 0.0
    t = (yc - (cy - r)) / (2 * r)
    col = C(*(int(round(top[i] + (bottom[i] - top[i]) * t)) for i in range(3)))
    if half > 0:
      rl.draw_rectangle_rec(rl.Rectangle(cx - half, y, 2 * half, 1.0), col)
    y += 1.0


def paint_personality_button(personality: int | None, traffic_mode: bool, take_control: bool,
                             ox: float = 0.0, oy: float = 0.0):
  """The lower-left personality button, which is also the personality indicator: 1 / 2 / 3 stripes for aggressive /
  standard / relaxed, one red stripe in Traffic Mode. Take control: orange disc, white stripes, red '!'."""
  cx, cy, r = ox + C4.PERSONALITY_CX, oy + C4.PERSONALITY_CY, C4.PERSONALITY_D / 2
  out = {"personality button": (cx - r, cy - r, cx + r, cy + r)}
  if take_control:
    _gradient_disc(cx, cy, r, CRIT_TOP, CRIT_BOTTOM)
    stroke_circle(cx, cy, r - 0.5, 1.0, CRIT_RIM)
    stripe = CRIT_STRIPE
  else:
    fill_circle(cx, cy, r, BUTTON_FILL)
    stroke_circle(cx, cy, r - 0.5, 1.0, TRAFFIC if traffic_mode else BUTTON_RIM)
    stripe = TRAFFIC if traffic_mode else STRIPE
  if traffic_mode:
    nb = 1
  elif personality is None:
    nb = 0
  else:
    nb = int(min(2, max(0, personality))) + 1
  sw, sh, pitch = C4.PERSONALITY_STRIPE_W, C4.PERSONALITY_STRIPE_H, C4.PERSONALITY_STRIPE_PITCH
  for k in range(nb):
    yb = cy - (nb - 1) * pitch / 2 + k * pitch
    fill_rounded(rl.Rectangle(cx - sw / 2, yb - sh / 2, sw, sh), sh / 2, stripe)
  if take_control:
    ex, ey0 = cx + r - 3, cy - r - 9
    bar, dot = (ex - 3, ey0, ex + 3, ey0 + 19), (ex - 3, ey0 + 22, ex + 3, ey0 + 28)
    for b in (bar, dot):
      fill_rounded(rect_lrtb(b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2), 4, EXCL_BORDER)
    for b in (bar, dot):
      fill_rounded(rect_lrtb(*b), 3, EXCL_RED)
    out["take-control !"] = (ex - 5, ey0 - 2, ex + 5, ey0 + 30)
  return out


def paint_gauge(g, ox: float = 0.0, oy: float = 0.0):
  """The shared 3-bar pedal gauge (pedal_gauge3.paint_gauge3, pedal_gauge3.Gauge3) in the comma 4 gauge spot."""
  from openpilot.selfdrive.ui.onroad.bogpilot import pedal_gauge3 as G3
  x, y, w, h = C4.gauge_xywh()
  G3.paint_gauge3((x + ox, y + oy, w, h), g, C4.GAUGE_SCALE)
  return {"3-bar gauge": _o(C4.gauge_rect(), ox, oy),
          "gauge_state": {"fills": [g.brake, g.regen, g.accel], "colours": [list(c[1]) for c in g.segments()],
                          "src": [g.brake_src, g.regen_src, g.accel_src]}}


def paint_turn_intent(tex_left, tex_right, direction: int, alpha: float, rotation: float, ox: float = 0.0, oy: float = 0.0):
  """Stock TurnIntent arrow over the personality button (stock filter values), rotated about the button centre."""
  if alpha <= 1e-2:
    return {}
  tex = tex_right if direction == 1 else tex_left
  r = C4.turn_intent_rect()
  cx, cy = ox + C4.PERSONALITY_CX, oy + C4.PERSONALITY_CY
  src = rl.Rectangle(0, 0, tex.width, tex.height)
  dest = rl.Rectangle(cx, cy, C4.TURN_INTENT_W, C4.TURN_INTENT_H)
  origin = rl.Vector2(C4.TURN_INTENT_W / 2, C4.PERSONALITY_CY - r[1])
  rl.draw_texture_pro(tex, src, dest, origin, rotation, rl.Color(255, 255, 255, int(255 * min(1.0, alpha))))
  return {"turn intent (over button)": _o(r, ox, oy)}


def paint_record_button(status: str, pulse: float, ox: float = 0.0, oy: float = 0.0):
  """comma 4 record button: paint_record_button scaled to C4.REC_D. status: "idle", "starting", "recording", "error"
  (screen_recorder.status). Returns its rect."""
  cx, cy = ox + C4.REC_CX, oy + C4.REC_CY
  if status == "recording":
    rr, sw, sq, sr = C4.record_ring_recording()
    glow = C(225, 60, 60, int(255 * (0.4 + 0.6 * max(0.0, min(1.0, pulse)))))
    fill_circle(cx, cy, rr, REC_FILL)
    stroke_circle(cx, cy, rr, sw, glow)
    fill_rounded(rl.Rectangle(cx - sq / 2, cy - sq / 2, sq, sq), sr, REC_SQUARE)
  else:
    rr, sw, dot = C4.record_ring()
    fill_circle(cx, cy, rr, REC_FILL)
    stroke_circle(cx, cy, rr, sw, REC_RING)
    fill_circle(cx, cy, dot, REC_DOT)
    r = C4.REC_D / 2
    if status == "starting":
      rl.draw_ring(rl.Vector2(cx, cy), r * 0.62, r * 0.70, 0, 360, 32, rl.Color(225, 60, 60, int(90 + 120 * pulse)))
    elif status == "error":
      rl.draw_ring(rl.Vector2(cx, cy), r * 0.62, r * 0.72, 0, 360, 32, rl.Color(255, 176, 32, 235))
  return {"record button": _o(C4.record_rect(), ox, oy)}


def paint_no_gps_indicator(slash_on: bool, ox: float = 0.0, oy: float = 0.0):
  """comma 4 no-GPS icon: the wide-layout painter at C4.NOGPS_D. Returns its rect."""
  R.paint_no_gps_indicator(ox + C4.NOGPS_CX, oy + C4.NOGPS_CY, slash_on, C4.NOGPS_D)
  return {"no-GPS icon": _o(C4.nogps_rect(), ox, oy)}


def paint_csc_map_indicator(slash_on: bool, ox: float = 0.0, oy: float = 0.0):
  """comma 4 CSC map icon, in the no-GPS slot (the HUD shows at most one of the two). Returns its rect."""
  R.paint_csc_map_indicator(ox + C4.NOGPS_CX, oy + C4.NOGPS_CY, slash_on, C4.NOGPS_D)
  return {"CSC map icon": _o(C4.nogps_rect(), ox, oy)}


def paint_jetlink_icon(state: str, ox: float = 0.0, oy: float = 0.0):
  """comma 4 Jetlink icon: the wide-layout painter at C4.JETLINK_D. Returns its rect."""
  R.paint_jetlink_icon(ox + C4.JETLINK_CX, oy + C4.JETLINK_CY, state, C4.JETLINK_D, C4.JETLINK_GLYPH_FRAC)
  return {"jetlink icon": _o(C4.jetlink_rect(), ox, oy)}


def paint_lead_box(box, color):
  """Thin rounded ring with a soft shadow and thick corner legs (the wide layout's lock box, drawn at comma 4 size)."""
  x0, y0, x1, y1 = box
  w, h = x1 - x0, y1 - y0
  stroke_rounded(rect_lrtb(x0 - 1, y0 - 1, x1 + 1, y1 + 1), 3, 3.0, LEAD_SHADOW)
  stroke_rounded(rect_lrtb(x0, y0, x1, y1), 2, 1.0, color)
  lw, lh = w * 0.30, h * 0.30
  for ax, ay, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
    rl.draw_line_ex(rl.Vector2(ax, ay), rl.Vector2(ax + sx * lw, ay), 2.0, color)
    rl.draw_line_ex(rl.Vector2(ax, ay), rl.Vector2(ax, ay + sy * lh), 2.0, color)


def label_ink(color, adjacent):
  if not adjacent:
    return LABEL_INK_PRIMARY
  return C(min(255, color.r + 70), min(255, color.g + 70), min(255, color.b + 70), 240)


def label_text_width(text, px):
  return text_width(text, px, W.BOLD)


def paint_speed_label(r, text, px, ink, bg, accent=None):
  x0, y0, x1, y1 = r
  fill_rounded(rect_lrtb(x0, y0, x1, y1), (y1 - y0) / 2, bg)
  draw_text_in_rect_centred(text, rect_lrtb(x0, y0, x1, y1), px, ink, W.BOLD)
  if accent in ACCENTS:
    tw = label_text_width(text, px)
    cx = (x0 + x1) / 2
    fill_rounded(rect_lrtb(cx - tw / 2, y1 - 4, cx + tw / 2, y1 - 2), 1, ACCENTS[accent])


def paint_leads(leads, v_ego, keepouts=(), alert_zone=None, side_mode=False, ox=0.0, oy=0.0):
  """Lead boxes (adjacent first, then the primary) and their speed labels. Returns the rects drawn."""
  from openpilot.selfdrive.ui.onroad.bogpilot.c4_leads import Comma4LeadStyle
  out = {}
  for ld in leads:
    adjacent = ld.key != "primary"
    color = Comma4LeadStyle.lead_distance_color(ld.d_rel, adjacent, v_ego)
    paint_lead_box(ld.box, color)
    if ld.key == "second":
      name = "lead box (second car ahead)"
    else:
      name = f"lead box (adjacent {ld.key})" if adjacent else "lead box (primary)"
    out[name] = tuple(ld.box)
    if not ld.speed:
      continue
    px = C4.SPEED_PX_ADJ if adjacent else C4.SPEED_PX_PRIMARY
    lw, lh = C4.label_size(label_text_width(ld.speed, px), px)
    local = (ld.box[0] - ox, ld.box[1] - oy, ld.box[2] - ox, ld.box[3] - oy)
    r, where = C4.speed_label_rect(local, lw, lh, keepouts, alert_zone, side_mode, ld.key)
    r = _o(r, ox, oy)
    paint_speed_label(r, ld.speed, px, label_ink(color, adjacent), LABEL_BG_ADJ if adjacent else LABEL_BG_PRIMARY,
                      None if adjacent else ld.accent)
    out[(f"adjacent {ld.key} speed label" if adjacent else "lead speed label") + ("" if where == "above" else f" ({where})")] = r
  return out
