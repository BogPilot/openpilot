"""Phase 2 soundsUI: Alert Volume Controller (BogPilot > Alerts and Sounds).

Source: bogpilot-tesla 0.9.7 @ 04d560f3 bogpilot/ui/qt/offroad/sounds_settings.cc:44-80.
ASCII '-' + Mute toggle.

Every offered key is read by selfdrive/ui/soundd.py via _bogpilot_read_param and applied per
AudibleAlert by alert_volumes.resolve_alert_gain in soundd_thread.

File-store vs Params precedence (do not change without INT + soundd review)
---------------------------------------------------------------------------
1. UI writes ONLY through openpilot.common.bogpilot_store.write_text ->
   /data/params_bogpilot/<key> (or $BOGPILOT_PARAMS_DIR/<key> in tests).
2. soundd._bogpilot_read_param reads the FILE STORE FIRST, then falls back to
   compiled Params.get(key). Volume keys are NOT compiled Params keys on this tip,
   so the file is the effective consumer source.
3. Reads never write. Saved on-disk values are preserved (out-of-range shown
   clamped in the UI but not rewritten until the user moves a control).
4. Defaults come from BOGPILOT_VOLUME_DEFAULTS (controller OFF, volumes 101=Auto).
5. Mute restore uses companion file <key>PreMute in the same file store so a restart
   can unmute back to the prior level.

Font atlas note: Inter is loaded with ASCII 32-126 plus EXTRA_FONT_CHARS.
U+2212 MINUS SIGN is NOT in the atlas (renders as '?'). This panel uses ASCII '-' (U+002D).

Not owned here: BogPilot Alerts rows (alertsAudio lane), GoatScream (skipped),
test-play buttons (0.9.7 ffplay; unverified), settings.py / bogpilot.py registration (INT),
soundd.py itself. U+2014 on drive stats = driveStats lane.

Onroad (FrogPilot 0.9.7 parity, sounds_settings.cc:144-146): this page is editable while the car is on
(onroad_policy.PAGE_CLASS["volume"] = ONROAD). The 25% floors are unchanged and enforced in three places regardless of
the UI: VOLUME_ROWS / WARNING_FLOOR here, soundd.resolve_alert_gain fallback, and alert_volumes.volume_fraction.
soundd re-reads the file store about once per second while no alert is playing (soundd.py soundd_thread), and
write_text is an atomic replace, so a change made while driving reaches soundd within ~1 s of the current alert ending
and never mid-alert.
"""
from __future__ import annotations

import time

HISTORICAL_REVISION = "04d560f3ece97797b8f1ee2f714e682e6d0ef40e"
AUDITED_BASE = "c6582fc3efc1038b4e0e6bca8a6841b657e8ccf6"
# BogPilot baseline, not stock: the sound settings code (including soundd.py) differs from the stock import, so this stays on the BogPilot commit.
LANE_BASE = "4f09d9fffd92098ef1084247a2cff58e738d1675"
BACKEND_COMMIT = "3d0bfa9b3b01c37d04e19cc36b2f05e29b891bfe"

PARENT_KEY = "AlertVolumeControl"
AUTO = 101
IDLE_REFRESH_S = 1.0
# ASCII hyphen-minus - Inter atlas has U+002D; U+2212 MINUS SIGN is missing (shows as '?').
MINUS_GLYPH = "-"  # U+002D
PLUS_GLYPH = "+"
PREMUTE_SUFFIX = "PreMute"

