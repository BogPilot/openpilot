from openpilot.common.params import Params
from openpilot.selfdrive.ui.widgets.ssh_key import ssh_key_item
from openpilot.selfdrive.ui import jetlink_ui
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.list_view import text_item, toggle_item
from openpilot.selfdrive.ui.bogpilot.gated_actions import MINUS, PLUS, gated_value_step_item
from openpilot.selfdrive.ui.bogpilot.nesting import indent_under
from openpilot.selfdrive.ui.bogpilot import menu_locks, onroad_policy
from openpilot.system.ui.widgets.scroller_tici import Scroller
from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.widgets import DialogResult
from openpilot.selfdrive.ui.bogpilot.log_upload_panel import LogUploadSection

# Description constants
DESCRIPTIONS = {
  'enable_adb': tr_noop(
    "ADB (Android Debug Bridge) allows connecting to your device over USB or over the network. " +
    "See https://docs.comma.ai/how-to/connect-to-comma for more info."
  ),
  'ssh_key': tr_noop(
    "Warning: This grants SSH access to all public keys in your GitHub settings. Never enter a GitHub username " +
    "other than your own. A comma employee will NEVER ask you to add their GitHub username."
  ),
  'alpha_longitudinal': tr_noop(
    "<b>WARNING: openpilot longitudinal control is in alpha for this car and may disable Automatic Emergency Braking (AEB).</b><br><br>" +
    "On this car, openpilot defaults to the car's built-in ACC instead of openpilot's longitudinal control. " +
    "Enable this to switch to openpilot longitudinal control. Enabling Experimental mode is recommended when enabling openpilot longitudinal control alpha. " +
    "Changing this setting will restart openpilot if the car is powered on."
  ),
}


JETLINK_STEP_WIDTH = 150
JETLINK_VALUE_WIDTH = 560   # the longest label, "USB computer or Android"


