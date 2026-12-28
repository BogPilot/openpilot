"""BogPilot > Driving Controls > Gas / Brake.

Composes the two consumer-backed Gas / Brake lanes under ONE page:
  Advanced Longitudinal Tuning   Actuator Delay, Maximum Acceleration, Stop Acceleration, Stopping Rate
  Driving Personalities          switch + MANAGE on this page; Aggressive / Standard / Relaxed on the next
  Longitudinal Tuning            Acceleration / Deceleration profile, Human-Like Acceleration, Human-Like Following,
                                 Human Lane Changes, Lead Detection Confidence Threshold
  Quality of Life                Force Stop, Increase Stopped Distance, manual weather offsets
  Speed Limit Controller         the Speed Limit Controller on AP1 Model S, AP1 Model X with openpilot longitudinal and Pre-AP with the pedal (fallback,
                                 override, offsets, confirmation, visuals)

Every row writes through the shared ParamStore with a BLOCKING Params write and a read-back before its
internal adoption marker (see common/bogpilot_store.ParamStore.put(block=True)). Importing this module and
opening/closing the page never writes a preference or an adoption marker. Writes are refused unless the
car is offroad AND the live CarParams report openpilot longitudinal control (re-checked on every write).
"""
from __future__ import annotations

from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake_mounts as mounts
from openpilot.selfdrive.ui.bogpilot.phase3_stopping_settings import StoppingCapabilities, StoppingSettingsLayout
from openpilot.selfdrive.ui.layouts.settings.phase3_long_accel_settings import (
  Capabilities, GROUPS, HISTORICAL_DESCRIPTIONS, make_settings,
)

PAGE_KEY = "gas_brake"
PAGE_TITLE = "Gas / Brake"
from opendbc.car.tesla_ap1.op_long_set_speed import TAP_FROM_ZERO_DEFAULT_MPH  # noqa: E402

TAP_FROM_ZERO_KEY = "AP1TapFromZeroMs"   # stored m/s; shown and stepped in whole mph or km/h (IsMetric)
TAP_FROM_ZERO_TITLE = "Standstill Tap Speed"
TAP_FROM_ZERO_DESC = (
  "AP1: a standstill engage with no known speed limit; the car will drive off to this speed. Pre-AP with the Comma Pedal: "
  "a double pull at a stop sets this speed. Press the accelerator to pull away. Tip the stalk up or down to change it. "
  f"Starts at {TAP_FROM_ZERO_DEFAULT_MPH:g} mph (about {TAP_FROM_ZERO_DEFAULT_MPH * 1.609344:.0f} km/h) on the AP1 Model S, AP1 Model X and Pre-AP Model S."
)
CSC_KEY = "CurveSpeedController"   # read live by ap1_curve_speed (cached toggle), so no reboot prompt
CSC_TITLE = "Curve Speed Control"
CSC_DESC = "Slow down before curves ahead, using the camera and the downloaded maps."
MAP_CURVE_KEY = "CSCMapCurvature"   # read live by ap1_curve_speed, like CurveSpeedController
MAP_CURVE_TITLE = "Map Curve Speed"
MAP_CURVE_DESC = "Slow for curves from the downloaded maps before the camera sees them (needs downloaded maps). Only ever slows for a curve."
# Disable in Experimental Mode: a BogPilot file toggle (/data/params_bogpilot/CSCDisableExperimentalMode), default OFF,
# read live by ap1_curve_speed (cached about 1 s).
EXP_DISABLE_KEY = "CSCDisableExperimentalMode"
EXP_DISABLE_TITLE = "Disable in Experimental Mode"
EXP_DISABLE_DESC = ("Skip Curve Speed Control while Experimental Mode is active, so the driving model handles curve speed "
                    "on its own. Off by default.")
# The two curve rows, in page order: Curve Speed Control, then Map Curve Speed right below it.
CURVE_ROWS = ((CSC_KEY, CSC_TITLE, CSC_DESC), (MAP_CURVE_KEY, MAP_CURVE_TITLE, MAP_CURVE_DESC))
# Consumer-backed control IDs (feeds Page.controls so an empty page is omitted by the navigation).
CONTROLS = ("LongitudinalActuatorDelay", "MaxDesiredAcceleration", "StopAccel", "StoppingDecelRate",
            "AccelerationProfile", "DecelerationProfile", "HumanAcceleration", "AdaptiveAccelLead",
            CSC_KEY, MAP_CURVE_KEY, "StopHold",
            "CustomPersonalities", "HumanFollowing", "HumanLaneChanges",
            "LeadDetectionThreshold", "ForceStops", "IncreasedStoppedDistance", "WeatherPresets", "SpeedLimitController")