VOLUME_ROWS: tuple[tuple[str, str, int, int], ...] = (
  ("DisengageVolume", "Disengage Volume", 0, AUTO),
  ("EngageVolume", "Engage Volume", 0, AUTO),
  ("PromptVolume", "Prompt Volume", 25, AUTO),
  ("PromptDistractedVolume", "Prompt Distracted Volume", 25, AUTO),
  ("RefuseVolume", "Refuse Volume", 0, AUTO),
  ("RegenLimitVolume", "Regen Limit Volume", 0, AUTO),   # Pre-AP "Brake if needed" only; Auto = Prompt Volume, can be muted
  ("NoGpsChimeVolume", "No-GPS Chime Volume", 0, AUTO),  # pre_alert chime when the no-GPS icon appears > 60 s into the drive
  ("WarningSoftVolume", "Warning Soft Volume", 25, AUTO),
  ("WarningImmediateVolume", "Warning Immediate Volume", 25, AUTO),
)
VOLUME_KEYS = tuple(r[0] for r in VOLUME_ROWS)
WARNING_FLOOR_KEYS = ("PromptVolume", "PromptDistractedVolume", "WarningSoftVolume", "WarningImmediateVolume")  # safety alert categories
WARNING_FLOOR = 25
# Info-row titles and values on the Alert Volume Controller page.
# 3X: single line, 1660 px content minus 20 px padding each side, so title + value <= 1620 px
# at ITEM_TEXT_FONT_SIZE 50, Inter-Regular, FONT_SCALE 1.242. Measured 2026-11-27:
# "Warning minimum" + WARNING_MINIMUM_NOTE = 430.4 + 1120.3 = 1550.7 (69 px slack, no elide).
# "Storage" + STORAGE_NOTE = 190.3 + 932.1 = 1122.4 (497.5 px slack).
# comma 4: GreyBigButton (476 px wide, 30 px pad, 36 px Inter-Regular, FONT_SCALE 1.16) wraps the
# value in at most two lines of 416 px. STORAGE_NOTE wraps as "Volumes saved in" /
# "BogPilot config only." (83.8 px slack on the longer line).
WARNING_MINIMUM_TITLE = "Warning minimum"
WARNING_MINIMUM_NOTE = f"{WARNING_FLOOR}% floor, never below Auto; cannot be muted"
STORAGE_TITLE = "Storage"
STORAGE_NOTE = "Volumes saved in BogPilot config only."
OMITTED = (
  ("CustomAlerts/GreenLightAlert/LeadDepartingAlert/LoudBlindspotAlert/SpeedLimitChangedAlert", "alertsAudio lane"),
  ("GoatScream", "skipped"),
  ("per-row test-play button", "0.9.7 ffplay path; no verified raylib/device audio path"),
)

FILE_STORE_PRECEDENCE = (
  "UI write_text -> /data/params_bogpilot/<key>; "
  "soundd._bogpilot_read_param reads file first, then Params; "
  "volume keys are not compiled Params keys, so file is the live source; "
  "mute restore uses <key>PreMute in the same file store."
)


def _sd():
  from openpilot.selfdrive.ui import soundd
  return soundd


def label(value: int) -> str:
  return "Muted" if value == 0 else "Auto" if value == AUTO else f"{value}%"


def row_bounds(key: str) -> tuple[int, int]:
  return next((r[2], r[3]) for r in VOLUME_ROWS if r[0] == key)


def premute_key(key: str) -> str:
  return f"{key}{PREMUTE_SUFFIX}"


def read_controller() -> bool:
  sd = _sd()
  return sd._bogpilot_bool(sd._bogpilot_read_param(PARENT_KEY),
                           sd._bogpilot_bool(sd.BOGPILOT_VOLUME_DEFAULTS.get(PARENT_KEY), False))


def raw_volume(key: str) -> int:
  """Exactly the integer soundd loads (stored, else default 101; non-numeric -> default)."""
  sd = _sd()
  return sd._bogpilot_int(sd._bogpilot_read_param(key), int(float(sd.BOGPILOT_VOLUME_DEFAULTS.get(key, "101"))))


def read_volume(key: str) -> int:
  """UI value: soundd's value clamped to the 0.9.7 range. Out-of-range stored values are
  displayed clamped but NOT rewritten (saved prefs preserved)."""
  return clamp(key, raw_volume(key))


def default_volume(key: str) -> int:
  """The shipped default for a volume row: the same table and fallback raw_volume uses
  (alert_volumes.BOGPILOT_VOLUME_DEFAULTS, read through soundd)."""
  return int(float(_sd().BOGPILOT_VOLUME_DEFAULTS.get(key, "101")))


