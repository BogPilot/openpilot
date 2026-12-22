"""BogPilot > Vehicle Settings > Car Selection.

Manual selection writes CarModel / ForceFingerprint so a bench or bring-up can
pick a Tesla AP1 or AP2 Model S or Model X when automatic detection returned
None (unmatched CAN / no signature). Auto (default) clears the override.

SAFETY: the saved model is applied ONLY when detection returned None. A
positively detected car ALWAYS wins — ForceFingerprint never replaces a
recognised identity. AP2 Model S (via bus-0 markers or second panda) and
2-panda AP2 Model X auto-detect after AP1 and Pre-AP; Car Selection is strictly
the fallback when nothing is detected.
Do not invent FW_VERSIONS rows.

AP1 Model X uses the same defaults as the AP1 Model S: openpilot longitudinal
unless Disable openpilot Longitudinal Control is on. A saved
AP1 Model X is used only when automatic detection returns no car.
"""
from __future__ import annotations

MAKE_KEY, MODEL_KEY, MODEL_NAME_KEY, FORCE_KEY = "CarMake", "CarModel", "CarModelName", "ForceFingerprint"

AUTO = "auto"
AP1_S = "ap1_s"
AP1_X = "ap1_x"
AP2_S = "ap2_s"
AP2_X = "ap2_x"
PREAP_S = "preap_s"

AP1_S_PLATFORM = "TESLA_AP1_MODELS"
AP1_S_MAKE = "Tesla"
AP1_S_DOC = "Tesla Model S (Autopilot 1) 2014-16"

AP1_X_PLATFORM = "TESLA_AP1_MODELX"
AP1_X_MAKE = "Tesla"
AP1_X_DOC = "Tesla Model X (Autopilot 1) 2016"

AP2_S_PLATFORM = "TESLA_AP2_MODELS"
AP2_S_MAKE = "Tesla"
AP2_S_DOC = "Tesla Model S (Autopilot 2 / 2.5) 2016-19"

AP2_X_PLATFORM = "TESLA_AP2_MODELX"
AP2_X_MAKE = "Tesla"
AP2_X_DOC = "Tesla Model X (Autopilot 2 / 2.5) 2016-19"

PREAP_S_PLATFORM = "TESLA_PREAP_MODELS"
PREAP_S_MAKE = "Tesla"
PREAP_S_DOC = "Tesla Model S (Pre-Autopilot) 2012-14"

# UI labels: Auto first (default), then Model S, then Model X.
CHOICE_ORDER = (AUTO, AP1_S, AP1_X, AP2_S, AP2_X, PREAP_S)
CHOICE_LABELS = {
  AUTO: "Auto",
  AP1_S: "Tesla AP1 Model S",
  AP1_X: "Tesla AP1 Model X",
  AP2_S: "Tesla AP2 Model S",
  AP2_X: "Tesla AP2 Model X",
  PREAP_S: "Tesla Pre-AP Model S",
}
CHOICE_DESCRIPTIONS = {
  AUTO: "Automatic detection (chassis + Mobileye when present). Default. Clears any saved CarModel / ForceFingerprint. Takes effect the next time the car starts.",
  AP1_S: "Use Tesla AP1 Model S (TESLA_AP1_MODELS) via CarModel + ForceFingerprint only when automatic detection returns no car. A positively detected different car always wins. With no Autopilot camera on the bus (a Pre-AP car) it runs as dashcam only. Takes effect the next time the car starts.",
  AP1_X: "Use Tesla AP1 Model X (TESLA_AP1_MODELX) via CarModel + ForceFingerprint only when automatic detection returns no car. A positively detected different car always wins. Same defaults as the AP1 Model S: openpilot longitudinal control unless Disable openpilot Longitudinal Control is on; then it is lateral only, with stock cruise. With no Autopilot camera on the bus (a Pre-AP car) it runs as dashcam only. Takes effect the next time the car starts.",
  AP2_S: "Use Tesla AP2 and AP2.5 Model S (TESLA_AP2_MODELS) via CarModel + ForceFingerprint only when automatic detection returns no car. A positively detected car always wins. Steering always; openpilot longitudinal only with a second panda on the powertrain bus. With no Autopilot computer frames on the bus it runs as dashcam only. Confirmed on a real AP2 car with openpilot longitudinal and Experimental Mode; still in beta across AP2 / AP2.5 trims. Takes effect the next time the car starts.",
  AP2_X: "Use Tesla AP2 and AP2.5 Model X (TESLA_AP2_MODELX) via CarModel + ForceFingerprint only when automatic detection returns no car. A positively detected car always wins. Auto-detected with a second panda on the powertrain bus; if the second panda is missing at startup, bus-0 frames identical to AP1 Model X can detect as AP1 Model X. Steering always; openpilot longitudinal only with a second panda. With no Autopilot computer frames on the bus it runs as dashcam only. Confirmed on a real AP2 car with openpilot longitudinal and Experimental Mode; still in beta across AP2 / AP2.5 trims. Takes effect the next time the car starts.",
  PREAP_S: "Use Tesla Pre-Autopilot Model S (TESLA_PREAP_MODELS) via CarModel + ForceFingerprint only when automatic detection returns no car. Steering needs the Pre-AP panda safety mode in the installed panda firmware; longitudinal needs a calibrated Comma Pedal. Takes effect the next time the car starts.",
}


