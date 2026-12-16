"""comma 4 offroad home: small Custom Log Upload Stats readout (lower-right open space).

The comma 3X home card (widgets/bogpilot_upload_stats.py) scaled down for the 536x240 screen. It draws the same View
from selfdrive/ui/bogpilot/upload_stats.py, so it is gated the same way and reads nothing new:
  * the Custom Log Upload Stats toggle is on (BogPilot > Appearance, default OFF), AND
  * a manually installed uploader (the rsync script or the Nextcloud bundle) is writing fresh status.
Otherwise refresh() is False, nothing is drawn, and the home screen shows just the BogPilot logo. BogPilot ships and
starts no uploader; this only reads the one status line a manual install already writes.
"""
from __future__ import annotations

import raylib_nb as rl

from openpilot.selfdrive.ui.bogpilot import upload_stats as US
from openpilot.selfdrive.ui.onroad.bogpilot.style import C, W, draw_text, text_width
from openpilot.system.ui.widgets import Widget

WHITE = C(255, 255, 255, 245)
DIM = C(170, 170, 170, 255)
GOOD = C(61, 220, 151, 255)
WARN = C(255, 196, 60, 255)
RATE_PX, BODY_PX, NOTE_PX = 30, 22, 20
MIN_PX = 14
LINE_GAP = 5


def _tone(view: US.View):
  return GOOD if view.note_tone == US.TONE_GOOD else WARN if view.note_tone == US.TONE_WARN else DIM


def chip_lines(view: US.View) -> list[tuple[str, int, object, rl.Color]]:
  """(text, px, weight, colour), top to bottom: rate, backlog, and ETA or "all sent". The "growing" note is omitted to save space."""
  out = [(view.rate + " \u2191", RATE_PX, W.BOLD, WHITE)]
  if view.backlog_size is None:
    return out                                    # backlog scan missing or stale: the rate alone
  if view.caught_up:
    out.append(("all sent", BODY_PX, W.DEMI, GOOD))
    return out
  left = (view.backlog_segments or "").split(" ")[0]
  out.append((f"{view.backlog_size} \u00b7 {left} left", BODY_PX, W.DEMI, WHITE))
  if view.backlog_note and view.backlog_note != "growing":
    out.append((view.backlog_note, NOTE_PX, W.DEMI, _tone(view)))
  return out


def fit_lines(lines, max_w: float):
  """Shrink a line that is wider than the room (never below MIN_PX); drop it if it still does not fit."""
  out = []
  for text, px, weight, color in lines:
    while px > MIN_PX and text_width(text, px, weight) > max_w:
      px -= 1
    if text_width(text, px, weight) <= max_w:
      out.append((text, px, weight, color))
  return out


def paint(view: US.View | None, rect: rl.Rectangle) -> rl.Rectangle | None:
  """Right-aligned, bottom-aligned lines in `rect` (the lower-right open space). Returns the drawn bounds, or None."""
  if view is None:
    return None
  ls = fit_lines(chip_lines(view), rect.width)
  if not ls:
    return None
  total_h = sum(px for _, px, _, _ in ls) + LINE_GAP * (len(ls) - 1)
  y = rect.y + max(0.0, rect.height - total_h)
  top, right, widest = y, rect.x + rect.width, 0.0
  for text, px, weight, color in ls:
    w = text_width(text, px, weight)
    y += px
    draw_text(text, right - w, y, px, color, weight)
    y += LINE_GAP
    widest = max(widest, w)
  return rl.Rectangle(right - widest, top, widest, total_h)


class UploadStatsChip(Widget):
  def __init__(self, reader: US.UploadStatsReader | None = None):
    super().__init__()
    self.reader = reader if reader is not None else US.UploadStatsReader()
    self.view: US.View | None = None

  def refresh(self) -> bool:
    """Read (only while the toggle is on, at most once a second). True when the chip should be drawn."""
    self.view = self.reader.update()
    return self.view is not None

  def _render(self, rect: rl.Rectangle):
    paint(self.view, rect)