def volume_defaults() -> dict[str, str]:
  """Alert Volume section reset table: each volume row's key and its existing default. The controller switch
  (AlertVolumeControl) is not a row of this section and is not reset; neither are the PreMute restore files."""
  return {key: str(default_volume(key)) for key in VOLUME_KEYS}


def section_defaults() -> dict[str, str]:
  """The whole Alert Volume section: each volume row back to its existing default, then the controller switch
  (AlertVolumeControl) back to its shipped default (the file-store default, "0"), last. The PreMute restore files are
  not touched."""
  out = volume_defaults()
  sd = _sd()
  default = sd.BOGPILOT_VOLUME_DEFAULTS.get(PARENT_KEY)
  if default is not None:
    out[PARENT_KEY] = "1" if sd._bogpilot_bool(default, False) else "0"
  return out


def write_volume_default(key: str, value: str) -> None:
  """Section reset writer: only this section's keys (volumes and the controller switch), through the same file-store
  write as the row buttons and the switch."""
  if key == PARENT_KEY:
    set_controller(str(value) == "1")
    return
  if key not in VOLUME_KEYS:
    raise KeyError(key)
  _write(key, str(value))


def is_default_volume(key: str) -> bool:
  from openpilot.selfdrive.ui.bogpilot.step_defaults import differs_from_default
  return not differs_from_default(read_volume(key), default_volume(key))


def raw_out_of_range(key: str) -> bool:
  return raw_volume(key) != read_volume(key)


def clamp(key: str, value: int) -> int:
  lo, hi = row_bounds(key)
  return max(lo, min(hi, int(value)))


def clamp_range(lo: int, hi: int, value: int) -> int:
  return max(lo, min(hi, int(value)))


def slider_fraction(value: int, lo: int, hi: int) -> float:
  if hi <= lo:
    return 0.0
  return max(0.0, min(1.0, (int(value) - lo) / float(hi - lo)))


def slider_value_from_x(x: float, track_x: float, track_w: float, lo: int, hi: int) -> int:
  if track_w <= 0:
    return lo
  t = max(0.0, min(1.0, (float(x) - float(track_x)) / float(track_w)))
  return clamp_range(lo, hi, int(round(lo + t * (hi - lo))))


def mute_button_title(key: str) -> str:
  """Warning/critical rows cannot go silent; button says Min to show the floor clearly."""
  return "Min" if key in WARNING_FLOOR_KEYS else "Mute"


def _write(key: str, text: str) -> None:
  from openpilot.common.bogpilot_store import write_text
  if not write_text(key, text):
    raise OSError(f"could not write {key}")


def _remove(key: str) -> None:
  from openpilot.common.bogpilot_store import remove_file
  remove_file(key)


def read_premute(key: str) -> int | None:
  sd = _sd()
  text = sd._bogpilot_read_param(premute_key(key))
  if text is None:
    return None
  try:
    return int(float(text))
  except (TypeError, ValueError):
    return None


def is_muted(key: str) -> bool:
  """True when volume is at the row floor AND a PreMute restore value is stored."""
  lo, _ = row_bounds(key)
  return read_volume(key) == lo and read_premute(key) is not None


def set_controller(on: bool) -> None:
  _write(PARENT_KEY, "1" if on else "0")


def set_volume(key: str, value: int) -> int:
  if key not in VOLUME_KEYS:
    raise KeyError(key)
  v = clamp(key, value)
  _write(key, str(v))
  # Manual adjust clears mute-restore memory so Mute is a fresh snapshot next time.
  if read_premute(key) is not None and v != row_bounds(key)[0]:
    _remove(premute_key(key))
  return v


def toggle_mute(key: str) -> int:
  """Mute: save current level to PreMute and set volume to row minimum (warning floor kept).
  Unmute: restore PreMute and clear it. Returns the new volume."""
  if key not in VOLUME_KEYS:
    raise KeyError(key)
  lo, hi = row_bounds(key)
  if is_muted(key):
    prev = read_premute(key)
    target = clamp(key, AUTO if prev is None else prev)
    _write(key, str(target))
    _remove(premute_key(key))
    return target
  current = read_volume(key)
  # Already at floor with no premute: still snapshot a sensible restore (Auto) so unmute works.
  snapshot = current if current > lo else (read_premute(key) or AUTO)
  snapshot = clamp_range(lo, hi, snapshot)
  if snapshot == lo:
    snapshot = AUTO  # never remember "already at floor" as the restore target
  _write(premute_key(key), str(snapshot))
  _write(key, str(lo))
  return lo


