import os
import raylib_nb as rl
from collections.abc import Callable
from typing import Union

from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.system.ui.widgets.scroller import NavRawScrollPanel, NavScroller
from openpilot.selfdrive.ui.mici.widgets.info import InfoLayoutMici
from openpilot.selfdrive.ui.mici.widgets.button import BigButton, BigCircleButton
from openpilot.selfdrive.ui.mici.widgets.dialog import BigDialog, BigDialogBase, BigConfirmationDialog
from openpilot.selfdrive.ui.mici.onroad.cabin_camera_dialog import CabinCameraDialog
from openpilot.selfdrive.ui.mici.layouts.onboarding import TrainingGuide, TermsPage
from openpilot.system.ui.lib.application import gui_app, FontWeight, TextAlignment, TextAlignmentVertical
from openpilot.selfdrive.ui.ui_state import device, ui_state
from openpilot.system.bogpilot import clear_account
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.label import UnifiedLabel
from openpilot.system.ui.widgets.html_render import HtmlRenderer


class ReviewTermsPage(TermsPage, NavScroller):
  """TermsPage with NavWidget swipe-to-dismiss for reviewing in device settings."""
  def __init__(self):
    super().__init__(on_accept=self.dismiss, on_decline=self.dismiss)
    self._terms_header.set_visible(False)
    self._must_accept_card.set_visible(False)
    self._accept_button.set_visible(False)
    self._decline_button.set_visible(False)


class ReviewTrainingGuide(TrainingGuide):
  def show_event(self):
    super().show_event()
    device.set_override_interactive_timeout(300)

  def hide_event(self):
    super().hide_event()
    device.set_override_interactive_timeout(None)
    ui_state.params.put_bool("IsDriverViewEnabled", False)


class MiciFccModal(NavRawScrollPanel):
  def __init__(self, file_path: str | None = None, text: str | None = None):
    super().__init__()
    self._content = HtmlRenderer(file_path=file_path, text=text)
    self._fcc_logo = gui_app.texture("icons_mici/settings/device/fcc_logo.png", 76, 64)

  def _render(self, rect: rl.Rectangle):
    content_height = self._content.get_total_height(int(rect.width))
    content_height += self._fcc_logo.height + 20

    scroll_content_rect = rl.Rectangle(rect.x, rect.y, rect.width, content_height)
    scroll_offset = round(self._scroll_panel.update(rect, scroll_content_rect.height))

    fcc_pos = rl.Vector2(rect.x + 20, rect.y + 20 + scroll_offset)

    scroll_content_rect.y += scroll_offset + self._fcc_logo.height + 20
    self._content.render(scroll_content_rect)

    rl.draw_texture_ex(self._fcc_logo, fcc_pos, 0.0, 1.0, rl.WHITE)


def _engaged_confirmation_click(callback: Callable, action_text: str, icon: rl.Texture, exit_on_confirm: bool = True, red: bool = False):
  if not ui_state.engaged:
    def confirm_callback():
      # Check engaged again in case it changed while the dialog was open
      # TODO: if true, we stay on the dialog if not exit_on_confirm until normal onroad timeout
      if not ui_state.engaged:
        callback()

    gui_app.push_widget(BigConfirmationDialog(f"slide to\n{action_text.lower()}", icon, confirm_callback, exit_on_confirm=exit_on_confirm, red=red))
  else:
    gui_app.push_widget(BigDialog("", f"Disengage to {action_text}"))


class EngagedConfirmationCircleButton(BigCircleButton):
  def __init__(self, title: str, icon: rl.Texture, callback: Callable[[], None], exit_on_confirm: bool = True,
               red: bool = False, icon_offset: tuple[int, int] = (0, 0), *, description: str = ""):
    super().__init__(icon, red, icon_offset, description=description, title=title)
    self.set_click_callback(lambda: _engaged_confirmation_click(callback, title, icon, exit_on_confirm=exit_on_confirm, red=red))


class EngagedConfirmationButton(BigButton):
  def __init__(self, text: str, action_text: str, icon: rl.Texture, callback: Callable[[], None],
               exit_on_confirm: bool = True, red: bool = False, *, description: str = "",
               description_icon: Union[rl.Texture, None] = None):
    super().__init__(text, "", icon, description=description, description_icon=description_icon)
    self.set_click_callback(lambda: _engaged_confirmation_click(callback, action_text, icon, exit_on_confirm=exit_on_confirm, red=red))


CLEAR_ACCOUNT_PROMPT = ("Removes the comma connect account (email and sign-in) saved on this device. " +
                        "Use it if someone else used this comma. Your settings and drives stay.")


class _DialogButton(Widget):
  """A small rounded button for the Clear / Cancel dialog."""
  def __init__(self, text: str, callback: Callable[[], None], red: bool = False):
    super().__init__()
    self._red = red
    self._label = UnifiedLabel(text, font_size=34, font_weight=FontWeight.BOLD, text_color=rl.WHITE,
                               alignment=TextAlignment.CENTER, alignment_vertical=TextAlignmentVertical.MIDDLE)
    self.set_click_callback(callback)

  def _render(self, _):
    if self._red:
      color = rl.Color(190, 45, 45, 255) if not self.is_pressed else rl.Color(140, 30, 30, 255)
    else:
      color = rl.Color(255, 255, 255, int(255 * (0.25 if self.is_pressed else 0.15)))
    rl.draw_rectangle_rounded(self._rect, 0.4, 10, color)
    self._label.render(self._rect)