AP2_TWINS = {AP2_S_PLATFORM: AP1_S_PLATFORM, AP2_X_PLATFORM: AP1_X_PLATFORM}


def _text(value) -> str:
  if value is None:
    return ""
  if isinstance(value, (bytes, bytearray)):
    value = value.decode(errors="replace")
  return str(value).strip()


def valid_platform(name: str, platforms=None) -> bool:
  if platforms is None:
    from opendbc.car.values import PLATFORMS
    platforms = PLATFORMS
  return bool(name) and name in platforms and name != "MOCK"


def selected_fingerprint(params, detected: str | None, platforms=None) -> tuple[str | None, bool]:
  """get_car override: (candidate, used_saved).

  Saved CarModel is used ONLY when automatic detection returned None, and only
  if it is a real platform in this tree. A positively detected car always wins
  (including when it equals the saved model — detected wins, used_saved=False).
  ForceFingerprint never overrides a different recognised identity.
  Never invents platforms.
  """
  saved = _text(params.get(MODEL_KEY))
  if not valid_platform(saved, platforms):
    return detected, False
  if detected is None:
    return saved, True
  # detected is a real identity (same or different): positive detection always wins
  return detected, False


def current_choice(params) -> str:
  """Map stored Params to a UI choice id. Fresh/empty -> Auto."""
  saved = _text(params.get(MODEL_KEY))
  if not saved:
    return AUTO
  if saved == AP1_S_PLATFORM:
    return AP1_S
  if saved == AP1_X_PLATFORM:
    return AP1_X
  if saved == AP2_S_PLATFORM:
    return AP2_S
  if saved == AP2_X_PLATFORM:
    return AP2_X
  if saved == PREAP_S_PLATFORM:
    return PREAP_S
  # Unknown / other saved model: surface as Auto for this AP1 picker, but
  # do not clear it here (the user may have set it elsewhere).
  return AUTO


def choice_label(params) -> str:
  choice = current_choice(params)
  platforms = {AP1_S: AP1_S_PLATFORM, AP1_X: AP1_X_PLATFORM, AP2_S: AP2_S_PLATFORM, AP2_X: AP2_X_PLATFORM,
               PREAP_S: PREAP_S_PLATFORM}
  platform = platforms.get(choice)
  if platform is not None and _text(params.get(MODEL_KEY)) == platform:
    force = bool(params.get_bool(FORCE_KEY))
    base = CHOICE_LABELS[choice]
    return f"{base} (forced)" if force else f"{base} (fallback)"
  return CHOICE_LABELS[choice]


def available_choices():
  """Writable choices: Auto, AP1 and AP2 Model S and X, and Pre-AP Model S."""
  return CHOICE_ORDER


