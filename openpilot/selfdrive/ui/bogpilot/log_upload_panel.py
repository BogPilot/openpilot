"""Developer > BogPilot Log Upload rows. Thin widget glue over log_upload_logic and common.

The comma 3X shows these rows in its Developer panel; the comma 4 shows the same rows as cards
(mici/layouts/settings/bogpilot/log_upload_page.py), so both run the same handlers."""
from __future__ import annotations

import time

from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
from openpilot.selfdrive.ui.bogpilot.gated_actions import gated_dual_button_item
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import DialogResult
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
from openpilot.system.ui.widgets.keyboard import Keyboard
from openpilot.system.ui.widgets.list_view import button_item, toggle_item
from openpilot.system.ui.widgets.option_dialog import MultiOptionDialog


class LogUploadSection:
  def __init__(self):
    self._status_cache: tuple[float, dict] = (0.0, {})
    self._link_cache: tuple[float, dict | None] = (0.0, None)
    self.enable_item = toggle_item(lambda: tr("Enable BogPilot Log Upload"), description=lambda: tr(L.ENABLE_DESCRIPTION),
                                   initial_state=C.enabled(), callback=self._on_enable, enabled=ui_state.is_offroad)
    self.link_item = button_item(lambda: L.link_text(self._linked()), lambda: tr("UNLINK") if self._linked() else tr("LINK"),
                                 description=lambda: tr(L.LINK_DESCRIPTION), callback=self._on_link, enabled=ui_state.is_offroad)
    self.upload_item = button_item(lambda: tr("Upload"), lambda: tr("CHOOSE"),
                                   description=lambda: tr("Pick error logs, all rlogs, or one rlog. Personal data is removed first."),
                                   callback=self._on_upload, enabled=lambda: ui_state.is_offroad() and self._linked() is not None)
    self.control_item = gated_dual_button_item(lambda: tr("RESUME") if C.pause_path().exists() else tr("PAUSE"), lambda: tr("CANCEL"),
                                               left_callback=self._on_pause, right_callback=self._on_cancel)
    # tappable: DETAILS (or the comma 4 card) opens the larger live status window, which holds the screen awake
    self.status_item = button_item(lambda: tr("Status"), lambda: tr("DETAILS"),
                                   description=lambda: tr("Tap for the live upload status with each thread's step. "
                                                          "The screen stays on while that window is open."),
                                   callback=self._on_status)
    self.status_item.action_item.set_value(lambda: L.status_text(self._status()))
    self.status_window = None
    self._keyboard = Keyboard(max_text_size=12, min_text_size=8)
    self.update_visibility()

  @property
  def items(self):
    return [self.enable_item, self.link_item, self.upload_item, self.control_item, self.status_item]

  # ---- cached reads (at most once a second from the render loop)
  def _status(self) -> dict:
    t, st = self._status_cache
    if time.monotonic() - t > 1.0:
      st = C.read_status()
      self._status_cache = (time.monotonic(), st)
    return st

  def _linked(self):
    t, dev = self._link_cache
    if time.monotonic() - t > 1.0:
      dev = C.linked()
      self._link_cache = (time.monotonic(), dev)
    return dev

  def update_visibility(self) -> None:
    on = C.enabled()
    self.enable_item.action_item.set_state(on)
    for it in (self.link_item, self.upload_item, self.control_item, self.status_item):
      it.set_visible(on)

  def _return_to_developer(self) -> None:
    """Keep the comma 3X on Developer settings after a Log Upload modal closes (even if an interactive timeout
    switched MainLayout to HOME underneath the dialog), and refresh the status row right away."""
    self._status_cache = (0.0, {})
    if not gui_app.big_ui() or ui_state.started:
      return
    stack = getattr(gui_app, "_nav_stack", None)
    root = stack[0] if stack else None
    if root is not None and hasattr(root, "open_settings"):
      from openpilot.selfdrive.ui.layouts.settings.settings import PanelType
      root.open_settings(PanelType.DEVELOPER)

  # ---- callbacks
  def _on_enable(self, state: bool) -> None:
    C.set_enabled(bool(state))
    self.update_visibility()

  def _on_link(self) -> None:
    if self._linked():
      def done(res):
        if res == DialogResult.CONFIRM:
          C.request_unlink()
          self._link_cache = (0.0, None)
        self._return_to_developer()
      gui_app.push_widget(ConfirmDialog(tr("Unlink this device from the BogPilot log server?"), tr("Unlink"), callback=done))
      return
    self._keyboard.reset(min_text_size=8)
    self._keyboard.set_title(tr("Enter your invite code"), tr("8 letters and numbers, from the BogPilot team"))
    self._keyboard.set_callback(self._on_invite)
    gui_app.push_widget(self._keyboard)

  def _on_invite(self, result) -> None:
    if result != DialogResult.CONFIRM:
      self._return_to_developer()
      return
    ok = C.request_link(self._keyboard.text)
    self._keyboard.clear()
    if not ok:
      gui_app.push_widget(ConfirmDialog(tr("That invite code is not in the right format."), tr("OK"),
                                        callback=lambda _res: self._return_to_developer()))
      return
    self._return_to_developer()

  def _on_upload(self) -> None:
    def picked(res):
      if res != DialogResult.CONFIRM:
        self._return_to_developer()
        return
      kind = L.WHAT_TO_KIND.get(dlg.selection)
      if kind == "errorlogs":
        self._confirm(L.errorlogs_confirm_text(C.list_error_logs()), lambda: C.queue_upload("errorlogs"), bool(C.list_error_logs()))
      elif kind == "all_rlogs":
        segs = C.list_segments()
        self._confirm(L.all_rlogs_confirm_text(segs), lambda: C.queue_upload("all_rlogs"), bool(segs))
      elif kind == "rlog":
        self._pick_route()
      else:
        self._return_to_developer()
    dlg = MultiOptionDialog(tr("What to upload"), list(L.WHAT_OPTIONS), callback=picked)
    gui_app.push_widget(dlg)

  def _pick_route(self) -> None:
    opts = L.route_options(C.group_routes(C.list_segments()))
    if not opts:
      gui_app.push_widget(ConfirmDialog(tr("No drive logs on this device."), tr("OK"),
                                        callback=lambda _res: self._return_to_developer()))
      return
    def picked(res):
      if res == DialogResult.CONFIRM and dlg.selection in opts:
        self._pick_segment(opts[dlg.selection])
      else:
        self._return_to_developer()
    dlg = MultiOptionDialog(tr("Pick a drive"), list(opts), callback=picked)
    gui_app.push_widget(dlg)

  def _pick_segment(self, route) -> None:
    opts = L.segment_options(route)
    def picked(res):
      if res == DialogResult.CONFIRM and dlg.selection in opts:
        C.queue_upload("rlog", [opts[dlg.selection].name])
      self._return_to_developer()
    dlg = MultiOptionDialog(tr("Pick a one-minute part"), list(opts), callback=picked)
    gui_app.push_widget(dlg)

  def _confirm(self, text: str, action, possible: bool) -> None:
    if not possible:
      gui_app.push_widget(ConfirmDialog(text, tr("OK"), callback=lambda _res: self._return_to_developer()))
      return
    def done(res):
      if res == DialogResult.CONFIRM:
        action()
      self._return_to_developer()
    gui_app.push_widget(ConfirmDialog(text, tr("Upload"), rich=True, callback=done))

  def _on_status(self) -> None:
    from openpilot.selfdrive.ui.bogpilot.log_upload_status_window import LogUploadStatusWindow
    win = LogUploadStatusWindow(on_close=self._return_to_developer)
    self.status_window = win
    gui_app.push_widget(win)

  def _on_pause(self) -> None:
    C.request_pause(not C.pause_path().exists())

  def _on_cancel(self) -> None:
    def done(res):
      if res == DialogResult.CONFIRM:
        C.request_cancel()
      self._return_to_developer()
    gui_app.push_widget(ConfirmDialog(tr("Cancel the current upload?"), tr("Cancel upload"), tr("Keep going"), callback=done))
