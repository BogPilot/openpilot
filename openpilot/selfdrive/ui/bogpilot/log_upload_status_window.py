"""Developer > BogPilot Log Upload: the larger live status window opened by tapping the Status row.

Shows the overall job state, progress, skipped / not sent counts and the live upload speed in Mbps, then one row per
thread: the upload thread (current part, chunk progress, speed, retry note) and each prep worker (part, step, elapsed).
While the window is open the screen is held awake (the same device keep-awake hook Map Data uses); it is released when
the window is closed with BACK, swiped away (comma 4), popped or hidden, or when the car turns on, so the normal
offroad screen timeout applies again right away. Works on the comma 3X and the comma 4 (small screen, compact layout).
"""
from __future__ import annotations

from collections.abc import Callable

import pyray as rl

from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, TextAlignmentVertical, gui_app
from openpilot.system.ui.widgets.button import Button
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.nav_widget import NavWidget


def device_keep_awake(on: bool) -> None:
  """Same hook as Map Data (map_data_page.device_keep_awake): override the interactive timeout while on."""
  try:
    from openpilot.selfdrive.ui.ui_state import device
    device.set_override_interactive_timeout(3600 if on else None)
  except Exception:
    pass


def _car_on() -> bool:
  try:
    from openpilot.selfdrive.ui.ui_state import ui_state
    return bool(ui_state.started)
  except Exception:
    return False


class KeepAwake:
  """Holds the screen awake while a window is open. release() is idempotent and only clears an override we set."""

  def __init__(self, keep_awake: Callable[[bool], None] | None = None):
    self._keep_awake = keep_awake
    self.held = False

  def _call(self, on: bool) -> None:
    try:
      (self._keep_awake or device_keep_awake)(on)
    except Exception:
      pass

  def acquire(self) -> None:
    if not self.held:
      self.held = True
      self._call(True)

  def release(self) -> None:
    if self.held:
      self.held = False
      self._call(False)


class LogUploadStatusWindow(NavWidget):
  def __init__(self, read_status: Callable[[], dict] = C.read_status, keep_awake: Callable[[bool], None] | None = None,
               on_close: Callable[[], None] | None = None, car_on: Callable[[], bool] = _car_on):
    super().__init__()
    self._read_status = read_status
    self._awake = KeepAwake(keep_awake)
    self._on_close = on_close
    self._car_on = car_on
    self._closed = False
    self._back = self._child(Button("BACK", click_callback=self.close))

  # ---- keep-awake lifecycle
  @property
  def awake_held(self) -> bool:
    return self._awake.held

  def show_event(self):
    super().show_event()
    self._closed = False
    self._awake.acquire()

  def hide_event(self):
    self._awake.release()
    super().hide_event()
    self._notify_closed()

  def __del__(self):
    try:
      self._awake.release()
    except Exception:
      pass

  def _notify_closed(self) -> None:
    if not self._closed:
      self._closed = True
      if self._on_close is not None:
        try:
          self._on_close()
        except Exception:
          pass

  def close(self) -> None:
    """BACK button: release keep-awake first, then leave the window."""
    self._awake.release()
    try:
      stack = getattr(gui_app, "_nav_stack", None)
      if stack and self in stack:
        gui_app.pop_widget()
    except Exception:
      pass
    self._notify_closed()

  def _status(self) -> dict:
    try:
      st = self._read_status()
      return st if isinstance(st, dict) else {}
    except Exception:
      return {}

  # ---- drawing
  def _render(self, rect: rl.Rectangle):
    if self._awake.held and self._car_on():
      self._awake.release()          # car turned on: never hold the screen past the drive start
    big = rect.width >= 1200
    pad = 40 if big else 12
    title_size = 64 if big else 26
    row_size = 44 if big else 19
    small = 34 if big else 16
    rl.draw_rectangle_rec(rect, rl.Color(16, 16, 18, 255))

    bw, bh = (260, 110) if big else (100, 44)
    back_rect = rl.Rectangle(rect.x + rect.width - pad - bw, rect.y + pad * (0.6 if big else 0.5), bw, bh)
    gui_label(rl.Rectangle(rect.x + pad, back_rect.y, rect.width - 2 * pad - bw - 10, bh), "Log Upload status",
              font_size=title_size, font_weight=FontWeight.BOLD, alignment_vertical=TextAlignmentVertical.MIDDLE)
    self._back.render(back_rect)

    y = back_rect.y + bh + (24 if big else 6)
    bottom = rect.y + rect.height - pad * 0.5
    st = self._status()
    summary = L.detail_summary(st)
    threads = L.detail_threads(st)
    footer = L.detail_footer(st)
    n_lines = len(summary) + len(threads) + 3
    line_h = max(row_size + 2, min((row_size + 18) if big else (row_size + 5), (bottom - y) / max(n_lines, 1)))
    label_w = 360 if big else 130

    def line(label, value):
      nonlocal y
      if y + line_h > bottom + 1:
        return
      gui_label(rl.Rectangle(rect.x + pad, y, label_w, line_h), label, font_size=row_size, color=rl.Color(160, 160, 170, 255),
                alignment_vertical=TextAlignmentVertical.MIDDLE)
      gui_label(rl.Rectangle(rect.x + pad + label_w, y, rect.width - 2 * pad - label_w, line_h), value, font_size=row_size,
                color=rl.Color(235, 235, 235, 255), alignment_vertical=TextAlignmentVertical.MIDDLE)
      y += line_h

    for k, v in summary:
      line(k, v)
    y += line_h * 0.3
    gui_label(rl.Rectangle(rect.x + pad, y, rect.width - 2 * pad, line_h), "Threads", font_size=small,
              color=rl.Color(120, 180, 255, 255), font_weight=FontWeight.BOLD, alignment_vertical=TextAlignmentVertical.MIDDLE)
    y += line_h
    for k, v in threads:
      line(k, v)
    y += line_h * 0.3
    if footer:
      gui_label(rl.Rectangle(rect.x + pad, y, rect.width - 2 * pad, line_h), footer, font_size=small,
                color=rl.Color(200, 200, 200, 255), alignment_vertical=TextAlignmentVertical.MIDDLE)
      y += line_h
    if self._awake.held:
      gui_label(rl.Rectangle(rect.x + pad, min(y, bottom - line_h), rect.width - 2 * pad, line_h), L.AWAKE_NOTE,
                font_size=small, color=rl.Color(120, 220, 140, 255), alignment=TextAlignment.LEFT,
                alignment_vertical=TextAlignmentVertical.MIDDLE)
    return None


__all__ = ["LogUploadStatusWindow", "KeepAwake", "device_keep_awake"]