class ClearAccountDialogMici(BigDialogBase):
  """Plain-text confirm for Clear saved comma account: the text, then Cancel and Clear."""
  def __init__(self, confirm_callback: Callable[[], None]):
    super().__init__()
    self._confirm_callback = confirm_callback
    self._text = UnifiedLabel(CLEAR_ACCOUNT_PROMPT, font_size=25, font_weight=FontWeight.MEDIUM,
                              text_color=rl.Color(255, 255, 255, int(255 * 0.9)), line_height=0.95)
    self._cancel = self._child(_DialogButton("cancel", self.dismiss))
    self._clear = self._child(_DialogButton("clear", self._on_clear, red=True))
    for btn in (self._cancel, self._clear):
      btn.set_enabled(lambda: self.enabled and not self.is_dismissing)

  def _on_clear(self):
    self.dismiss(self._confirm_callback)

  def _render(self, _):
    pad = 24
    btn_h = 64
    gap = 16
    x, y, w, h = self._rect.x, self._rect.y, self._rect.width, self._rect.height
    self._text.render(rl.Rectangle(x + pad, y + pad, w - 2 * pad, h - 2 * pad - btn_h - gap))
    btn_w = (w - 2 * pad - gap) / 2
    self._cancel.render(rl.Rectangle(x + pad, y + h - pad - btn_h, btn_w, btn_h))
    self._clear.render(rl.Rectangle(x + pad + btn_w + gap, y + h - pad - btn_h, btn_w, btn_h))


class DeviceInfoLayoutMici(InfoLayoutMici):
  def __init__(self):
    params = Params()
    super().__init__("device ID", params.get("DongleId") or 'N/A', "serial", params.get("HardwareSerial") or 'N/A', width=380)




class DeviceLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()

    self._fcc_dialog: MiciFccModal | None = None
    # Whether saved comma account info exists. Read from params only when the page is shown or after a clear, never per frame.
    self._has_account = False

    def power_off_callback():
      ui_state.params.put_bool("DoShutdown", True, block=True)

    def reboot_callback():
      ui_state.params.put_bool("DoReboot", True, block=True)

    def reset_calibration_callback():
      params = ui_state.params
      params.remove("CalibrationParams")
      params.remove("LiveTorqueParameters")
      params.remove("LiveParametersV2")
      params.remove("LiveDelay")
      params.put_bool("OnroadCycleRequested", True, block=True)

    reset_calibration_btn = EngagedConfirmationButton("reset calibration", "reset", gui_app.texture("icons_mici/settings/device/lkas.png", 122, 64),
                                                      reset_calibration_callback,
                                                      description="Mount the device within 4° left or right and 5° up or 9° down. openpilot calibrates " +
                                                                  "continuously; resetting is rarely needed. Resetting clears learned calibration.")

    reboot_btn = EngagedConfirmationCircleButton("reboot", gui_app.texture("icons_mici/settings/device/reboot.png", 64, 70),
                                                 reboot_callback, exit_on_confirm=False)

    self._power_off_btn = EngagedConfirmationCircleButton("power off", gui_app.texture("icons_mici/settings/device/power.png", 64, 66),
                                                          power_off_callback, exit_on_confirm=False, red=True)
    self._power_off_btn.set_visible(lambda: not ui_state.ignition)

    regulatory_btn = BigButton("regulatory info", "", gui_app.texture("icons_mici/settings/device/info.png", 64, 64))
    regulatory_btn.set_click_callback(self._on_regulatory)

    cabin_cam_btn = BigButton("driver\ncamera preview", "", gui_app.texture("icons_mici/settings/device/cameras.png", 64, 64),
                              description="Preview the cabin camera to check driver monitoring visibility. The vehicle must be off.")
    cabin_cam_btn.set_click_callback(lambda: gui_app.push_widget(CabinCameraDialog()))
    cabin_cam_btn.set_enabled(lambda: ui_state.is_offroad())

    review_training_guide_btn = BigButton("review\ntraining guide", "", gui_app.texture("icons_mici/settings/device/info.png", 64, 64))
    review_training_guide_btn.set_click_callback(lambda: gui_app.push_widget(
      ReviewTrainingGuide(completed_callback=lambda: gui_app.pop_widgets_to(self, self._update_toggles))))
    review_training_guide_btn.set_enabled(lambda: ui_state.is_offroad())

    terms_btn = BigButton("terms &\nconditions", "", gui_app.texture("icons_mici/settings/device/info.png", 64, 64))
    terms_btn.set_click_callback(lambda: gui_app.push_widget(ReviewTermsPage()))

    self._clear_account_btn = BigButton("clear saved\ncomma account", "", gui_app.texture("icons_mici/settings/device/uninstall.png", 64, 64))
    self._clear_account_btn.set_click_callback(self._clear_account_prompt)
    self._clear_account_btn.set_visible(lambda: self._has_account)

    self._scroller.add_widgets([
      DeviceInfoLayoutMici(),
      review_training_guide_btn,
      cabin_cam_btn,
      terms_btn,
      regulatory_btn,
      self._clear_account_btn,
      reset_calibration_btn,
      reboot_btn,
      self._power_off_btn,
    ])





  def show_event(self):
    super().show_event()
    self._refresh_account_row()

  def _refresh_account_row(self):
    self._has_account = clear_account.row_visible(ui_state.params)

  def _clear_account_prompt(self):
    def clear():
      clear_account.clear_saved_account(ui_state.params)
      self._refresh_account_row()

    gui_app.push_widget(ClearAccountDialogMici(clear))

  def _on_regulatory(self):
    if not self._fcc_dialog:
      self._fcc_dialog = MiciFccModal(os.path.join(BASEDIR, "openpilot/selfdrive/assets/offroad/mici_fcc.html"))
    gui_app.push_widget(self._fcc_dialog)