# Capabilities of THIS build. Navigation/SLC/v9-prediction/gears/weather producers are NOT installed, and the
# following/acceleration/curve weather consumers are not wired, so those rows stay hidden.
ACCEL_CAPABILITIES = Capabilities()
STOPPING_CAPABILITIES = StoppingCapabilities(stopped_distance=True, force_stop_inputs=True)


class LiveCP:
  """Always resolves the CURRENT UI CarParams; no CarParams means no openpilot longitudinal control."""
  def __init__(self, source):
    self._source = source

  def _cp(self):
    return self._source()

  @property
  def openpilotLongitudinalControl(self):
    cp = self._cp()
    return bool(cp is not None and cp.openpilotLongitudinalControl)

  def __getattr__(self, name):
    cp = self._cp()
    if cp is None:
      raise AttributeError(name)
    return getattr(cp, name)


_pill_state = None


def pill_visible() -> bool:
  """Whether the GAS / BRAKE pill is on the menu now (see menu_locks.gas_brake_pill_visible). Re-read twice a second at most."""
  global _pill_state
  if _pill_state is None:
    from openpilot.selfdrive.ui.bogpilot import menu_locks

    def read():
      try:
        from openpilot.selfdrive.ui.ui_state import ui_state
        return menu_locks.gas_brake_pill_visible(ui_state.CP, menu_locks.effective_disable_toggle())
      except Exception:
        return True   # when in doubt show it, as 0.9.7 did before it knew the car
    _pill_state = menu_locks.cached(read)
  return bool(_pill_state())


def root_entries(store, cp=None):
  """(key, title, description) for the page's top menu; pure data, no widgets.

  cp: optional CarParams (or the live proxy). The Speed Limit Controller entry is hidden for a car its consumer does not
  drive (no inert row); with no CarParams yet it shows, greyed out, like the other longitudinal entries."""
  entries = []
  for group in ("advanced", "profiles"):   # no "conditional": Conditional Experimental Mode is removed
    parent, title, _ack, keys = GROUPS[group]
    if group == "profiles" and store.honoured(mounts.PERSONALITIES_KEY):
      entries.append(("personalities", mounts.PERSONALITIES_TITLE, mounts.personalities_description()))
    if any(store.honoured(key) for key in keys):
      entries.append((group, title, HISTORICAL_DESCRIPTIONS.get(parent, "")))
  if store.honoured("QOLLongitudinal"):
    entries.append(("qol", "Quality of Life", ""))
  if store.honoured(mounts.SLC_KEY) and mounts.slc_page_supported(cp) is not False:
    entries.append(("slc", mounts.SLC_TITLE, mounts.slc_description()))   # 0.9.7 order: last
  return entries


def csc_visible(store, cp=None, key=CSC_KEY) -> bool:
  """Curve Speed Control / Map Curve Speed rows: on the cars their consumer drives (csc_platform.csc_row_visible: AP1
  Model S or X with openpilot longitudinal, Pre-AP with a calibrated pedal). With no CarParams yet they show greyed, like
  the rows above. Each row also follows its own Tuning Level."""
  if not store.honoured(key):
    return False
  try:
    real = cp._cp() if isinstance(cp, LiveCP) else cp
  except Exception:
    real = None
  if real is None:
    return True
  from openpilot.selfdrive.controls.lib.csc_platform import csc_row_visible
  return bool(csc_row_visible(real))


def curve_rows(store, cp=None):
  """(key, title, description) of the curve rows shown now, in page order; pure data, no widgets."""
  return [row for row in CURVE_ROWS if csc_visible(store, cp, row[0])]


def map_curve_shown_on(store) -> bool:
  """What the Map Curve Speed switch shows: its saved value only while Curve Speed Control is on. ap1_curve_speed
  ignores (and clears) map curve speeds while Curve Speed Control is off, so with CSC off the switch shows OFF and is
  disabled. Display only: turning CSC off never writes CSCMapCurvature, so the saved choice comes back when CSC is
  turned on again."""
  return bool(store.get_bool(CSC_KEY)) and bool(store.get_bool(MAP_CURVE_KEY))


def map_curve_gated(store) -> bool:
  """True while Map Curve Speed is locked by Curve Speed Control being off."""
  return not bool(store.get_bool(CSC_KEY))


