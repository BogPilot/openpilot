import math
import numpy as np

from opendbc.car.structs import car
from openpilot.common.constants import CV


# WARNING: this value was determined based on the model's training distribution,
#          model predictions above this speed can be unpredictable
# V_CRUISE's are in kph
V_CRUISE_MIN = 8
V_CRUISE_MAX = 145
V_CRUISE_UNSET = 255
V_CRUISE_INITIAL = 40
# Open choice (pedal capture speed): Pre-AP pedal FULL capture uses SetSpeedLimit (limit + offset) when it is on and fresh (True,
# default) or always the exact vEgo (False).
PREAP_FULL_USE_SET_SPEED_LIMIT = True
# Pre-AP pedal, no SetSpeedLimit: a PULL engage (the first pull's display set and the FULL capture of a second pull or a re-engage with
# nothing stored) takes the higher of the current speed (rounded to the display unit, NAP preap/engagement.py:243-246 @ cc39c7fa) and
# openpilot 1.0's starting max speed floor, 25 mph / 40 km/h (1.0 cruise.py initialize_v_cruise: max(vEgo, InitialCruiseSpeedKph) with
# its default 40 km/h; V_CRUISE_INITIAL here). Driving faster than the floor, the current speed is used, as in 1.0. Not floored: a tip
# entry (latches the current speed, the AP1 tap rules), a restored last set, a SetSpeedLimit set (limit + offset), the from-stop speed
# at a standstill with Pre-AP From-Stop Speed or Pre AP Auto Speed ON. False = the 0.11.2 behaviour: no floor, 0 at a standstill with
# both toggles OFF.
PREAP_ENGAGE_FLOOR = True
PREAP_ENGAGE_FLOOR_MPH = 25.0   # 1.0's 40 km/h default shown in miles per hour (round(40 / 1.609344) = 25), a whole display unit
# Open choice kept from 0.11.2: from a stop the driver's from-stop speed (AP1TapFromZeroMs, the AP1 Standstill Tap Speed row) replaces
# the floor when Pre-AP From-Stop Speed or Pre AP Auto Speed is ON. False = the floor always.
PREAP_FROM_STOP_REPLACES_FLOOR = True
PREAP_STANDSTILL_MS = 0.1   # same bound as preap/engagement.py STANDSTILL_SPEED_MS
# Pre-AP pedal re-engage: a pull that re-engages speed control restores the LAST speed-control set of this drive. Always on (no
# toggle, no constant). An up/down tip entry always latches the current speed instead. With Pre AP Auto Speed ON a pull engages
# the automatic speed and never restores (PreapPullPolicy). The first engage of a drive (nothing stored) captures as before. The
# stored set lives in card's memory only, so a new drive (card restart) starts empty.
# A re-engage at a standstill restores too (True): the standstill hold keeps the car at 0 until the driver presses and releases
# the accelerator, so the restored set only applies once the driver has started moving. False = a standstill re-engage
# captures as a first engage does (NAP 0, or the from-stop speed with that toggle on).
PREAP_RESTORE_AT_STANDSTILL = True


