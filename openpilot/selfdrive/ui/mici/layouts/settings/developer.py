from collections.abc import Callable

import pyray as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.system.ui.widgets.scroller import NavScroller
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, BigToggle, BigParamControl, BigCircleParamControl, GreyBigButton
from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog, BigInputDialog, BigConfirmationCircleButton
from openpilot.system.ui.lib.application import gui_app
from openpilot.selfdrive.ui.layouts.settings.common import restart_needed_callback
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui import jetlink_ui
from openpilot.selfdrive.ui.bogpilot import onroad_policy
from openpilot.selfdrive.ui.widgets.ssh_key import SshKeyFetcher
from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.log_upload_page import LogUploadPageMici
from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import LiveCard


class JetlinkModeButton(BigButton):
  """The Jetlink row on the comma 4: one card whose value is the mode (off, USB computer or Android, iPhone, or Wi-Fi when it was set
  over SSH). A tap goes to the next mode and Off after iPhone, like the other multi-choice cards; the pills at the right light the
  mode (none for Wi-Fi). With the car on a tap is saved at once and takes effect after the car restarts; turning the link on or off
  is refused while engaged (jetlink_ui.ModeRow re-checks at the write)."""

  def __init__(self, row: jetlink_ui.ModeRow):
    super().__init__("jetlink", row.label.lower())
    self._row = row

  def _load_images(self):
    super()._load_images()
    self._txt_enabled_pill = gui_app.texture("icons_mici/buttons/toggle_pill_enabled.png", 84, 66)
    self._txt_disabled_pill = gui_app.texture("icons_mici/buttons/toggle_pill_disabled.png", 84, 66)

  def refresh(self) -> None:
    self._row.refresh()
    self.set_value(self._row.label.lower())

  def _handle_mouse_release(self, mouse_pos):
    super()._handle_mouse_release(mouse_pos)
    self._row.cycle()
    self.set_value(self._row.label.lower())

  def _draw_content(self, btn_y: float):
    super()._draw_content(btn_y)
    x = self._rect.x + self._rect.width - self._txt_enabled_pill.width
    for i, mode in enumerate(jetlink_ui.PICKABLE):
      pill = self._txt_enabled_pill if self._row.mode == mode else self._txt_disabled_pill
      rl.draw_texture_ex(pill, (x, btn_y + 35 * i), 0, 1.0, rl.WHITE)


class AlphaLongConfirmPage(NavScroller):
  def __init__(self, on_confirm: Callable[[], None]):
    super().__init__()

    accept = BigConfirmationCircleButton("enable alpha\nlongitudinal",
                                         gui_app.texture("icons_mici/setup/driver_monitoring/dm_check.png", 64, 64),
                                         lambda: self.dismiss(on_confirm))

    self._scroller.add_widgets([
      GreyBigButton("enabling alpha longitudinal", "scroll to continue",
                    gui_app.texture("icons_mici/setup/warning.png", 64, 64)),
      GreyBigButton("", "WARNING: alpha longitudinal control may disable Automatic Emergency Braking (AEB)"),
      GreyBigButton("", "On this car, openpilot defaults to the stock system's built-in ACC."),
      GreyBigButton("", "Enabling this will switch to openpilot longitudinal control."),
      GreyBigButton("", "Using Experimental mode is recommended with openpilot longitudinal control alpha."),
      GreyBigButton("", "Changing this setting will restart openpilot if the car is powered on."),
      accept,
    ])


class DeveloperLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()
    self._ssh_fetcher = SshKeyFetcher(ui_state.params)

    def github_username_callback(username: str):
      if username:
        self._ssh_keys_btn.set_value("Loading...")
        self._ssh_keys_btn.set_enabled(False)

        def on_response(error):
          self._ssh_keys_btn.set_enabled(True)
          if error is None:
            self._ssh_keys_btn.set_value(username)
          else:
            self._ssh_keys_btn.set_value("Not set")
            gui_app.push_widget(BigDialog("", error))

        self._ssh_fetcher.fetch(username, on_response)
      else:
        self._ssh_fetcher.clear()
        self._ssh_keys_btn.set_value("Not set")

    def ssh_keys_callback():
      github_username = ui_state.params.get("GithubUsername") or ""
      dlg = BigInputDialog("enter GitHub username...", github_username, minimum_length=0, confirm_callback=github_username_callback)
      if not system_time_valid():
        dlg = BigDialog("", "Please connect to Wi-Fi to fetch your key.")
        gui_app.push_widget(dlg)
        return
      gui_app.push_widget(dlg)

    txt_ssh = gui_app.texture("icons_mici/settings/developer/ssh.png", 56, 64)
    github_username = ui_state.params.get("GithubUsername") or ""
    self._ssh_keys_btn = BigButton("SSH keys", "Not set" if not github_username else github_username, icon=txt_ssh)
    self._ssh_keys_btn.set_click_callback(ssh_keys_callback)

    # adb, ssh, ssh keys, debug mode, joystick debug mode, longitudinal maneuver mode, ip address
    # ******** Main Scroller ********
    self._adb_toggle = BigCircleParamControl(gui_app.texture("icons_mici/adb_short.png", 82, 82), "AdbEnabled", icon_offset=(0, 12))
    self._ssh_toggle = BigCircleParamControl(gui_app.texture("icons_mici/ssh_short.png", 82, 82), "SshEnabled", icon_offset=(0, 12))
    # Jetlink (comma 3X and comma 4): the same row, rule and onroad gate in both panels (selfdrive/ui/jetlink_ui.py)
    self._jetlink = jetlink_ui.ModeRow(ui_state.params, onroad_policy.editor("", "JetlinkLink"),
                                       engaged=lambda: onroad_policy.state().engaged(),
                                       on_change=lambda old, new: onroad_policy.row_changed("JetlinkLink", "jetlink_developer", old=old, new=new),
                                       defer_write=True)
    self._jetlink_mode = JetlinkModeButton(self._jetlink)
    # "takes effect after restart" card under it while the car is on (or why a tap was refused)
    self._jetlink_note = GreyBigButton("", "")
    self._jetlink_note.set_visible(lambda: jetlink_ui.onroad_note(onroad_policy.is_started(), self._jetlink) is not None)
    # Read-only "big model" card under it (the 3X row's words, jetlink_ui.model_value), shown only while the mode is not off.
    # Its text is set from the shared once-a-second status read, only while it shows.
    self._jetlink_model = GreyBigButton(jetlink_ui.MODEL_TITLE.lower(), "")
    self._jetlink_model.set_visible(lambda: self._jetlink.on)
    # Early warp switch (JetlinkEarlyWarp, on by default on this test branch), shown only while the mode is not off; with the car on
    # it is saved at once and applies the next time the car starts
    self._jetlink_warp = BigToggle(jetlink_ui.WARP_TITLE.lower(), initial_state=jetlink_ui.warp_on(ui_state.params),
                                   toggle_callback=self._on_jetlink_warp)
    self._jetlink_warp.set_visible(lambda: self._jetlink.on)
    self._joystick_toggle = BigToggle("joystick debug mode",
                                      initial_state=ui_state.params.get_bool("JoystickDebugMode"),
                                      toggle_callback=self._on_joystick_debug_mode)
    self._long_maneuver_toggle = BigToggle("longitudinal maneuver mode",
                                           initial_state=ui_state.params.get_bool("LongitudinalManeuverMode"),
                                           toggle_callback=self._on_long_maneuver_mode)
    self._lat_maneuver_toggle = BigToggle("lateral maneuver mode",
                                          initial_state=ui_state.params.get_bool("LateralManeuverMode"),
                                          toggle_callback=self._on_lat_maneuver_mode)
    self._alpha_long_toggle = BigToggle("alpha longitudinal",
                                        initial_state=ui_state.params.get_bool("AlphaLongitudinalEnabled"),
                                        toggle_callback=self._on_alpha_long_enabled)
    self._debug_mode_toggle = BigParamControl("ui debug mode", "ShowDebugInfo",
                                              toggle_callback=lambda checked: (gui_app.set_show_touches(checked),
                                                                               gui_app.set_show_fps(checked)))

    # BogPilot Log Upload: the 3X Developer rows as a page of cards (off by default, offroad only)
    self._log_upload_page = LogUploadPageMici()
    log_upload_on = self._log_upload_page.section.enable_item.action_item.get_state   # in memory, no file read
    self._log_upload_btn = LiveCard(lambda: "BogPilot Log Upload", lambda: "on" if log_upload_on() else "off",
                                    on_tap=lambda: gui_app.push_widget(self._log_upload_page))

    self._scroller.add_widgets([
      self._adb_toggle,
      self._ssh_toggle,
      self._ssh_keys_btn,
      self._jetlink_mode,
      self._jetlink_note,
      self._jetlink_model,
      self._jetlink_warp,
      self._joystick_toggle,
      self._long_maneuver_toggle,
      self._lat_maneuver_toggle,
      self._alpha_long_toggle,
      self._debug_mode_toggle,
      self._log_upload_btn,
    ])

    # Toggle lists
    self._refresh_toggles = (
      ("AdbEnabled", self._adb_toggle),
      ("SshEnabled", self._ssh_toggle),
      ("JoystickDebugMode", self._joystick_toggle),
      ("LongitudinalManeuverMode", self._long_maneuver_toggle),
      ("LateralManeuverMode", self._lat_maneuver_toggle),
      ("AlphaLongitudinalEnabled", self._alpha_long_toggle),
      ("ShowDebugInfo", self._debug_mode_toggle),
    )
    onroad_blocked_toggles = (self._adb_toggle, self._joystick_toggle)
    release_blocked_toggles = (self._joystick_toggle, self._long_maneuver_toggle, self._lat_maneuver_toggle, self._alpha_long_toggle)
    engaged_blocked_toggles = (self._long_maneuver_toggle, self._lat_maneuver_toggle, self._alpha_long_toggle)

    # Hide non-release toggles on release builds
    for item in release_blocked_toggles:
      item.set_visible(not ui_state.is_release)

    # Disable toggles that require offroad
    for item in onroad_blocked_toggles:
      item.set_enabled(lambda: ui_state.is_offroad())

    # Disable toggles that require not engaged
    for item in engaged_blocked_toggles:
      item.set_enabled(lambda: not ui_state.engaged)

    # Set initial state
    if ui_state.params.get_bool("ShowDebugInfo"):
      gui_app.set_show_touches(True)
      gui_app.set_show_fps(True)

    ui_state.add_offroad_transition_callback(self._update_toggles)

  def _update_state(self):
    super()._update_state()
    self._ssh_fetcher.update()
    if self._jetlink_model.is_visible:
      self._jetlink_model.set_value(jetlink_ui.model_value())
    note = jetlink_ui.onroad_note(onroad_policy.is_started(), self._jetlink)
    if note is not None:
      self._jetlink_note.set_value(note.short.lower() if self._jetlink.refused else "jetlink takes effect after the car restarts")

  def show_event(self):
    super().show_event()
    onroad_policy.new_visit()   # the reboot prompt and JetlinkLink write are deferred until leaving the panel
    self._update_toggles()

  def hide_event(self):
    super().hide_event()
    self._jetlink.commit()
    onroad_policy.flush_visit()

  def _update_toggles(self):
    ui_state.update_params()

    # CP gating
    if ui_state.CP is not None:
      alpha_avail = ui_state.CP.alphaLongitudinalAvailable
      if not alpha_avail or ui_state.is_release:
        self._alpha_long_toggle.set_visible(False)
        ui_state.params.remove("AlphaLongitudinalEnabled")
      else:
        self._alpha_long_toggle.set_visible(True)

      long_man_enabled = ui_state.has_longitudinal_control and ui_state.is_offroad()
      self._long_maneuver_toggle.set_enabled(long_man_enabled)
      self._lat_maneuver_toggle.set_enabled(ui_state.is_offroad())
    else:
      self._long_maneuver_toggle.set_enabled(False)
      self._lat_maneuver_toggle.set_enabled(False)
      self._alpha_long_toggle.set_visible(False)

    # Refresh toggles from params to mirror external changes
    self._jetlink_mode.refresh()
    for key, item in self._refresh_toggles:
      item.set_checked(ui_state.params.get_bool(key))
    self._jetlink_warp.set_checked(jetlink_ui.warp_on(ui_state.params))   # unset counts as on (the key's default), as on the 3X

  def _on_jetlink_warp(self, on: bool):
    old = jetlink_ui.warp_on(ui_state.params)
    ui_state.params.put_bool(jetlink_ui.WARP_KEY, bool(on))
    onroad_policy.row_changed("JetlinkEarlyWarp", "jetlink_developer", old=old, new=bool(on))

  def _on_joystick_debug_mode(self, state: bool):
    ui_state.params.put_bool("JoystickDebugMode", state, block=True)
    ui_state.params.put_bool("LongitudinalManeuverMode", False, block=True)
    self._long_maneuver_toggle.set_checked(False)
    ui_state.params.put_bool("LateralManeuverMode", False, block=True)
    self._lat_maneuver_toggle.set_checked(False)

  def _on_long_maneuver_mode(self, state: bool):
    ui_state.params.put_bool("LongitudinalManeuverMode", state, block=True)
    ui_state.params.put_bool("JoystickDebugMode", False, block=True)
    self._joystick_toggle.set_checked(False)
    ui_state.params.put_bool("LateralManeuverMode", False, block=True)
    self._lat_maneuver_toggle.set_checked(False)
    restart_needed_callback()

  def _on_lat_maneuver_mode(self, state: bool):
    ui_state.params.put_bool("LateralManeuverMode", state, block=True)
    ui_state.params.put_bool("ExperimentalMode", False, block=True)
    ui_state.params.put_bool("JoystickDebugMode", False, block=True)
    self._joystick_toggle.set_checked(False)
    ui_state.params.put_bool("LongitudinalManeuverMode", False, block=True)
    self._long_maneuver_toggle.set_checked(False)
    restart_needed_callback()

  def _on_alpha_long_enabled(self, state: bool):
    def do_toggle(_state: bool):
      ui_state.params.put_bool("AlphaLongitudinalEnabled", _state, block=True)
      restart_needed_callback()
      self._update_toggles()

    if state:
      # Don't show enabled state until confirm
      self._alpha_long_toggle.set_checked(False)
      gui_app.push_widget(AlphaLongConfirmPage(lambda: do_toggle(True)))
    else:
      do_toggle(False)
