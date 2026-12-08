import time

import pyray as rl
import openpilot.cereal.messaging as messaging
from openpilot.selfdrive.ui.mici.layouts.home import MiciHomeLayout
from openpilot.selfdrive.ui.mici.layouts.settings.settings import SettingsLayout
from openpilot.selfdrive.ui.mici.layouts.offroad_alerts import MiciOffroadAlerts
from openpilot.selfdrive.ui.mici.onroad.augmented_road_view import AugmentedRoadView
from openpilot.selfdrive.ui.bogpilot.reverse_camera import ReverseCameraController, enabled_from, is_stock_reverse_gear_screen, read_gear
from openpilot.selfdrive.ui.bogpilot import comma_consent as comma_consent_ui
from openpilot.selfdrive.ui.ui_state import device, ui_state
from openpilot.selfdrive.ui.mici.layouts.onboarding import OnboardingWindow
from openpilot.selfdrive.ui.body.layouts.onroad import BodyLayout
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.scroller import Scroller
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.scroll_panel2 import MIN_DRAG_PIXELS
from openpilot.selfdrive.ui.onroad.bogpilot.c4_layout import TAP_DRAG_PX


ONROAD_DELAY = 2.5  # seconds


class MiciMainLayout(Scroller):
  def __init__(self):
    super().__init__(snap_items=True, spacing=0, pad=0, scroll_indicator=False, edge_shadows=False)

    self._pm = messaging.PubMaster(['bookmarkButton', 'userBookmark'])

    self._prev_onroad = False
    self._prev_standstill = False
    self._onroad_time_delay: float | None = None
    self._setup = False

    # BogPilot: driver camera while reversing (0.9.7 DriverCamera), same controller as the comma 3X layout
    self._reverse = ReverseCameraController()
    self._reverse_view = None
    self._reverse_active = False
    self._visual_store = None

    # Initialize widgets
    self._home_layout = MiciHomeLayout()
    self._alerts_layout = MiciOffroadAlerts()
    self._settings_layout = SettingsLayout()
    self._car_onroad_layout = AugmentedRoadView(bookmark_callback=self._on_bookmark_clicked)
    self._body_onroad_layout = BodyLayout()

    # Initialize widget rects
    for widget in (self._home_layout, self._alerts_layout, self._settings_layout,
                   self._car_onroad_layout, self._body_onroad_layout):
      # TODO: set parent rect and use it if never passed rect from render (like in Scroller)
      widget.set_rect(rl.Rectangle(0, 0, gui_app.width, gui_app.height))

    self._scroller.add_widgets([
      self._alerts_layout,
      self._home_layout,
      self._car_onroad_layout,
      self._body_onroad_layout,
    ])
    self._scroller.set_reset_scroll_at_show(False)

    # comma 4: a press that starts on the personality or record button needs a longer drag than the stock 12 px to turn
    # into a page swipe (a fingertip landing near the screen edge shifts more than that)
    self._scroller.scroll_panel.set_drag_threshold(self._drag_threshold)

    # Disable scrolling when onroad is interacting with bookmark
    self._scroller.set_scrolling_enabled(lambda: not self._car_onroad_layout.is_swiping_left())

    # Set callbacks
    self._setup_callbacks()

    gui_app.add_nav_stack_tick(self._handle_transitions)
    # BogPilot: ask before anything goes to the paired comma account (offroad, nothing else open)
    gui_app.add_nav_stack_tick(lambda: comma_consent_ui.prompt_tick(self))
    gui_app.push_widget(self)

    # Start onboarding if terms or training not completed, make sure to push after self
    self._onboarding_window = OnboardingWindow(lambda: gui_app.pop_widgets_to(self))
    if not self._onboarding_window.completed:
      gui_app.push_widget(self._onboarding_window)

    # initialize correct onroad layout
    self._on_body_changed()

  @property
  def _onroad_layout(self) -> Widget:
    # For scroll_to
    return self._body_onroad_layout if ui_state.is_body else self._car_onroad_layout

  def _setup_callbacks(self):
    self._alerts_layout.set_enabled(lambda: self.enabled)
    self._alerts_layout.set_pairing_callback(self._settings_layout.show_pairing)
    self._home_layout.set_callbacks(
      on_settings=lambda: gui_app.push_widget(self._settings_layout),
      on_alerts=lambda: self._scroll_to(self._alerts_layout),
      alert_count_callback=self._alerts_layout.active_alerts,
      alert_icon_callback=self._alerts_layout.highest_severity_icon,
    )
    for layout in (self._car_onroad_layout, self._body_onroad_layout):
      layout.set_click_callback(lambda: self._scroll_to(self._home_layout))

    device.add_interactive_timeout_callback(self._on_interactive_timeout)
    ui_state.add_on_body_changed_callbacks(self._on_body_changed)

  def _drag_threshold(self, press_pos) -> float:
    if ui_state.started and not ui_state.is_body and self._car_onroad_layout.in_tap_zone((press_pos.x, press_pos.y)):
      return TAP_DRAG_PX
    return MIN_DRAG_PIXELS

  def _scroll_to(self, layout: Widget):
    layout_x = int(layout.rect.x)
    self._scroller.scroll_to(layout_x, smooth=True)

  def _update_state(self):
    super()._update_state()
    # TODO: Hack to run alert updates while not in view. Add a nav stack tick?
    self._alerts_layout._update_state()

  def _render(self, _):
    if not self._setup:
      if self._alerts_layout.active_alerts() > 0:
        self._scroller.scroll_to(self._alerts_layout.rect.x)
      else:
        self._scroller.scroll_to(self._rect.width)
      self._setup = True

    if self._update_reverse_camera():
      # 0.9.7: driver view full screen, touches ignored (the scroller is not rendered, so it sees none); onroad view resumes on exit
      self._reverse_view.render(self._rect)
      # Stock alerts stay over the cabin view (audio is soundd, untouched), except the informational
      # reverseGear/permanent screen the driver camera replaces; disable / no-entry reverseGear alerts still show.
      if not is_stock_reverse_gear_screen(ui_state.sm):
        self._car_onroad_layout._alert_renderer.render(self._rect)
      return

    # Render
    super()._render(self._rect)

  def _update_reverse_camera(self) -> bool:
    if self._visual_store is None:
      from openpilot.common.bogpilot_store import ParamStore
      self._visual_store = ParamStore(cache_ttl=2.0)
    # Only while this layout is the screen being shown (not under settings or another page pushed on top) and not body
    showing = ui_state.started and not ui_state.is_body and gui_app.get_active_widget() is self
    in_reverse, fresh = read_gear(ui_state.sm, time.monotonic())
    active = self._reverse.update(showing, enabled_from(self._visual_store), in_reverse, fresh)
    if active and not self._reverse_active:
      if self._reverse_view is None:
        from openpilot.selfdrive.ui.mici.onroad.reverse_camera_view import MiciReverseDriverCameraView
        self._reverse_view = MiciReverseDriverCameraView()
        self._reverse_view.set_rect(rl.Rectangle(0, 0, gui_app.width, gui_app.height))
      self._reverse_view.show_event()
    elif self._reverse_active and not active:
      self._reverse_view.hide_event()
    self._reverse_active = active
    return active

  def _handle_transitions(self):
    # Don't pop if onboarding
    if gui_app.widget_in_stack(self._onboarding_window):
      return

    if ui_state.started != self._prev_onroad:
      self._prev_onroad = ui_state.started

      # onroad: after delay, pop nav stack and scroll to onroad
      # offroad: immediately scroll to home, but don't pop nav stack (can stay in settings)
      if ui_state.started:
        self._onroad_time_delay = rl.get_time()
      else:
        self._scroll_to(self._home_layout)

    # FIXME: these two pops can interrupt user interacting in the settings
    if self._onroad_time_delay is not None and rl.get_time() - self._onroad_time_delay >= ONROAD_DELAY:
      gui_app.pop_widgets_to(self, lambda: self._scroll_to(self._onroad_layout))
      self._onroad_time_delay = None

    # When car leaves standstill, pop nav stack and scroll to onroad
    CS = ui_state.sm["carState"]
    if not CS.standstill and self._prev_standstill:
      gui_app.pop_widgets_to(self, lambda: self._scroll_to(self._onroad_layout))
    self._prev_standstill = CS.standstill

  def _on_interactive_timeout(self):
    # Don't pop if onboarding
    if gui_app.widget_in_stack(self._onboarding_window):
      return

    if ui_state.started:
      # Don't pop if at standstill
      if not ui_state.sm["carState"].standstill:
        gui_app.pop_widgets_to(self, lambda: self._scroll_to(self._onroad_layout))
    else:
      # Screen turns off on timeout offroad, so pop immediately without animation
      gui_app.pop_widgets_to(self, instant=True)
      self._scroll_to(self._home_layout)

  def _on_bookmark_clicked(self):
    for service in ('bookmarkButton', 'userBookmark'):
      msg = messaging.new_message(service, valid=True)
      self._pm.send(service, msg)

  def _on_body_changed(self):
    self._car_onroad_layout.set_visible(not ui_state.is_body)
    self._body_onroad_layout.set_visible(bool(ui_state.is_body))