def apply_choice(params, choice: str, *, offroad: bool) -> bool:
  """Write CarModel/ForceFingerprint for a writable choice. `offroad` is the caller's edit gate: True offroad, and since
  0.9.7 onroad parity also while the car is on (onroad_policy REBOOT class: the fingerprint is only read when the car
  starts, so a change made while driving takes effect at the next start, after the reboot prompt).

  Returns True when Params were updated. Unknown ids refuse.
  """
  if not offroad:
    return False
  if choice == AUTO:
    clear_selection(params)
    return True
  if choice == AP1_S:
    if not valid_platform(AP1_S_PLATFORM):
      return False
    params.put(MAKE_KEY, AP1_S_MAKE, block=True)
    params.put(MODEL_KEY, AP1_S_PLATFORM, block=True)
    params.put(MODEL_NAME_KEY, AP1_S_DOC, block=True)
    params.put_bool(FORCE_KEY, True, block=True)
    return True
  if choice == AP1_X:
    if not valid_platform(AP1_X_PLATFORM):
      return False
    params.put(MAKE_KEY, AP1_X_MAKE, block=True)
    params.put(MODEL_KEY, AP1_X_PLATFORM, block=True)
    params.put(MODEL_NAME_KEY, AP1_X_DOC, block=True)
    params.put_bool(FORCE_KEY, True, block=True)
    return True
  if choice == AP2_S:
    if not valid_platform(AP2_S_PLATFORM):
      return False
    params.put(MAKE_KEY, AP2_S_MAKE, block=True)
    params.put(MODEL_KEY, AP2_S_PLATFORM, block=True)
    params.put(MODEL_NAME_KEY, AP2_S_DOC, block=True)
    params.put_bool(FORCE_KEY, True, block=True)
    return True
  if choice == AP2_X:
    if not valid_platform(AP2_X_PLATFORM):
      return False
    params.put(MAKE_KEY, AP2_X_MAKE, block=True)
    params.put(MODEL_KEY, AP2_X_PLATFORM, block=True)
    params.put(MODEL_NAME_KEY, AP2_X_DOC, block=True)
    params.put_bool(FORCE_KEY, True, block=True)
    return True
  if choice == PREAP_S:
    if not valid_platform(PREAP_S_PLATFORM):
      return False
    params.put(MAKE_KEY, PREAP_S_MAKE, block=True)
    params.put(MODEL_KEY, PREAP_S_PLATFORM, block=True)
    params.put(MODEL_NAME_KEY, PREAP_S_DOC, block=True)
    params.put_bool(FORCE_KEY, True, block=True)
    return True
  return False


def clear_selection(params) -> None:
  """Back to Auto: forget the saved model and turn ForceFingerprint off."""
  for key in (MAKE_KEY, MODEL_KEY, MODEL_NAME_KEY):
    try:
      params.remove(key)
    except Exception:
      pass
  # Ensure Auto even if remove() is a no-op on some Params backends
  for key in (MAKE_KEY, MODEL_KEY, MODEL_NAME_KEY):
    if _text(params.get(key)):
      try:
        params.put(key, "", block=True)
      except Exception:
        pass
  params.put_bool(FORCE_KEY, False, block=True)


def create_car_selection_layout(params=None):
  """Lazy UI factory: Auto, Tesla AP1 and AP2 Model S and Model X, and Pre-AP Model S."""
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui.bogpilot import onroad_policy
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.system.ui.widgets import DialogResult, Widget
  from openpilot.system.ui.widgets.list_view import button_item, text_item
  from openpilot.system.ui.widgets.option_dialog import MultiOptionDialog
  from openpilot.system.ui.widgets.scroller_tici import Scroller
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help

  editable = onroad_policy.editor("car_selection")   # REBOOT class: editable while driving, prompts to reboot

  class CarSelectionLayout(Widget):
    def __init__(self):
      super().__init__()
      self.params = params if params is not None else Params()
      self._dialog = None
      self._select = button_item(
        lambda: tr("Car Selection"),
        lambda: tr("SELECT"),
        lambda: tr("Choose Auto (default), or a Tesla AP1 or AP2 Model S or Model X when detection fails. Takes effect the next time the car starts."),
        callback=self._open_picker,
        enabled=editable,
      )
      self._current = text_item(lambda: tr("Current selection"), "")
      attach_help(self._select, "CarSelection")
      attach_help(self._current, "CarSelection.current")
      self.scroller = Scroller([self._select, self._current], line_separator=True, spacing=0)

    def _open_picker(self):
      if not editable():
        self.refresh()
        return
      labels = [CHOICE_LABELS[c] for c in available_choices()]
      current = CHOICE_LABELS[current_choice(self.params)]
      if current not in labels:
        current = CHOICE_LABELS[AUTO]

      def done(result):
        sel = self._dialog.selection if self._dialog is not None else None
        self._dialog = None
        if result == DialogResult.CONFIRM and sel in labels:
          prev = current_choice(self.params)
          choice = available_choices()[labels.index(sel)]
          if apply_choice(self.params, choice, offroad=editable()):
            onroad_policy.changed("car_selection", item_key="CarSelection", old=prev, new=choice)
        self.refresh()

      self._dialog = MultiOptionDialog(tr("Car Selection"), labels, current, callback=done)
      gui_app.push_widget(self._dialog)

    def refresh(self):
      self._current.action_item.set_text(tr(choice_label(self.params)))
      self._select.action_item.set_value(tr(CHOICE_LABELS[current_choice(self.params)]))

    def show_event(self):
      super().show_event()
      self.scroller.show_event()
      self.refresh()

    def _render(self, rect):
      self.refresh()
      self.scroller.render(rect)

  return CarSelectionLayout()