class PreapPullPolicy:
  """Pre-AP pedal: what a pull engage of speed control sets, from the two Pre-AP toggles (read once when card starts).

  auto_speed (Pre AP Auto Speed, default OFF): ON = the pull engages an automatic speed (SetSpeedLimit / the planner SLC);
  it never restores, and from a stop it uses the from-stop speed (the behaviour before this toggle split).
  from_stop (Pre-AP From-Stop Speed, default OFF, Auto Speed OFF only): OFF = a pull engage takes the higher of the current
  speed and 1.0's 25 mph / 40 km/h floor (PREAP_ENGAGE_FLOOR; at a standstill that is the floor, the car stays held at 0 until the
  driver presses and releases the accelerator). ON = a standstill engage (pull or tip) takes the from-stop speed (AP1TapFromZeroMs),
  and that wins over the floor and over restoring the last set at a standstill; a moving pull is max(current speed, floor, from-stop).
  A moving pull with Auto Speed OFF restores the last set, else the floored rounded current speed. A tip entry never restores and
  never takes the floor (it latches the current speed)."""

  def __init__(self, auto_speed: bool = False, from_stop: bool = False):
    self.auto_speed = bool(auto_speed)
    self.from_stop_toggle = bool(from_stop)

  @classmethod
  def read(cls) -> "PreapPullPolicy":
    """Both toggles from opendbc tesla_ap1/preap/params.py; any read problem is OFF (the defaults)."""
    try:
      from opendbc.car.tesla_ap1.preap.params import preap_auto_speed, preap_from_stop_speed
      return cls(preap_auto_speed(), preap_from_stop_speed())
    except Exception:
      return cls()

  def use_from_stop(self) -> bool:
    """A FULL that starts at a stop (or the first pull's display set at a stop) takes the from-stop speed."""
    return self.auto_speed or self.from_stop_toggle

  def restore_allowed(self, v_ego_ms: float) -> bool:
    """A pull may restore the last set: never with Auto Speed ON; at a standstill not while the from-stop toggle is ON."""
    if self.auto_speed:
      return False
    standstill = not (float(v_ego_ms) >= PREAP_STANDSTILL_MS)
    return not (standstill and self.from_stop_toggle)


def preap_round_kph(v_ego_ms: float, is_metric: bool) -> float:
  """NAP _capture_target_speed: current speed rounded half-up to whole km/h or whole mph, returned in km/h, never below 0."""
  uom = 1.0 if is_metric else CV.MPH_TO_KPH
  return max(int(max(float(v_ego_ms), 0.0) * CV.MS_TO_KPH / uom + 0.5) * uom, 0.0)


def preap_engage_floor_kph(is_metric: bool) -> float:
  """1.0's starting max speed floor for a Pre-AP pull engage in km/h: 40 km/h, or 25 mph (40.2336 km/h) on an imperial car.
  0.0 with PREAP_ENGAGE_FLOOR False (no floor)."""
  if not PREAP_ENGAGE_FLOOR:
    return 0.0
  return float(V_CRUISE_INITIAL) if is_metric else PREAP_ENGAGE_FLOOR_MPH * CV.MPH_TO_KPH


def preap_engage_kph(v_ego_ms: float, is_metric: bool) -> float:
  """A Pre-AP pull engage with nothing to restore and no limit: the rounded current speed, at least the 1.0 floor, in km/h."""
  return max(preap_round_kph(v_ego_ms, is_metric), preap_engage_floor_kph(is_metric))
IMPERIAL_INCREMENT = round(CV.MPH_TO_KPH, 1)  # round here to avoid rounding errors incrementing set speed

ButtonEvent = car.CarState.ButtonEvent
ButtonType = car.CarState.ButtonEvent.Type
CRUISE_LONG_PRESS = 50
CRUISE_NEAREST_FUNC = {
  ButtonType.accelCruise: math.ceil,
  ButtonType.decelCruise: math.floor,
}
CRUISE_INTERVAL_SIGN = {
  ButtonType.accelCruise: +1,
  ButtonType.decelCruise: -1,
}