def set_csc(store, on, can_edit=None, long_on=None, key=CSC_KEY) -> bool:
  """Write one curve row's toggle (blocking, read back). Refused unless editable now and openpilot longitudinal is on.
  A plain write: no adoption marker, so it never wakes the Longitudinal Tuning profiles. Map Curve Speed is also refused
  while Curve Speed Control is off (its switch is disabled then)."""
  if key not in (CSC_KEY, MAP_CURVE_KEY):
    return False
  if key == MAP_CURVE_KEY and map_curve_gated(store):
    return False
  if (can_edit is not None and not can_edit()) or (long_on is not None and not long_on()):
    return False
  try:
    store.put_bool(key, bool(on), block=True)
  except TypeError:
    store.put_bool(key, bool(on))
  store.invalidate()
  return store.get_bool(key) == bool(on)


def exp_disable_visible(store, cp=None) -> bool:
  """Disable in Experimental Mode sits with the curve rows: shown wherever Curve Speed Control is shown."""
  return csc_visible(store, cp, CSC_KEY)


def exp_disable_on(store) -> bool:
  """The saved Disable in Experimental Mode value (missing file: OFF)."""
  from openpilot.common.bogpilot_store import read_text
  try:
    text = read_text(EXP_DISABLE_KEY)   # same file and read rules as bogpilot_toggles.read_toggle
  except Exception:
    return False
  return text is not None and text.strip().lower() in ("1", "true", "on")


def exp_disable_shown_on(store) -> bool:
  """What the switch shows: its saved value only while Curve Speed Control is on (display only, like Map Curve Speed)."""
  return bool(store.get_bool(CSC_KEY)) and exp_disable_on(store)


def set_exp_disable(store, on, can_edit=None, long_on=None) -> bool:
  """Write Disable in Experimental Mode (file toggle). Refused unless editable now and openpilot longitudinal is on, and
  while Curve Speed Control is off (its switch is disabled then)."""
  if map_curve_gated(store):
    return False
  if (can_edit is not None and not can_edit()) or (long_on is not None and not long_on()):
    return False
  from openpilot.common.bogpilot_store import write_text   # same file as bogpilot_toggles.write_toggle ("1" / "0")
  if not write_text(EXP_DISABLE_KEY, "1" if on else "0"):
    return False
  return exp_disable_on(store) == bool(on)



STOP_HOLD_KEY = "StopHold"   # Tesla Tuning file store (TeslaTuningStopHold), seconds, read live by the planner (1 s cache)
STOP_HOLD_TITLE = "Stop Hold"
STOP_HOLD_DESC = ("How long a stop behind a close lead (closer than 15 m) is held after the plan asks to move off, so the "
                  "brake does not hunt at a standstill behind a stopped car. 0.00 s (Off) to 0.60 s in 0.05 s steps. "
                  "Off by default. With no lead, or a lead farther away, the stop is released as soon as the plan asks.")


def stop_hold_visible(store, cp=None) -> bool:
  """Stop Hold sits on Gas / Brake at every Tuning Level, shown when openpilot longitudinal is on."""
  if cp is None:
    return True
  return bool(getattr(cp, "openpilotLongitudinalControl", True))


def _stop_hold_row():
  from opendbc.car.tesla_ap1 import tesla_tuning
  return tesla_tuning.BY_KEY[STOP_HOLD_KEY]


def stop_hold_value_text() -> str:
  from opendbc.car.tesla_ap1 import tesla_tuning
  v = tesla_tuning.stored(STOP_HOLD_KEY)
  v = 0.0 if v is None else v
  return "Off" if v <= 0.0 else f"{v:.2f} s"


def stop_hold_default_text() -> str:
  return "Off"


def stop_hold_is_default() -> bool:
  from opendbc.car.tesla_ap1 import tesla_tuning
  v = tesla_tuning.stored(STOP_HOLD_KEY)
  return v is None or v <= 0.0


def nudge_stop_hold(direction: int, can_edit=None, long_on=None) -> float:
  """Step by 0.05 s within 0.00..0.60 s. Refused unless editable now and openpilot longitudinal is on."""
  from openpilot.selfdrive.ui.bogpilot import tesla_tuning_menu
  if (can_edit is not None and not can_edit()) or (long_on is not None and not long_on()):
    return tesla_tuning_menu.read_value(STOP_HOLD_KEY)
  return tesla_tuning_menu.nudge(STOP_HOLD_KEY, int(direction))