def rows() -> list[dict]:
  """Panel model: parent toggle; children visible when on. Each volume row is a slider control."""
  on = read_controller()
  out = [{"key": PARENT_KEY, "title": "Alert Volume Controller", "type": "toggle", "value": on, "visible": True}]
  for key, title, lo, hi in VOLUME_ROWS:
    v = read_volume(key)
    muted = is_muted(key)
    out.append({
      "key": key, "title": title, "type": "slider", "min": lo, "max": hi,
      "value": v, "label": label(v), "visible": on and row_shown(key),
      "muted": muted, "mute_title": mute_button_title(key),
      "can_silence": lo == 0,
      "buttons": [mute_button_title(key), MINUS_GLYPH, label(v), PLUS_GLYPH],
    })
  return out


REGEN_LIMIT_KEY = "RegenLimitVolume"


def row_shown(key: str) -> bool:
  """Regen Limit Volume is Pre-AP only: its alert (selfdrived/preap_regen.py) never fires on another car. Same car read as the
  Pre-AP rows on the Vehicle page (phase2_vehicle.is_preap on ui_state.CP, the persisted CarParams). Unknown car: hidden. Every
  other row always shows. Visibility only: the saved value, soundd and the resets are unchanged."""
  if key != REGEN_LIMIT_KEY:
    return True
  try:
    from openpilot.selfdrive.ui.ui_state import ui_state
    from openpilot.selfdrive.ui.bogpilot.phase2_vehicle import is_preap
    return bool(is_preap(ui_state.CP))
  except Exception:
    return False


def effective_gain(key: str, ambient: float) -> float:
  sd = _sd()
  return sd.resolve_alert_gain(alert_volume_control=read_controller(), percent=raw_volume(key),
                               ambient=ambient, key=key)