class DeveloperLayout(Widget):
  def __init__(self):
    super().__init__()
    self._params = Params()
    self._is_release = self._params.get_bool("IsReleaseBranch")

    # Build items and keep references for callbacks/state updates
    self._adb_toggle = toggle_item(
      lambda: tr("Enable ADB"),
      description=lambda: tr(DESCRIPTIONS["enable_adb"]),
      initial_state=self._params.get_bool("AdbEnabled"),
      callback=self._on_enable_adb,
      enabled=ui_state.is_offroad,
    )

    # SSH enable toggle + SSH key management
    self._ssh_toggle = toggle_item(
      lambda: tr("Enable SSH"),
      description="",
      initial_state=self._params.get_bool("SshEnabled"),
      callback=self._on_enable_ssh,
    )
    self._ssh_keys = ssh_key_item(lambda: tr("SSH Keys"), description=lambda: tr(DESCRIPTIONS["ssh_key"]))

    # Jetlink (comma 3X and comma 4): the same row, words and onroad rule in both panels (selfdrive/ui/jetlink_ui.py).
    # A mode picker, [-] [Off | USB computer or Android | iPhone] [+]. It can be changed with the car on too (onroad_policy REBOOT
    # class: saved at once, the reboot prompt once per visit, takes effect after the car restarts); turning the link on or off is
    # refused while engaged (the row re-checks at the write).
    self._jetlink = jetlink_ui.ModeRow(self._params, onroad_policy.editor("", "JetlinkLink"),
                                       engaged=lambda: onroad_policy.state().engaged(),
                                       on_change=lambda old, new: onroad_policy.row_changed("JetlinkLink", "jetlink_developer", old=old, new=new))
    self._jetlink_mode = gated_value_step_item(
      lambda: tr(jetlink_ui.TITLE),
      lambda: jetlink_ui.description(self._params),
      lambda: tr(self._jetlink.label),
      on_minus=lambda: self._on_jetlink(-1),
      on_plus=lambda: self._on_jetlink(1),
      minus=MINUS,
      plus=PLUS,
      selected_index=1,
      selected_source=lambda: 1,   # the highlight stays on the value
      button_widths=[JETLINK_STEP_WIDTH, JETLINK_VALUE_WIDTH, JETLINK_STEP_WIDTH],
      enabled=onroad_policy.editor("", "JetlinkLink"),
    )
    # The note under it while the car is on: a change takes effect after the car restarts (or why a tap was refused)
    self._jetlink_note = menu_locks.note_row(lambda: jetlink_ui.onroad_note(onroad_policy.is_started(), self._jetlink),
                                             "Jetlink change")
    # Read-only "Big model: <name>, <state>" under it, shown only while the mode is not Off (read from the row, not from a param each frame)
    self._jetlink_model = text_item(lambda: tr(jetlink_ui.MODEL_TITLE), lambda: jetlink_ui.model_value())
    # Early warp (on by default on this test branch): JetlinkEarlyWarp, read when Jetlink next joins; car off only
    self._jetlink_warp = toggle_item(
      lambda: tr(jetlink_ui.WARP_TITLE),
      description=lambda: tr(jetlink_ui.WARP_HELP),
      initial_state=jetlink_ui.warp_on(self._params),
      callback=self._on_jetlink_warp,
      enabled=onroad_policy.editor("", "JetlinkEarlyWarp"),
    )
    indent_under(self._jetlink_mode, self._jetlink_note, self._jetlink_model, self._jetlink_warp)
    self._jetlink_model.set_visible(lambda: self._jetlink.on)
    self._jetlink_warp.set_visible(lambda: self._jetlink.on)

    self._joystick_toggle = toggle_item(
      lambda: tr("Joystick Debug Mode"),
      description="",
      initial_state=self._params.get_bool("JoystickDebugMode"),
      callback=self._on_joystick_debug_mode,
      enabled=ui_state.is_offroad,
    )

    self._long_maneuver_toggle = toggle_item(
      lambda: tr("Longitudinal Maneuver Mode"),
      description="",
      initial_state=self._params.get_bool("LongitudinalManeuverMode"),
      callback=self._on_long_maneuver_mode,
    )

    self._lat_maneuver_toggle = toggle_item(
      lambda: tr("Lateral Maneuver Mode"),
      description="",
      initial_state=self._params.get_bool("LateralManeuverMode"),
      callback=self._on_lat_maneuver_mode,
    )

    self._alpha_long_toggle = toggle_item(
      lambda: tr("openpilot Longitudinal Control (Alpha)"),
      description=lambda: tr(DESCRIPTIONS["alpha_longitudinal"]),
      initial_state=self._params.get_bool("AlphaLongitudinalEnabled"),
      callback=self._on_alpha_long_enabled,
      enabled=lambda: not ui_state.engaged,
    )

    self._ui_debug_toggle = toggle_item(
      lambda: tr("UI Debug Mode"),
      description="",
      initial_state=self._params.get_bool("ShowDebugInfo"),
      callback=self._on_enable_ui_debug,
    )
    self._on_enable_ui_debug(self._params.get_bool("ShowDebugInfo"))

    # BogPilot Log Upload (off by default, offroad only); the comma 4 shows the same rows as cards
    self._log_upload = LogUploadSection()

    self._scroller = Scroller([
      self._adb_toggle,
      self._ssh_toggle,
      self._ssh_keys,
      self._jetlink_mode,
      self._jetlink_note,
      self._jetlink_model,
      self._jetlink_warp,
      self._joystick_toggle,
      self._long_maneuver_toggle,
      self._lat_maneuver_toggle,
      self._alpha_long_toggle,
      self._ui_debug_toggle,
      *self._log_upload.items,
    ], line_separator=True, spacing=0)

    # Toggles should be not available to change in onroad state
    ui_state.add_offroad_transition_callback(self._update_toggles)

  def _render(self, rect):
    self._scroller.render(rect)

  def show_event(self):
    super().show_event()
    onroad_policy.new_visit()   # the reboot prompt for a Jetlink change is deferred until leaving the panel
    self._scroller.show_event()
    self._update_toggles()

  def hide_event(self):
    super().hide_event()
    onroad_policy.flush_visit()

  def _update_toggles(self):
    ui_state.update_params()
    self._log_upload.update_visibility()

    # Hide non-release toggles on release builds
    # TODO: we can do an onroad cycle, but alpha long toggle requires a deinit function to re-enable radar and not fault
    for item in (self._joystick_toggle, self._long_maneuver_toggle, self._lat_maneuver_toggle, self._alpha_long_toggle):
      item.set_visible(not self._is_release)

    # CP gating
    if ui_state.CP is not None:
      alpha_avail = ui_state.CP.alphaLongitudinalAvailable
      if not alpha_avail or self._is_release:
        self._alpha_long_toggle.set_visible(False)
        self._params.remove("AlphaLongitudinalEnabled")
      else:
        self._alpha_long_toggle.set_visible(True)

      long_man_enabled = ui_state.has_longitudinal_control and ui_state.is_offroad()
      self._long_maneuver_toggle.action_item.set_enabled(long_man_enabled)
      self._lat_maneuver_toggle.action_item.set_enabled(ui_state.is_offroad())
    else:
      self._long_maneuver_toggle.action_item.set_enabled(False)
      self._lat_maneuver_toggle.action_item.set_enabled(False)
      self._alpha_long_toggle.set_visible(False)

    # TODO: make a param control list item so we don't need to manage internal state as much here
    # refresh toggles from params to mirror external changes
    self._jetlink.refresh()
    self._jetlink_warp.action_item.set_state(jetlink_ui.warp_on(self._params))
    for key, item in (
      ("AdbEnabled", self._adb_toggle),
      ("SshEnabled", self._ssh_toggle),
      ("JoystickDebugMode", self._joystick_toggle),
      ("LongitudinalManeuverMode", self._long_maneuver_toggle),
      ("LateralManeuverMode", self._lat_maneuver_toggle),
      ("AlphaLongitudinalEnabled", self._alpha_long_toggle),
      ("ShowDebugInfo", self._ui_debug_toggle),
    ):
      item.action_item.set_state(self._params.get_bool(key))

  def _on_enable_ui_debug(self, state: bool):
    self._params.put_bool("ShowDebugInfo", state, block=True)
    gui_app.set_show_touches(state)
    gui_app.set_show_fps(state)

  def _on_jetlink(self, delta: int):
    self._jetlink.step(delta)

  def _on_jetlink_warp(self, on: bool):
    old = jetlink_ui.warp_on(self._params)
    self._params.put_bool(jetlink_ui.WARP_KEY, bool(on))
    onroad_policy.row_changed("JetlinkEarlyWarp", "jetlink_developer", old=old, new=bool(on))

  def _on_enable_adb(self, state: bool):
    self._params.put_bool("AdbEnabled", state, block=True)

  def _on_enable_ssh(self, state: bool):
    self._params.put_bool("SshEnabled", state, block=True)

  def _on_joystick_debug_mode(self, state: bool):
    self._params.put_bool("JoystickDebugMode", state, block=True)
    self._params.put_bool("LongitudinalManeuverMode", False, block=True)
    self._long_maneuver_toggle.action_item.set_state(False)
    self._params.put_bool("LateralManeuverMode", False, block=True)
    self._lat_maneuver_toggle.action_item.set_state(False)

  def _on_long_maneuver_mode(self, state: bool):
    self._params.put_bool("LongitudinalManeuverMode", state, block=True)
    self._params.put_bool("JoystickDebugMode", False, block=True)
    self._joystick_toggle.action_item.set_state(False)
    self._params.put_bool("LateralManeuverMode", False, block=True)
    self._lat_maneuver_toggle.action_item.set_state(False)

  def _on_lat_maneuver_mode(self, state: bool):
    self._params.put_bool("LateralManeuverMode", state, block=True)
    self._params.put_bool("ExperimentalMode", False, block=True)
    self._params.put_bool("JoystickDebugMode", False, block=True)
    self._joystick_toggle.action_item.set_state(False)
    self._params.put_bool("LongitudinalManeuverMode", False, block=True)
    self._long_maneuver_toggle.action_item.set_state(False)

  def _on_alpha_long_enabled(self, state: bool):
    if state:
      def confirm_callback(result: DialogResult):
        if result == DialogResult.CONFIRM:
          self._params.put_bool("AlphaLongitudinalEnabled", True, block=True)
          self._params.put_bool("OnroadCycleRequested", True, block=True)
          self._update_toggles()
        else:
          self._alpha_long_toggle.action_item.set_state(False)

      # show confirmation dialog
      content = (f"<h1>{self._alpha_long_toggle.title}</h1><br>" +
                 f"<p>{self._alpha_long_toggle.description}</p>")

      dlg = ConfirmDialog(content, tr("Enable"), rich=True, callback=confirm_callback)
      gui_app.push_widget(dlg)

    else:
      self._params.put_bool("AlphaLongitudinalEnabled", False, block=True)
      self._params.put_bool("OnroadCycleRequested", True, block=True)
      self._update_toggles()