class VCruiseHelper:
  def __init__(self, CP):
    self.CP = CP
    self.v_cruise_kph = V_CRUISE_UNSET
    self.v_cruise_cluster_kph = V_CRUISE_UNSET
    self.v_cruise_kph_last = 0
    self.button_timers = {ButtonType.decelCruise: 0, ButtonType.accelCruise: 0}
    self.button_change_states = {btn: {"standstill": False, "enabled": False} for btn in self.button_timers}
    # Tesla Pre-AP with pedal: detent-aware stalk tips (opendbc tesla_ap1/stalk_repeat.py), the same state machine AP1 openpilot long
    # uses, instead of the stock 50-tick +-5 long press. Other cars keep the stock timer logic untouched.
    self._tesla_rpt = None
    self._tesla_press = {"ok": False, "base_units": 0, "dir": 0}
    self.tesla_dt = 0.01   # card runs at 100 Hz
    # Pre-AP pedal: the last speed-control set of this drive (kph), restored by a pull re-engage (always on).
    self.preap_last_set_kph: float | None = None
    self._preap = str(getattr(CP, "carFingerprint", "") or "") == "TESLA_PREAP_MODELS"
    if self._preap:
      from opendbc.car.tesla_ap1.stalk_repeat import StalkTipRepeat
      self._tesla_rpt = StalkTipRepeat()

  @property
  def v_cruise_initialized(self):
    return self.v_cruise_kph != V_CRUISE_UNSET

  def update_v_cruise(self, CS, enabled, is_metric):
    self.v_cruise_kph_last = self.v_cruise_kph

    if CS.cruiseState.available:
      if not self.CP.pcmCruise:
        # if stock cruise is completely disabled, then we can use our own set speed logic
        if self._tesla_rpt is not None:
          self._update_v_cruise_tesla_detent(CS, enabled, is_metric)
        else:
          self._update_v_cruise_non_pcm(CS, enabled, is_metric)
        self.v_cruise_cluster_kph = self.v_cruise_kph
        self.update_button_timers(CS, enabled)
      else:
        self.v_cruise_kph = CS.cruiseState.speed * CV.MS_TO_KPH
        self.v_cruise_cluster_kph = CS.cruiseState.speedCluster * CV.MS_TO_KPH
        if CS.cruiseState.speed == 0:
          self.v_cruise_kph = V_CRUISE_UNSET
          self.v_cruise_cluster_kph = V_CRUISE_UNSET
        elif CS.cruiseState.speed == -1:
          self.v_cruise_kph = -1
          self.v_cruise_cluster_kph = -1
    else:
      self.v_cruise_kph = V_CRUISE_UNSET
      self.v_cruise_cluster_kph = V_CRUISE_UNSET

  def _update_v_cruise_non_pcm(self, CS, enabled, is_metric):
    # handle button presses. TODO: this should be in state_control, but a decelCruise press
    # would have the effect of both enabling and changing speed is checked after the state transition
    if not enabled:
      return

    long_press = False
    button_type = None

    v_cruise_delta = 1. if is_metric else IMPERIAL_INCREMENT

    for b in CS.buttonEvents:
      if b.type.raw in self.button_timers and not b.pressed:
        if self.button_timers[b.type.raw] > CRUISE_LONG_PRESS:
          return  # end long press
        button_type = b.type.raw
        break
    else:
      for k, timer in self.button_timers.items():
        if timer and timer % CRUISE_LONG_PRESS == 0:
          button_type = k
          long_press = True
          break

    if button_type is None:
      return

    # Don't adjust speed when pressing resume to exit standstill
    cruise_standstill = self.button_change_states[button_type]["standstill"] or CS.cruiseState.standstill
    if button_type == ButtonType.accelCruise and cruise_standstill:
      return

    # Don't adjust speed if we've enabled since the button was depressed (some ports enable on rising edge)
    if not self.button_change_states[button_type]["enabled"]:
      return

    v_cruise_delta = v_cruise_delta * (5 if long_press else 1)
    if long_press and self.v_cruise_kph % v_cruise_delta != 0:  # partial interval
      self.v_cruise_kph = CRUISE_NEAREST_FUNC[button_type](self.v_cruise_kph / v_cruise_delta) * v_cruise_delta
    else:
      self.v_cruise_kph += v_cruise_delta * CRUISE_INTERVAL_SIGN[button_type]

    # If set is pressed while overriding, clip cruise speed to minimum of vEgo
    if CS.gasPressed and button_type in (ButtonType.decelCruise, ButtonType.setCruise):
      self.v_cruise_kph = max(self.v_cruise_kph, CS.vEgo * CV.MS_TO_KPH)

    self.v_cruise_kph = np.clip(round(self.v_cruise_kph, 1), V_CRUISE_MIN, V_CRUISE_MAX)

  def _update_v_cruise_tesla_detent(self, CS, enabled, is_metric):
    """Tesla Pre-AP pedal set speed from the raw SpdCtrlLvr detent (BogPilot 0.11.2).
    Moving: the first UP tap leaves SLC and steps up from the current cruise target speed (the set before the tap):
    light +1, deep +5 display units (slc_raise.up_tap_from_target_ms), never below travel +1 / the next 5 above travel; a
    light up tap that reaches the deep detent while held becomes target +5 once. The first DOWN tap leaves SLC and latches
    the current travel speed (opendbc tesla_ap1
    slc_raise.tap_travel_latch_ms, the same helper and rounding as AP1 Model S / X) moved in the direction of the tap:
    light +-1, deep to the next / previous multiple of 5 (slc_raise.first_tap_set_ms); a light tap that reaches the deep
    detent while held becomes that multiple of 5 once, and a held first tap does not repeat. With the gas pressed the first tap latches the pressed speed, no step.
    Later taps follow the standard up/down steps from that tap latch: light +-1, then +-1 every
    0.2 s after 0.35 s while held; deep to the next / previous 5. If CSC or a lead has already slowed the car below that
    tap latch, a later down tap sets the current travel speed -1 / the previous 5 below it when the standard step would
    stay above that; a later
    up tap keeps stepping up from its latch (slc_raise.UP_TAP_MAY_PULL_DOWN_TO_TRAVEL).
    A later tap with the gas pressed latches the current (pressed) travel speed.
    Stopped (vEgo < LATCH_MIN_MS) the older rules below stay:
    Light (16 up / 32 down): +-1 display unit on the press, then after 0.35 s +-1 every 0.2 s while held.
    Deep (4 up / 8 down), or light then deep: one step to the next / previous 5, never repeats. Release resets.
    Whole display unit rounding of the base before every step. The stock guards stay: no change if long was not ours when the lever
    went down, none on a resume tip out of standstill, and a down tip with the gas pressed never goes below vEgo."""
    from opendbc.car.tesla_ap1.stalk_repeat import lever_to_dir_deep
    from opendbc.car.tesla_ap1.slc_raise import (tap_travel_latch_ms, first_tap_set_ms, UP_TAP_MAY_PULL_DOWN_TO_TRAVEL,
                                                up_tap_from_target_ms)
    bp = getattr(CS, "bogpilot", None)
    try:
      lvr = int(getattr(bp, "spdCtrlLvr", 0) or 0)
    except (TypeError, ValueError):
      lvr = 0
    direction, deep = lever_to_dir_deep(lvr)
    if not enabled:
      self._tesla_tap_latch_kph = 0.0   # a tap latch only steps down within the engagement it was made in
      self._tesla_travel_ref_kph = 0.0
    events = self._tesla_rpt.update(direction, deep, self.tesla_dt)
    if direction == 0:
      self._tesla_press = {"ok": False, "base_units": 0, "dir": 0}
      return
    unit = 1.0 if is_metric else CV.MPH_TO_KPH

    def cur_units() -> int:
      v = float(self.v_cruise_kph)
      if v < V_CRUISE_MIN and direction > 0:
        # a 0 set (NAP standstill engage, nothing restored): an up tip steps from the current speed, as NAP's accel tip
        # max(set, current) (NAP preap/engagement.py:217-222 @ cc39c7fa), so a tip after driving off with the accelerator
        # starts where the car is. A down tip never lifts a 0 set (below).
        v = max(v, preap_round_kph(float(getattr(CS, "vEgo", 0.0) or 0.0), bool(is_metric)))
      return int(math.floor(round(v / unit, 4) + 0.5))
    latch_ms = None
    for ev in events:
      if ev in ("press_light", "press_deep"):
        standstill = bool(CS.cruiseState.standstill)
        ok = bool(enabled) and not (direction > 0 and standstill)
        latch_ms = tap_travel_latch_ms(float(getattr(CS, "vEgo", 0.0) or 0.0), bool(is_metric)) if ok else None
        self._tesla_press = {"ok": ok, "base_units": cur_units(), "dir": direction, "latched": latch_ms is not None,
                             "latch_before_kph": float(getattr(self, "_tesla_tap_latch_kph", 0.0) or 0.0)}
        if latch_ms is not None:
          # Moving: the first tap latches the travel speed +-1 (light) or the next / previous 5 (deep), with the gas pressed the
          # travel speed itself. A light first tap that reaches the deep detent is upgraded once (below); it never repeats.
          # A later tap, up or down, falls through to the standard steps from the tap latch.
          prev_kph = float(getattr(self, "_tesla_tap_latch_kph", 0.0) or 0.0)
          # A tap with the gas pressed always latches the pressed travel speed (first or later), never a step below it.
          later = prev_kph > 0.0 and abs(float(self.v_cruise_kph) - prev_kph) < 0.05 and not bool(CS.gasPressed)
          if not later:
            first_ms = latch_ms if bool(CS.gasPressed) else first_tap_set_ms(latch_ms, direction, ev == "press_deep", bool(is_metric))
            # Only a real cruise target: a 0 set keeps the travel-speed rule (cur_units steps an up tip from the current speed).
            up_target_units = int(self._tesla_press["base_units"]) if float(self.v_cruise_kph) >= V_CRUISE_MIN else 0
            if direction > 0 and not bool(CS.gasPressed) and up_target_units > 0:
              # First moving up tap: step up from the current cruise target speed (light +1, deep +5), not the travel speed.
              target_ms = up_target_units * unit * CV.KPH_TO_MS
              first_ms = up_tap_from_target_ms(target_ms, latch_ms, ev == "press_deep", bool(is_metric))
              self._tesla_press["first_up_target_ms"] = float(target_ms)
            new_kph = round(first_ms * CV.MS_TO_KPH, 1)
            self.v_cruise_kph = float(np.clip(round(new_kph, 1), V_CRUISE_MIN, V_CRUISE_MAX))
            self._tesla_tap_latch_kph = float(self.v_cruise_kph)
            self._tesla_travel_ref_kph = float(round(latch_ms * CV.MS_TO_KPH, 1))
            self._tesla_press["first_travel_ms"] = 0.0 if bool(CS.gasPressed) else float(latch_ms)
            continue
          self._tesla_press["latched"] = False
      if (ev == "upgrade" and self._tesla_press.get("latched") and direction > 0
          and float(self._tesla_press.get("first_up_target_ms", 0.0) or 0.0) > 0.0):
        # A light first up tap reached the deep detent while held: the cruise target +5, once.
        deep_ms = up_tap_from_target_ms(float(self._tesla_press["first_up_target_ms"]),
                                       float(self._tesla_press.get("first_travel_ms", 0.0) or 0.0) or None, True, bool(is_metric))
        self.v_cruise_kph = float(np.clip(round(deep_ms * CV.MS_TO_KPH, 1), V_CRUISE_MIN, V_CRUISE_MAX))
        self._tesla_tap_latch_kph = float(self.v_cruise_kph)
        continue
      if ev == "upgrade" and self._tesla_press.get("latched") and float(self._tesla_press.get("first_travel_ms", 0.0) or 0.0) > 0.0:
        # A light first tap reached the deep detent while held: the next / previous 5 from the travel speed, once.
        deep_ms = first_tap_set_ms(float(self._tesla_press["first_travel_ms"]), direction, True, bool(is_metric))
        self.v_cruise_kph = float(np.clip(round(deep_ms * CV.MS_TO_KPH, 1), V_CRUISE_MIN, V_CRUISE_MAX))
        self._tesla_tap_latch_kph = float(self.v_cruise_kph)
        continue
      if not self._tesla_press["ok"] or self._tesla_press.get("latched"):
        continue
      cur = cur_units()
      if ev == "press_light":
        new = cur + direction
      elif ev == "repeat":
        new = cur + direction
      else:   # press_deep / upgrade: next / previous multiple of 5 (from the press base unless light repeats already moved the set)
        ref = cur if self._tesla_rpt.repeats else int(self._tesla_press["base_units"])
        if direction > 0:
          new = (ref // 5 + 1) * 5
        else:
          new = ref - 5 if ref % 5 == 0 else (ref // 5) * 5
      v = round(new * unit, 1)
      if CS.gasPressed and direction < 0:
        v = max(v, CS.vEgo * CV.MS_TO_KPH)
      # Later taps keep the standard step, unless CSC or a lead has already slowed the car below the tap latch.
      # Then take the current travel speed if the standard step would stay above it.
      latch_before_kph = float(self._tesla_press.get("latch_before_kph", 0.0) or 0.0)
      travel_now = tap_travel_latch_ms(float(getattr(CS, "vEgo", 0.0) or 0.0), bool(is_metric))
      if travel_now is not None and latch_before_kph > 0.0 and not CS.gasPressed:
        travel_kph = round(float(travel_now) * CV.MS_TO_KPH, 1)
        if travel_kph > 0.0 and travel_kph < latch_before_kph - 0.05:
          ref_kph = float(getattr(self, "_tesla_travel_ref_kph", 0.0) or 0.0)
          if (not (ref_kph > 0.0 and travel_kph >= ref_kph - 0.05) and (direction < 0 or UP_TAP_MAY_PULL_DOWN_TO_TRAVEL)
              and v > travel_kph + 0.05):
            pulled_ms = first_tap_set_ms(float(travel_now), direction, ev in ("press_deep", "upgrade"), bool(is_metric))
            v = min(v, round(pulled_ms * CV.MS_TO_KPH, 1))
            self._tesla_travel_ref_kph = travel_kph
      if direction < 0 and v < V_CRUISE_MIN and float(self.v_cruise_kph) < V_CRUISE_MIN:
        continue   # a down tip on a 0 set stays 0 (NAP clamps at 0); the 8 km/h floor would raise it
      self.v_cruise_kph = float(np.clip(round(v, 1), V_CRUISE_MIN, V_CRUISE_MAX))
      if float(getattr(self, "_tesla_tap_latch_kph", 0.0) or 0.0) > 0.0:
        # Keep the tap-latch marker on the set the later standard steps just chose, so the next tap is still "later".
        self._tesla_tap_latch_kph = float(self.v_cruise_kph)

  def update_button_timers(self, CS, enabled):
    # increment timer for buttons still pressed
    for k in self.button_timers:
      if self.button_timers[k] > 0:
        self.button_timers[k] += 1

    for b in CS.buttonEvents:
      if b.type.raw in self.button_timers:
        # Start/end timer and store current state on change of button pressed
        self.button_timers[b.type.raw] = 1 if b.pressed else 0
        self.button_change_states[b.type.raw] = {"standstill": CS.cruiseState.standstill, "enabled": enabled}

  def note_preap_long_set(self, long_active: bool) -> None:
    """Pre-AP pedal: remember the set speed while speed control is active (carControl.longActive). Steering-only sets (the
    first-pull display set, tips while steering only) are never stored. Tips in speed control update it as they move the set."""
    if self._preap and long_active and self.v_cruise_initialized and V_CRUISE_MIN <= float(self.v_cruise_kph) <= V_CRUISE_MAX:
      self.preap_last_set_kph = float(self.v_cruise_kph)

  def preap_restore_kph(self, v_ego_ms: float) -> float | None:
    """The set a Pre-AP pull re-engage restores, or None (not Pre-AP, first engage of the drive, or a standstill re-engage
    with PREAP_RESTORE_AT_STANDSTILL False): then the caller captures as before. The caller applies PreapPullPolicy first."""
    if not self._preap or self.preap_last_set_kph is None:
      return None
    if not PREAP_RESTORE_AT_STANDSTILL and not (float(v_ego_ms) >= PREAP_STANDSTILL_MS):
      return None
    return float(min(self.preap_last_set_kph, V_CRUISE_MAX))

  def restore_preap_set(self, kph: float) -> None:
    self.v_cruise_kph = float(kph)
    self.v_cruise_cluster_kph = self.v_cruise_kph

  def capture_preap_full(self, v_ego_ms: float, set_limit_kph: float = 0.0, is_metric: bool | None = None,
                         from_stop_kph: float = 0.0, tip_entry: bool = False) -> None:
    """Pre-AP pedal: set speed on the FULL capture edge (second pull while moving, or the standstill hold released by the
    accelerator). SetSpeedLimit fresh -> limit + offset (clipped as initialize_v_cruise does); otherwise the exact vEgo, as NAP
    captures the current speed (NAP preap/engagement.py:142,243-246 @ e99f4dc75; NAP rounds to the display unit). Never
    the 8 km/h V_CRUISE_MIN floor; a pull (not a tip entry) takes at least 1.0's 25 mph / 40 km/h floor (preap_engage_kph).
    No resume path here: a pull re-engage restores the last set through preap_restore_kph / restore_preap_set (card.py) instead of calling this."""
    if set_limit_kph > 0.0:
      self.v_cruise_kph = int(round(np.clip(set_limit_kph, V_CRUISE_MIN, V_CRUISE_MAX)))
    elif is_metric is None:
      self.v_cruise_kph = float(min(max(float(v_ego_ms), 0.0) * CV.MS_TO_KPH, V_CRUISE_MAX))
    else:
      # NAP rounding to the display unit. from_stop_kph > 0 only for a FULL that started at a stop. Default: passed on
      # the FULL entry itself (vEgo ~0), so the set is exactly the from-stop value; v3 option: on the hold release, as a minimum.
      v = preap_round_kph(v_ego_ms, bool(is_metric))
      standstill = not (float(v_ego_ms) >= PREAP_STANDSTILL_MS)
      if not tip_entry and not (standstill and from_stop_kph > 0.0 and PREAP_FROM_STOP_REPLACES_FLOOR):
        # 1.0's starting max speed floor (25 mph / 40 km/h) on a pull; a tip entry latches the current speed (AP1 tap rules), and a
        # standstill pull with the from-stop speed on (from_stop_kph > 0) takes exactly that speed
        v = max(v, preap_engage_floor_kph(bool(is_metric)))
      if from_stop_kph > 0.0:
        v = max(v, float(from_stop_kph))
      self.v_cruise_kph = float(min(v, V_CRUISE_MAX))
    self.v_cruise_cluster_kph = self.v_cruise_kph

  def initialize_v_cruise(self, CS, experimental_mode: bool, set_limit_kph: float = 0.0, preap_from_stop_kph: float | None = None,
                          is_metric: bool = False, preap_restore_kph: float | None = None) -> None:
    # initializing is handled by the PCM
    if self.CP.pcmCruise:
      return

    if preap_restore_kph is not None and self._preap:
      # Pre-AP pedal pull re-engage: show (and keep) the last speed-control set of this drive; wins over SetSpeedLimit.
      self.restore_preap_set(preap_restore_kph)
      return

    if preap_from_stop_kph is not None and set_limit_kph <= 0.0:
      # Pre-AP pedal first pull (steering only; card passes preap_from_stop_kph only there). Moving: the rounded current speed, at
      # least 1.0's 25 mph / 40 km/h floor. At a stop: the from-stop speed when Pre-AP From-Stop Speed or Pre AP Auto Speed is ON
      # (preap_from_stop_kph > 0), else the floor (0.11.2 showed 0 here). The FULL capture re-sets it (capture_preap_full).
      v = float(getattr(CS, "vEgo", 0.0) or 0.0)
      floor = preap_engage_floor_kph(is_metric)
      if v >= PREAP_STANDSTILL_MS:
        kph = preap_engage_kph(v, is_metric)
      elif float(preap_from_stop_kph) > 0.0 and PREAP_FROM_STOP_REPLACES_FLOOR:
        kph = float(preap_from_stop_kph)
      else:
        kph = floor if floor > 0.0 else float(preap_from_stop_kph)
      self.v_cruise_kph = float(min(kph, V_CRUISE_MAX))
      self.v_cruise_cluster_kph = self.v_cruise_kph
      return

    if any(b.type in (ButtonType.accelCruise, ButtonType.resumeCruise) for b in CS.buttonEvents) and self.v_cruise_initialized:
      self.v_cruise_kph = self.v_cruise_kph_last
    elif set_limit_kph > 0.0:
      # BogPilot: SetSpeedLimit (0.9.7 drive_helpers.py:157-158 @568fea947): posted limit + SLC offset, clipped as below.
      self.v_cruise_kph = int(round(np.clip(set_limit_kph, V_CRUISE_MIN, V_CRUISE_MAX)))
    else:
      self.v_cruise_kph = int(round(np.clip(CS.vEgo * CV.MS_TO_KPH, V_CRUISE_INITIAL, V_CRUISE_MAX)))

    self.v_cruise_cluster_kph = self.v_cruise_kph