def create_volume_layout():
  """Raylib Alert Volume Controller: [Mute|Min] [ASCII -] [label] [+] per category.

  Mute sits LEFT of minus. Warning/critical rows use Min and clamp to 25% so safety
  alerts stay audible. Editable onroad (0.9.7 parity); soundd picks a change up within
  about a second, once no alert is playing. The UI re-reads the store about once per second.
  """
  from openpilot.selfdrive.ui.bogpilot import onroad_policy
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.system.ui.widgets import Widget
  from openpilot.system.ui.widgets.list_view import toggle_item, text_item

  # Editable while driving (0.9.7 parity). Only the gate changes: ranges, floors and writes are exactly as offroad.
  editable = onroad_policy.editor("volume")
  from openpilot.selfdrive.ui.bogpilot.gated_actions import RESET_SECTION_TITLE, gated_value_step_item, reset_section_item
  from openpilot.system.ui.widgets.scroller_tici import Scroller
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help
  from openpilot.selfdrive.ui.bogpilot.nesting import indent_under

  class VolumeLayout(Widget):
    def __init__(self):
      super().__init__()
      self._last_idle_refresh = 0.0
      self.controller = toggle_item(
        lambda: tr("Alert Volume Controller"),
        lambda: tr(
          "Per-category alert volumes. File store (/data/params_bogpilot) is the live source "
          "(soundd reads file before Params). Mute saves the current level and jumps to the "
          "row minimum; tap again to restore (survives restart). Prompt, Prompt Distracted and Warning rows use "
          "Min and cannot go below 25%. Changes work while driving: the sound service "
          "picks them up within about a second, once no alert is playing. Auto follows ambient."
        ),
        read_controller(), callback=self.set_controller, enabled=editable,
      )
      attach_help(self.controller, "AlertVolumeControl")
      self.note = text_item(
        lambda: tr(WARNING_MINIMUM_TITLE),
        lambda: tr(WARNING_MINIMUM_NOTE),
      )
      attach_help(self.note, "AlertVolumeFloor")
      self.precedence = text_item(
        lambda: tr(STORAGE_TITLE),
        lambda: tr(STORAGE_NOTE),
      )
      self.volumes = {}
      items = [self.controller, self.note, self.precedence]
      for key, title, _, _ in VOLUME_ROWS:
        # [Mute|Min] [-] [label] [+]: the shared value row with Mute/Min in its leading slot (same buttons, same indices).
        row = gated_value_step_item(
          lambda title=title: tr(title),
          lambda key=key: tr(self._desc(key)),
          lambda key=key: label(read_volume(key)),
          leading=[lambda key=key: tr(mute_button_title(key))],
          minus=MINUS_GLYPH,  # ASCII U+002D - never U+2212
          plus=PLUS_GLYPH,
          callback=lambda index, key=key: self.on_button(key, index),
          selected_index=1,
          button_width=150,
          enabled=editable,   # lock the action too, so a locked tap cannot move the highlight
          default_text=lambda key=key: label(default_volume(key)),
          is_default=lambda key=key: is_default_volume(key),
          translate=tr,
        )
        row.set_enabled(editable)
        attach_help(row, key)
        self.volumes[key] = row
        items.append(row)
      # One reset row for the section: asks first, then writes the volume keys back to their defaults and the controller
      # switch back to its shipped default (section_defaults).
      self.reset = reset_section_item(section_defaults, write_volume_default, title=lambda: tr(RESET_SECTION_TITLE),
                                      enabled=editable, on_done=lambda: self.refresh(force=True))
      self.reset.set_enabled(editable)
      attach_help(self.reset, "section.reset_defaults")
      # Same Tuning Level as the controller it belongs to (AlertVolumeControl is level 2 in bogpilot_defaults.py), so
      # the reset row is hidden whenever the controller and its volume rows are hidden.
      from openpilot.selfdrive.ui.bogpilot import tuning_level
      self.reset.set_level_gate(lambda: tuning_level.row_visible(PARENT_KEY))
      items.append(self.reset)
      indent_under(self.controller, *self.volumes.values(), self.reset)   # refresh() hides them while the controller is off
      self.scroller = Scroller(items, line_separator=True, spacing=0)
      self.refresh(force=True)

    def _desc(self, key: str) -> str:
      if raw_out_of_range(key):
        return "Stored value is outside the range; shown clamped, not rewritten."
      if key in WARNING_FLOOR_KEYS:
        return ("Min sets 25% (critical alerts stay audible). Tap again to restore the previous "
                "level. 101 is Auto.")
      return ("Mute sets 0% (Muted) and remembers the previous level for unmute across restart. "
              "101 is Auto.")

    def set_controller(self, value):
      if editable():
        set_controller(bool(value))
      self.refresh(force=True)

    def on_button(self, key, index):
      if not editable():
        self.refresh(force=True)
        return
      if index == 0:
        toggle_mute(key)
      elif index == 1:
        set_volume(key, read_volume(key) - 1)
      elif index == 3:
        set_volume(key, read_volume(key) + 1)
      # index 2 is the live label
      self.refresh(force=True)

    def refresh(self, force: bool = False):
      now = time.monotonic()
      if not force and (now - self._last_idle_refresh) < IDLE_REFRESH_S:
        return
      self._last_idle_refresh = now
      enabled = read_controller()
      self.controller.action_item.set_state(enabled)
      self.reset.set_visible(enabled)
      for key, row in self.volumes.items():
        row.set_visible(enabled and row_shown(key))   # Regen Limit Volume: Pre-AP only, read on the existing ~1 s refresh
        # Highlight Mute/Min when the row is in the muted/floor-with-restore state.
        action = row.action_item
        if hasattr(action, "set_selected_button"):
          action.set_selected_button(0 if is_muted(key) else 1)

    def show_event(self):
      super().show_event()
      self.scroller.show_event()
      self.refresh(force=True)

    def _render(self, rect):
      self.refresh(force=False)
      self.scroller.render(rect)

  return VolumeLayout()