INCREASE_KEY = "CurveTargetSpeedIncrease"   # Tesla Tuning file store (TeslaTuningCurveTargetSpeedIncrease), read at start


def increase_visible(store, cp=None) -> bool:
  """Increase Curve Target Speed sits with the curve rows: shown wherever Curve Speed Control is shown, at every Tuning
  Level (it is no longer a Tesla Tuning row, which needed Advanced)."""
  return csc_visible(store, cp, CSC_KEY)


def increase_active(store) -> bool:
  """The saved increase is used only while Curve Speed Control and Map Curve Speed are both on (as the consumer gates
  them), so the row is disabled otherwise. Map Curve Speed follows its effective value (Tuning Level default when hidden)."""
  try:
    map_on = bool(store.toggle_bool(MAP_CURVE_KEY))
  except AttributeError:
    map_on = bool(store.get_bool(MAP_CURVE_KEY))
  return bool(store.get_bool(CSC_KEY)) and map_on


def _increase_menu():
  from openpilot.selfdrive.ui.bogpilot import tesla_tuning_menu
  return tesla_tuning_menu


def increase_row():
  from opendbc.car.tesla_ap1 import tesla_tuning
  return tesla_tuning.BY_KEY[INCREASE_KEY]


def increase_value_text() -> str:
  return _increase_menu().value_text(INCREASE_KEY) + " %"


def increase_default_text() -> str:
  return _increase_menu().default_text(INCREASE_KEY)


def increase_is_default() -> bool:
  return _increase_menu().is_default(INCREASE_KEY)


def nudge_increase(store, direction: int, can_edit=None, long_on=None) -> float:
  """Step by 1 % within 0..15 % (same store and step as the old Tesla Tuning row). Refused unless the page is
  editable, openpilot longitudinal is on, and Curve Speed Control and Map Curve Speed are both on."""
  menu = _increase_menu()
  if (can_edit is not None and not can_edit()) or (long_on is not None and not long_on()) or not increase_active(store):
    return menu.read_value(INCREASE_KEY)
  return menu.nudge(INCREASE_KEY, int(direction))


def tap_from_zero_visible(store, cp=None) -> bool:
  """Show the AP1 standstill tap-speed row under Gas / Brake: AP1 Model S, and AP1 Model X with openpilot longitudinal
  (hidden on any other known car)."""
  if not store.honoured(TAP_FROM_ZERO_KEY):
    return False
  return mounts.slc_supported(cp) is not False


def _is_metric(store) -> bool:
  return bool(store.get_bool("IsMetric", False))


def tap_from_zero_ms(store) -> float:
  """The stored setting in m/s (missing / invalid -> the 15 mph default, as the card and planner read it)."""
  from opendbc.car.tesla_ap1.op_long_set_speed import parse_tap_from_zero_ms
  return parse_tap_from_zero_ms(store.raw(TAP_FROM_ZERO_KEY))


def tap_from_zero_value_text(store) -> str:
  """'15 mph', or '24 km/h' with IsMetric. Display only: switching units never writes the stored m/s."""
  from opendbc.car.tesla_ap1.op_long_set_speed import format_tap_from_zero_display
  return format_tap_from_zero_display(tap_from_zero_ms(store), _is_metric(store))


def tap_from_zero_default_ms() -> float:
  """The existing default, 15 mph = 6.7056 m/s (op_long_set_speed.TAP_FROM_ZERO_DEFAULT_MS, the registry row "6.7056"),
  which parse_tap_from_zero_ms() returns for an unsaved key. No new number."""
  from opendbc.car.tesla_ap1.op_long_set_speed import parse_tap_from_zero_ms
  return parse_tap_from_zero_ms(None)


def tap_from_zero_default_mph() -> int:
  """The default in whole mph (15). Kept for callers that still name the default in mph."""
  from opendbc.car.tesla_ap1.op_long_set_speed import TAP_FROM_ZERO_DEFAULT_MPH
  return TAP_FROM_ZERO_DEFAULT_MPH


def tap_from_zero_default_text(store) -> str:
  from opendbc.car.tesla_ap1.op_long_set_speed import format_tap_from_zero_display
  return format_tap_from_zero_display(tap_from_zero_default_ms(), _is_metric(store))


def tap_from_zero_is_default(store) -> bool:
  """The shown (parsed) value is the default. A stored value the parser rejects is shown as the default, so it is too.
  Compared in m/s, not in the display unit: 24 km/h (6.667 m/s) is not the 15 mph default even though both round alike."""
  return abs(tap_from_zero_ms(store) - tap_from_zero_default_ms()) <= 1e-6


def reset_tap_from_zero(store, key, value, can_edit=None, long_on=None) -> None:
  """Section-reset writer: only the tap-speed key, only its existing default (m/s), under the same guards as the -/+
  buttons (offroad and openpilot longitudinal). A refused write raises so the reset row reports it instead of failing
  silently."""
  from opendbc.car.tesla_ap1.op_long_set_speed import format_ms_text
  try:
    ok = key == TAP_FROM_ZERO_KEY and abs(float(value) - tap_from_zero_default_ms()) <= 1e-6
  except (TypeError, ValueError):
    ok = False
  if not ok:
    raise PermissionError(f"{key} is not in this section")
  if (can_edit is not None and not can_edit()) or (long_on is not None and not long_on()):
    raise PermissionError(f"{key} was not reset")
  store.put(TAP_FROM_ZERO_KEY, format_ms_text(tap_from_zero_default_ms()), block=True)


def nudge_tap_from_zero(store, direction: int, can_edit=None) -> int:
  """Move the setting by one whole display unit (mph, or km/h with IsMetric) if the new value is in range (5-30 mph,
  8-48 km/h). The step starts from the shown (rounded) value and stores that whole unit as m/s. Returns the shown value."""
  from opendbc.car.tesla_ap1.op_long_set_speed import (
    format_ms_text, tap_from_zero_display_bounds, tap_from_zero_display_to_ms, tap_from_zero_display_value,
  )
  metric = _is_metric(store)
  shown = tap_from_zero_display_value(tap_from_zero_ms(store), metric)
  if can_edit is not None and not can_edit():
    return shown
  lo, hi = tap_from_zero_display_bounds(metric)
  nxt = shown + int(direction)
  if lo <= nxt <= hi:
    store.put(TAP_FROM_ZERO_KEY, format_ms_text(tap_from_zero_display_to_ms(nxt, metric)), block=True)
    return nxt
  return shown


class _NotifyingStore:
  """Forwards to the real store; after a write (or remove) of a REBOOT-class row it asks onroad_policy for the 0.9.7
  reboot prompt (once per page visit, only while the car is on). Reads and every other attribute pass straight through."""

  def __init__(self, store, page_key=PAGE_KEY):
    object.__setattr__(self, "_store", store)
    object.__setattr__(self, "_page_key", page_key)

  def __getattr__(self, name):
    return getattr(self._store, name)

  def _read_old(self, key, *, is_bool: bool = False):
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    try:
      if is_bool and hasattr(self._store, "get_bool"):
        return bool(self._store.get_bool(key))
      if hasattr(self._store, "raw"):
        return self._store.raw(key)
      if hasattr(self._store, "get"):
        return self._store.get(key)
    except Exception:
      pass
    return onroad_policy._UNSET

  def _notify(self, key, old=None, new=None, *, tracked: bool = False):
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    try:
      if tracked and old is not onroad_policy._UNSET:
        onroad_policy.row_changed(key, self._page_key, old=old, new=new)
      else:
        onroad_policy.row_changed(key, self._page_key)
    except Exception:
      pass

  def put(self, key, *args, **kw):
    old = self._read_old(key, is_bool=False)
    out = self._store.put(key, *args, **kw)
    new = self._read_old(key, is_bool=False) if args else None
    if new is None and args:
      new = args[0]
    self._notify(key, old, new, tracked=bool(args))
    return out

  def put_bool(self, key, *args, **kw):
    old = self._read_old(key, is_bool=True)
    out = self._store.put_bool(key, *args, **kw)
    new = bool(args[0]) if args else None
    self._notify(key, old, new, tracked=bool(args))
    return out

  def remove(self, key, *args, **kw):
    old = self._read_old(key, is_bool=False)
    out = self._store.remove(key, *args, **kw)
    self._notify(key, old, None, tracked=True)
    return out


def create_gas_brake_layout(store=None, cp_source=None, can_edit=None):
  """Lazy factory for the phase2 navigation Page. All arguments are injectable for native tests."""
  from openpilot.system.ui.widgets import Widget
  from openpilot.system.ui.widgets.list_view import button_item, toggle_item
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.selfdrive.ui.bogpilot.gated_actions import RESET_SECTION_TITLE, gated_value_step_item, reset_section_item
  from openpilot.selfdrive.ui.bogpilot import tuning_level
  from openpilot.system.ui.widgets.scroller_tici import Scroller
  from openpilot.selfdrive.ui.bogpilot import menu_locks
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help
  if store is None:
    from openpilot.common.bogpilot_store import ParamStore
    store = ParamStore()
  store = _NotifyingStore(store)   # reboot prompt for the start-read rows (onroad_policy.ROW_CLASS)
  if cp_source is None or can_edit is None:
    from openpilot.selfdrive.ui.ui_state import ui_state
    cp_source = cp_source or (lambda: ui_state.CP)
    if can_edit is None:
      # onroad_policy "gas_brake" = ONROAD (0.9.7 Longitudinal): editable while driving. The rows whose consumer reads
      # the param once at start are REBOOT in onroad_policy.ROW_CLASS and prompt through _NotifyingStore.
      from openpilot.selfdrive.ui.bogpilot import onroad_policy
      can_edit = onroad_policy.editor("gas_brake")
  cp = LiveCP(cp_source)

  class GasBrakeLayout(Widget):
    def __init__(self):
      super().__init__()
      self.store, self.cp, self.can_edit = store, cp, can_edit
      self.panel = None
      self.panel_title = ""
      self._shown = False
      self.lock = menu_locks.cached(lambda: menu_locks.long_lock(self.cp._cp(), menu_locks.effective_disable_toggle()))
      self._lock_row = menu_locks.note_row(self.lock, menu_locks.TITLE)
      self._navigator = None
      # When a setting can unlock the page, a button takes the user straight to it.
      self._jump_row = button_item(lambda: "Open: " + (self.lock().unlock_title if self._can_jump() else ""), "OPEN",
                                   callback=self._jump)
      self._jump_row.set_visible(self._can_jump)
      self._build_root()

    # The settings sidebar owns Back (top left); this page reports its own sub-panel title and steps up on request.
    @property
    def navigation_title(self):
      return self.panel_title

    def navigation_back(self):
      if self.panel is None:
        return False
      inner_back = getattr(self.panel, "navigation_back", None)
      if callable(inner_back) and inner_back():
        return True
      self.close_panel()
      return True

    def set_navigator(self, navigator):
      """The menu navigation (menu_097.MenuNavigation) hands itself over when it creates this page."""
      self._navigator = navigator

    def _can_jump(self):
      lock = self.lock()
      return bool(lock is not None and lock.unlock_toggle and self._navigator is not None
                  and self._navigator.can_open(*menu_locks.JUMP_TARGET))

    def _jump(self):
      if self._can_jump():
        self._navigator.open_page(*menu_locks.JUMP_TARGET)

    def _build_root(self):
      # Locked: say why and which setting (if any) unlocks it. The rows below stay greyed; nothing here enables them.
      from openpilot.selfdrive.ui.bogpilot.phase3_following import FollowingEditor, _manage_toggle_item
      from openpilot.selfdrive.ui.bogpilot.section_icons import GAS_BRAKE_SECTIONS, resolve_icon
      self.lock.refresh()
      items = [self._lock_row, self._jump_row]
      editor = FollowingEditor(self.cp, self.store, self.can_edit)
      curve_done = False

      self.curve_toggles = {}   # key -> toggle row, for the Map Curve Speed sync below

      def add_curve_rows():
        # Curve Speed Control and Map Curve Speed: their own on/off rows right below Longitudinal Tuning (outside it), so
        # they stay reachable with Longitudinal Tuning off.
        def curve_enabled():
          return bool(self.can_edit() and self.cp.openpilotLongitudinalControl)

        def map_enabled():
          # Map Curve Speed does nothing while Curve Speed Control is off: shown OFF and disabled then.
          return bool(curve_enabled() and not map_curve_gated(self.store))
        for ckey, ctitle, cdesc in curve_rows(self.store, self.cp):
          is_map = ckey == MAP_CURVE_KEY
          row = toggle_item(ctitle, cdesc, map_curve_shown_on(self.store) if is_map else self.store.get_bool(ckey),
                            enabled=map_enabled if is_map else curve_enabled,
                            callback=lambda on, k=ckey: set_csc(self.store, on, self.can_edit,
                                                                lambda: self.cp.openpilotLongitudinalControl, key=k),
                            icon=resolve_icon(ckey))
          self.curve_toggles[ckey] = row
          items.append(attach_help(row, ckey))
        if increase_visible(self.store, self.cp):
          # Increase Curve Target Speed, right below Map Curve Speed (moved here from Tesla Tuning).
          def increase_enabled():
            return bool(curve_enabled() and increase_active(self.store))

          def long_on():
            return bool(self.cp.openpilotLongitudinalControl)
          irow = increase_row()
          inc = gated_value_step_item(irow.title, irow.what, increase_value_text,
                                      on_minus=lambda: nudge_increase(self.store, -1, self.can_edit, long_on),
                                      on_plus=lambda: nudge_increase(self.store, 1, self.can_edit, long_on),
                                      button_width=200, enabled=increase_enabled,
                                      default_text=increase_default_text, is_default=increase_is_default, translate=tr)
          inc = attach_help(inc, INCREASE_KEY)
          inc.set_level_gate(None)   # driver preference next to the curve rows: not hidden below Tuning Level Advanced
          items.append(inc)
        if exp_disable_visible(self.store, self.cp):
          # Disable in Experimental Mode, right below Increase Curve Target Speed.
          def exp_disable_enabled():
            # Does nothing while Curve Speed Control is off: shown OFF and disabled then.
            return bool(curve_enabled() and not map_curve_gated(self.store))
          erow = toggle_item(EXP_DISABLE_TITLE, EXP_DISABLE_DESC, exp_disable_shown_on(self.store),
                             enabled=exp_disable_enabled,
                             callback=lambda on: set_exp_disable(self.store, on, self.can_edit,
                                                                 lambda: self.cp.openpilotLongitudinalControl),
                             icon=resolve_icon(EXP_DISABLE_KEY))
          self.curve_toggles[EXP_DISABLE_KEY] = erow
          items.append(attach_help(erow, EXP_DISABLE_KEY))
        if stop_hold_visible(self.store, self.cp):
          # Stop Hold: 0.00 s (Off, default) to 0.60 s in 0.05 s steps, after the curve rows. Read live by the planner.
          def stop_hold_enabled():
            return bool(self.can_edit() and self.cp.openpilotLongitudinalControl)

          def sh_long_on():
            return bool(self.cp.openpilotLongitudinalControl)
          sh = gated_value_step_item(STOP_HOLD_TITLE, STOP_HOLD_DESC, stop_hold_value_text,
                                     on_minus=lambda: nudge_stop_hold(-1, self.can_edit, sh_long_on),
                                     on_plus=lambda: nudge_stop_hold(1, self.can_edit, sh_long_on),
                                     button_width=200, enabled=stop_hold_enabled,
                                     default_text=stop_hold_default_text, is_default=stop_hold_is_default, translate=tr)
          sh.set_level_gate(None)
          items.append(sh)


      def sync_map_curve():
        # Every frame (also on the comma 4, which draws this page off screen): Map Curve Speed shows its saved value only
        # while Curve Speed Control is on, so turning CSC off / on updates it at once.
        row = self.curve_toggles.get(MAP_CURVE_KEY)
        if row is not None:
          row.action_item.set_state(map_curve_shown_on(self.store))
        erow = self.curve_toggles.get(EXP_DISABLE_KEY)
        if erow is not None:
          erow.action_item.set_state(exp_disable_shown_on(self.store))

      self.sync_map_curve = sync_map_curve

      for key, title, desc in root_entries(self.store, self.cp):
        if not curve_done and key in ("qol", "slc"):
          add_curve_rows()   # Longitudinal Tuning hidden by the Tuning Level: same place, just above
          curve_done = True
        if key == "personalities":
          # 0.9.7 longitudinal_settings.cc:299-304: one combined switch + MANAGE row; MANAGE only while the switch is on.
          item = _manage_toggle_item(title, desc, editor.on(mounts.PERSONALITIES_KEY),
                                     lambda v: editor.write(mounts.PERSONALITIES_KEY, bool(v)),
                                     lambda: editor.can_edit(mounts.PERSONALITIES_KEY),
                                     lambda: self.open_panel("personalities"),
                                     lambda: editor.on(mounts.PERSONALITIES_KEY),
                                     icon=resolve_icon(GAS_BRAKE_SECTIONS[key]))
          item.action_item.set_enabled(lambda: self.cp.openpilotLongitudinalControl)
          items.append(attach_help(item, "group:" + key))
        else:
          # 0.9.7 section icon on the MANAGE row (section_icons.GAS_BRAKE_SECTIONS); none on the rows inside.
          items.append(attach_help(button_item(title, "MANAGE", desc, callback=lambda k=key: self.open_panel(k),
                                              enabled=lambda: self.cp.openpilotLongitudinalControl,
                                              icon=resolve_icon(GAS_BRAKE_SECTIONS.get(key, ""))), "group:" + key))
        if key == "profiles" and not curve_done:
          add_curve_rows()
          curve_done = True
      if not curve_done:
        add_curve_rows()
      # AP1 Model S, and AP1 Model X with openpilot longitudinal (mounts.slc_supported(cp) is not False), with the same no-car rule as the Speed Limit Controller
      # entry above: with no CarParams yet the rows show greyed, hidden only on a known non-AP1 car. The buttons are gated (gated_actions.py).
      # One value row [-] [value] [+] (was a text row plus a button row) and its own section reset row: same two rows,
      # same gates. As on the old rows, the row itself stays enabled (its help still opens); its buttons and the reset
      # are locked unless offroad with openpilot longitudinal (the same lock the old button row had).
      if tap_from_zero_visible(self.store, self.cp):
        def tap_enabled():
          return bool(self.can_edit() and self.cp.openpilotLongitudinalControl)

        def long_on():
          return bool(self.cp.openpilotLongitudinalControl)
        tap = gated_value_step_item(TAP_FROM_ZERO_TITLE, TAP_FROM_ZERO_DESC, lambda: tap_from_zero_value_text(self.store),
                                    on_minus=lambda: nudge_tap_from_zero(self.store, -1, self.can_edit),
                                    on_plus=lambda: nudge_tap_from_zero(self.store, 1, self.can_edit),
                                    button_width=200, enabled=tap_enabled,
                                    default_text=lambda: tap_from_zero_default_text(self.store),
                                    is_default=lambda: tap_from_zero_is_default(self.store), translate=tr)
        items.append(attach_help(tap, TAP_FROM_ZERO_KEY))
        # Reset writes only AP1TapFromZeroMs back to its existing default (tap_from_zero_default_ms, 15 mph in m/s).
        reset = reset_section_item(lambda: {TAP_FROM_ZERO_KEY: tap_from_zero_default_ms()} if tap_enabled() else {},
                                   lambda k, v: reset_tap_from_zero(self.store, k, v, self.can_edit, long_on),
                                   title=lambda: tr(RESET_SECTION_TITLE), enabled=tap_enabled)
        attach_help(reset, "section.reset_defaults")
        # Shown exactly while the tap-speed row is shown (its car gate above and its Tuning Level gate).
        reset.set_visible(lambda: tap.is_visible)
        reset.set_level_gate(lambda: tuning_level.row_visible(TAP_FROM_ZERO_KEY))
        items.append(reset)
      self.root = Scroller(items, line_separator=True, spacing=0)

    def open_panel(self, key):
      if key == "qol":
        widget = StoppingSettingsLayout(self.store, self.cp, STOPPING_CAPABILITIES, can_edit=self.can_edit, start_page="qol")
      elif key == "personalities":
        widget = mounts.make_personalities_panel(self.store, self.cp, self.can_edit)
      elif key == "slc":
        widget = mounts.make_slc_panel(self.store, self.cp, self.can_edit)
      elif key == "profiles":
        widget = make_settings(key, self.store, ACCEL_CAPABILITIES, self.cp, self.can_edit,
                               extra_items=mounts.longitudinal_tuning_items(self.store, self.cp, self.can_edit))
      else:
        widget = make_settings(key, self.store, ACCEL_CAPABILITIES, self.cp, self.can_edit)
      title = next(title for k, title, _ in root_entries(self.store, self.cp) if k == key)
      self.close_panel()
      self.panel, self.panel_title = widget, title
      if self._shown:
        widget.show_event()

    def close_panel(self):
      if self.panel is not None:
        self.panel.hide_event()
      self.panel, self.panel_title = None, ""

    def show_event(self):
      super().show_event()
      self._shown = True
      self.store.invalidate()
      self._build_root()
      self.root.show_event()
      if self.panel is not None:
        self.panel.show_event()

    def hide_event(self):
      self._shown = False
      if self.panel is not None:
        self.panel.hide_event()
      self.root.hide_event()
      super().hide_event()

    def _render(self, rect):
      if self.panel is None:
        getattr(self, "sync_map_curve", lambda: None)()
        self.root.render(rect)
        return
      if rect.width > 0 and rect.height > 0:
        self.panel.render(rect)

  return GasBrakeLayout()
