"""AP1 low-conflict speed-limit raise (no fake stalk, no panda 0x45 loosen).

When BogPilot's Speed Limit Controller confirms a higher posted limit, lift
openpilot's cruise target to limit+offset so longitudinal accelerates into the
faster zone. DI_cruiseSet still seeds the pcmCruise set; stalk UP/DN injection
is intentionally not used.

Engage / tip policy (simplified):
  - Stalk UP/DN engage → sticky vEgo. The sticky set holds through posted-limit
    changes in BOTH directions (no auto-raise into a faster zone, no cap by a
    lower limit) until RWD pull or disengage — same as a tipped set.
  - Pull-toward (RWD / resumeCruise) engage → SLC+offset raise immediately
  - Classify engage from stalk pressed within the last ~0.8 s of the CRUISE
    engage edge (cruiseState.enabled rising, BogPilot 0.9.7
    frogpilot_vcruise.py:119 @04d560f3e), remember it (updated by newer presses)
    until openpilot longitudinal is active, and apply it then. A tap (or an
    engage with no stalk seen) latches vEgo as of the tap / engage edge; only a
    pull hands the set to SLC. There is no SLC fallback for an unclassified
    rolling engage. Caller must
    feed continuous stalk *levels* (carstate.button_states via bogpilotCarState
    accelPressed / decelPressed / resumePressed), not 10 ms buttonEvents —
    bogpilot_vcruise samples at 20 Hz and misses short holds.
  - While engaged and moving, the first stalk UP or DN tap leaves SLC and latches the current travel speed
    (a whole display unit, tap_travel_latch_ms) moved in the direction of the tap: light +-1, deep to the next / previous
    multiple of 5 strictly above / below it, as stock openpilot and Tesla TACC (first_tap_set_ms). A light tap that
    reaches the deep detent while still held is upgraded to that multiple of 5 once; a
    held first tap does not repeat. Later taps follow the standard up/down steps from that tap latch: light +-1 on the
    press, then +-1 every 0.2 s after 0.35 s while held; deep to the next / previous 5,
    no repeat. If CSC or a lead has already slowed the car below that tap latch, a later DOWN tap sets the
    current travel speed -1 (light) or the previous multiple of 5 below it (deep) when the standard step would stay
    above that; a later UP tap
    always steps up from its latch and never lowers the set (UP_TAP_MAY_PULL_DOWN_TO_TRAVEL).
    The first moving UP tap is different: it leaves SLC and steps UP from the current cruise target speed (the active
    set / SLC target, e.g. 36 mph or 40 mph while following a 32 mph lead): light +1, deep to the next multiple of 5
    above it (up_tap_from_target_ms: 36 -> 40, 40 -> 45), never below the travel speed +1 / the next 5 above it; a light
    tap that reaches the deep detent while held becomes that next multiple of 5 once. The first moving DOWN tap locks
    the exact rounded travel speed and ignores the mid-press deep upgrade; subsequent down taps step -1 / prev 5.
    A down tap with the gas pressed, first or later, latches the current (pressed) travel speed, no step. An up tap with the
    gas pressed never lowers the set: max(set, pressed travel speed), then the set follows the travel speed upward while the
    gas stays down and is the travel speed at the gas release (never lower than the set it had).
    Whatever controls the set (SLC, CSC, a lead, Experimental, a forced stop).
    The tapped set holds through lower and higher posted limits until a pull re-arms SLC.
    At a standstill (vEgo < LATCH_MIN_MS) the
    older rules stay: tap from 0 = AP1TapFromZeroMs, else +-1 / next-5 from the set
    (+1 / next-5 up, −1 / next-lower-5 down). Tip base is the current
    software set (sticky latch / tip_ms / raised set). Sticky still wins first
    (never max(plan, SLC) while sticky — logged drives). After RWD raise, vcruise
    floors set_hint with slc_desired (no tip seed — SLC tracking, logged drive) so
    tips never base off DI_cruiseSet (~vEgo/2 under overlay — logged drive).
    No DECEL raise holdoff. Engaged RWD/pull clears tip+sticky and re-allows raise.
  - Tipped / post-raise set is authority until stalk pull (re-latch SLC+offset)
    or disengage; SLC raise must not yank the set back up after a down tip.
    Never follow stale DI_cruiseSet under OP overlay. AP1 buttonEvents are binary
    (UP_1ST/UP_2ND both map to accelCruise), so full vs short tip comes from raw
    SpdCtrlLvr_Stat (bogpilotCarState.spdCtrlLvr): UP_2ND/DN_2ND (4/8) on the
    rising edge = full tip (next/prev 5); UP_1ST/DN_1ST (16/32) = ±1. A hold past
    TIP_HOLD_S upgrades a ±1 press to next/prev 5 once, as a fallback only.
  - Tips adjust the software set only — they must not send cancel / FWD stalk TX
    (stock DI_cruiseState can soft-lock to STANDBY after cancel + stalk spam).

IC set digit (DAS_accSpeedLimit on 0x389) tracks the OP set via the cluster
pack path. DBC factor is 0.4. cruise_set_mph rejects V_CRUISE_UNSET (255 kph)
so standstill DI set=0 cannot pack ~158 mph / cluster digital set ~90
(logged drive).

Not a product. No warranty. The driver remains responsible. Comply with local law.
"""

import math

from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla_ap1.stalk_repeat import StalkTipRepeat

# Matches selfdrive/controls/lib/drive_helpers.V_CRUISE_UNSET (kph).
V_CRUISE_UNSET_KPH = 255.0
V_CRUISE_UNSET_MS = V_CRUISE_UNSET_KPH * CV.KPH_TO_MS
# OP cruise ceiling (drive_helpers.V_CRUISE_MAX); overlay above this is nonsense.
V_CRUISE_MAX_MPH = 145.0 * CV.KPH_TO_MPH

# Driver rule: the first stalk tap up or down while moving latches the CURRENT travel speed plus a step in the direction of
# the tap (light +-1 display unit, deep to the next / previous multiple of 5, first_tap_set_ms), at once, on every legacy Tesla (AP1 Model S and Model X
# openpilot long here, Pre-AP pedal in selfdrive/car/cruise.py through the same helpers), on the comma 3X and comma 4 alike,
# whatever is controlling the speed. A held first tap does not repeat. The latch holds through posted limits until a stalk
# pull re-arms SLC. Only a planner forced stop may slow the car below it.
TAP_LATCHES_CURRENT_SPEED = True
LATCH_MIN_MS = 0.1   # below this the car is stopped: the standstill tap rules stay (latching 0 would be no set)
FIRST_TAP_LIGHT_UNITS = 1   # first moving tap, light detent: travel speed +-1 display unit
FIRST_TAP_DEEP_UNITS = 5    # first moving tap, deep detent: the next / previous multiple of 5 display units
FIRST_TAP_MIN_MS = 1.0 * CV.MPH_TO_MS   # lowest set a first down tap can reach (same floor as Ap1RaiseHoldoff.TIP_MIN_MS)
# A later UP tap, when CSC or a lead has already slowed the car below the tap latch: False = the tap steps up from the latch
# like any other up tap and never lowers the set (a lead slowing the car then cannot ratchet the set down with each up tap).
# True = the tap sets travel +1 / the next 5 instead (the later-tap rule of the down taps), which can lower the set. Open question.
UP_TAP_MAY_PULL_DOWN_TO_TRAVEL = False
FIRST_UP_DEEP_UNITS = 5   # first moving up tap, deep detent: next multiple of 5 above current cruise target


def is_ap1(fingerprint: str | None) -> bool:
  from opendbc.car.tesla_ap1.values import CAR
  return fingerprint == CAR.TESLA_AP1_MODELS


def lift_cruise_ms(v_cruise_ms: float, slc_desired_ms: float, slc_target_ms: float,
                   cruising_speed_ms: float) -> float:
  """Raise v_cruise toward a confirmed higher SLC target.

  Intended to run AFTER the min() merge so a pre-lift DI/csc seed cannot undo
  the raise. Caller re-caps with CSC only when CSC is actively controlling.
  No-op when the SLC target is missing or below cruising speed.
  """
  if slc_target_ms < cruising_speed_ms or slc_desired_ms < cruising_speed_ms:
    return v_cruise_ms
  if slc_desired_ms > v_cruise_ms:
    return slc_desired_ms
  return v_cruise_ms


def apply_slc_raise_after_min(v_cruise_ms: float, slc_desired_ms: float, slc_target_ms: float,
                              cruising_speed_ms: float, csc_controlling_speed: bool,
                              csc_target_ms: float) -> float:
  """AP1 post-min raise: lift, then re-min with CSC only if CSC is active.

  Used by bogpilot_vcruise after min(targets) so DI_cruiseSet sitting in
  csc_target (CSC inactive) cannot collapse a confirmed SLC raise.
  """
  v = lift_cruise_ms(v_cruise_ms, slc_desired_ms, slc_target_ms, cruising_speed_ms)
  if csc_controlling_speed:
    v = min(v, csc_target_ms)
  return v


def merge_vcruise_with_slc(v_cruise_ms: float, csc_target_ms: float, slc_desired_ms: float,
                           slc_target_ms: float, cruising_speed_ms: float,
                           csc_controlling_speed: bool = False,
                           raise_holdoff: bool = False) -> float:
  """Full AP1 merge order: min(targets) then apply_slc_raise_after_min.

  Mirrors bogpilot_vcruise.py so unit tests cover the DI≥CRUISING_SPEED
  regression (raise must stick at 30 when DI=11.5, limit 25, offset +5).
  When raise_holdoff is True (tip/sticky authority — skip SLC lift), return min only.
  """
  targets = [csc_target_ms, v_cruise_ms, slc_desired_ms]
  v = min(t if t >= cruising_speed_ms else v_cruise_ms for t in targets)
  if raise_holdoff:
    return v
  return apply_slc_raise_after_min(
    v, slc_desired_ms, slc_target_ms, cruising_speed_ms,
    csc_controlling_speed, csc_target_ms)


def _speed_units(speed_ms: float, round_whole: bool, is_metric: bool) -> tuple[float, float]:
  """Set speed in tip units and the factor back to m/s.

  round_whole=False (legacy): mph, rounded to 4 decimals only (float noise).
  round_whole=True (AP1TipRoundSet): the display unit (km/h when metric, else
  mph), rounded half-up to a whole number first. The cluster and the comma UI
  show whole numbers only, so a 14.8 mph tip-engage latch reads as 15 and a +5
  tip goes to 20 instead of 15.
  """
  if not round_whole:
    return round(float(speed_ms) * CV.MS_TO_MPH, 4), CV.MPH_TO_MS
  to_unit = CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH
  to_ms = CV.KPH_TO_MS if is_metric else CV.MPH_TO_MS
  value = round(float(speed_ms) * to_unit, 4)
  return float(math.floor(value + 0.5)), to_ms


def round_latch_ms(speed_ms: float, is_metric: bool = False) -> float:
  """v6: a tip / engage vEgo latch in whole display units (half-up; mph, or km/h when is_metric), as m/s.
  Same rule as Pre-AP (cruise.preap_round_kph) and op_long_set_speed.round_whole_kph. A result of 0 keeps the exact speed."""
  v = max(float(speed_ms), 0.0)
  unit = CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH
  back = CV.KPH_TO_MS if is_metric else CV.MPH_TO_MS
  whole = math.floor(round(v * unit, 4) + 0.5)
  return float(whole) * back if whole > 0 else v


def tap_travel_latch_ms(v_ego_ms: float, is_metric: bool = False) -> float | None:
  """The one stalk tap rule for every legacy Tesla: the set a tap gives while moving, in m/s.

  The current travel speed in a whole display unit, rounded half-up (round_latch_ms, the same rounding as the tap
  engage latch and Pre-AP's capture), capped at the cruise maximum. None while stopped (vEgo < LATCH_MIN_MS) or with
  the rule off; the caller then keeps its standstill rules. No device, model or mode input on purpose."""
  if not TAP_LATCHES_CURRENT_SPEED:
    return None
  v = float(v_ego_ms)
  if not (math.isfinite(v) and v >= LATCH_MIN_MS):
    return None
  return min(round_latch_ms(v, is_metric), V_CRUISE_MAX_MPH * CV.MPH_TO_MS)


def later_tap_from_travel_ms(travel_ms: float, direction: int, deep: bool, is_metric: bool = False) -> float:
  """Step from the rounded travel speed when a later tap is pulled down to travel (car slowed below the tap latch).
  Up: light +1 display unit, deep the next multiple of 5 strictly above travel, capped at the cruise maximum.
  Down: light -1 display unit, deep the previous multiple of 5 strictly below travel (36 -> 35, 35 -> 30, 23 -> 20;
  km/h multiples in metric), clamped to FIRST_TAP_MIN_MS (TIP_MIN) without raising a crawl already below it."""
  travel = float(travel_ms)
  unit = CV.KPH_TO_MS if is_metric else CV.MPH_TO_MS
  up = int(direction) >= 0
  if deep:
    w = int(math.floor(round(travel / unit, 4) + 0.5))
    m = FIRST_TAP_DEEP_UNITS
    target = (w // m + 1) * m if up else (w - m if w % m == 0 else (w // m) * m)
    new = float(target) * unit
  else:
    new = travel + (FIRST_TAP_LIGHT_UNITS if up else -FIRST_TAP_LIGHT_UNITS) * unit
  if up:
    return min(new, V_CRUISE_MAX_MPH * CV.MPH_TO_MS)
  return min(travel, max(new, FIRST_TAP_MIN_MS))


def first_tap_set_ms(travel_ms: float, direction: int, deep: bool, is_metric: bool = False) -> float:
  """The set the first moving stalk tap gives, from the travel speed in a whole display unit (tap_travel_latch_ms).
  Down (light or deep): locks the exact rounded travel speed (e.g. 23.2 mph -> 23 mph), with no -1 or snap-to-5 drop.
  The caller steps down from the active target instead (light -1, deep previous multiple of 5) when the rounded travel
  speed is at or above the rounded target, so a down tap never raises the set. Subsequent down taps step -1 (light) or
  snap to the previous multiple of 5 (deep).
  Up: light +1 display unit, deep the next multiple of 5 above travel (50..54 -> 55; km/h multiples in metric), capped
  at the cruise maximum."""
  travel = float(travel_ms)
  if int(direction) < 0:
    return min(travel, V_CRUISE_MAX_MPH * CV.MPH_TO_MS)
  return later_tap_from_travel_ms(travel, 1, deep, is_metric)


def up_tap_from_target_ms(target_ms: float, travel_ms: float | None, deep: bool, is_metric: bool = False) -> float:
  """The set the first moving stalk UP tap gives: the current cruise target speed (the active set / SLC target, even
  while a lead or CSC holds the car slower) in a whole display unit, plus 1 (light) or snapped to the next multiple of 5
  strictly above it (deep: 36 -> 40, 40 -> 45; km/h multiples in metric). Never below what the travel-speed rule gives
  for the same tap (travel +1 / the next 5 above travel), so an up tap never sets a speed at or below the speed the car
  is doing. Capped at the cruise maximum."""
  unit = CV.KPH_TO_MS if is_metric else CV.MPH_TO_MS
  target, _ = _speed_units(max(float(target_ms), 0.0), True, is_metric)
  if deep:
    m = FIRST_UP_DEEP_UNITS
    new = float((int(target) // m + 1) * m) * unit
  else:
    new = (target + FIRST_TAP_LIGHT_UNITS) * unit
  if travel_ms is not None and float(travel_ms) > 0.0:
    new = max(new, first_tap_set_ms(float(travel_ms), 1, bool(deep), is_metric))
  return min(new, V_CRUISE_MAX_MPH * CV.MPH_TO_MS)


def next_5_ms(speed_ms: float, round_whole: bool = False, is_metric: bool = False) -> float:
  """Next multiple of 5 above speed_ms (30→35, 36→40); exact multiples go +5.

  Legacy (round_whole=False): mph, fractional base (14.8→15).
  round_whole=True: base rounded to a whole display unit first (14.8→15→20,
  49.6→50→55); steps in km/h when is_metric.
  """
  value, to_ms = _speed_units(speed_ms, round_whole, is_metric)
  return float((int(value // 5.0) + 1) * 5.0) * to_ms


def prev_5_ms(speed_ms: float, round_whole: bool = False, is_metric: bool = False) -> float:
  """Next-lower multiple of 5 (31→30, 30→25, 36→35); exact multiples go −5.

  round_whole=True: base rounded to a whole display unit first (15.2→15→10,
  49.6→50→45); steps in km/h when is_metric.
  """
  value, to_ms = _speed_units(speed_ms, round_whole, is_metric)
  if value <= 0.0:
    return 0.0
  if value % 5.0 == 0.0:
    return max(value - 5.0, 0.0) * to_ms
  return float(int(value // 5.0) * 5.0) * to_ms


def step_1_ms(speed_ms: float, direction: int, round_whole: bool = False, is_metric: bool = False) -> float:
  """First-detent tip: ±1 unit from the base.

  Legacy: base ± 1 mph (fractional base kept: 14.8→15.8).
  round_whole=True: whole display unit first, then ±1 (14.8→15→16; km/h when metric).
  Caller clamps to TIP_MIN_MS / V_CRUISE_MAX_MS.
  """
  if not round_whole:
    return float(speed_ms) + float(direction) * 1.0 * CV.MPH_TO_MS
  value, to_ms = _speed_units(speed_ms, round_whole, is_metric)
  return (value + float(direction)) * to_ms



def cap_at_latch_ms(value_ms: float, latch_ms: float | None) -> float:
  """Never let a target or set go above the driver's tap latch.

  CSC and a lead may still go below. None or a non-positive latch means there is no ceiling.
  """
  v = float(value_ms)
  if latch_ms is None or not math.isfinite(v):
    return v
  ceiling = float(latch_ms)
  if not (math.isfinite(ceiling) and ceiling > 0.0):
    return v
  return min(v, ceiling)


class Ap1RaiseHoldoff:
  """AP1 raise gate: engage stalk type + tip set authority (no DECEL holdoff).

  Desired:
    UP/DN engage → sticky vEgo (no SLC raise; holds through limit changes in
      both directions until RWD pull or disengage)
    RWD (pull-toward) engage → allow raise to SLC+offset immediately
    Engage classified from stalk pressed within RECENT_S of the cruise engage
      edge (cruise_on rising; == enabled when the caller passes no cruise_on),
      remembered as engage_kind until the longitudinal (enabled) edge and
      updated by newer presses while cruise is on. Taps and unclassified rolling
      engages latch vEgo from the tap / cruise edge (never SLC); an unclassified
      standstill engage keeps the standstill rule (car-layer set / NO_ENTRY).
      A longitudinal re-rise in the same cruise session (gas override longer
      than LongEngageGate.DROP_S) restores the driver's latched set; only a
      pull returns to SLC. Cleared when cruise turns off (cancel, brake, any
      disengage) or by forget_engage().
    Caller must pass continuous stalk levels (button_states), not edge-only events
      (UP/DN/RWD via accelPressed/decelPressed/resumePressed)
    Engaged UP/DN → tip (±1 SpdCtrl 16/32 / next-5 SpdCtrl 4/8 on the rising
      edge); a hold ≥ TIP_HOLD_S upgrades a ±1 press once as a fallback
    Tip current_set_ms from sticky latch / tip_ms / raised set — sticky first
      (never SLC floor while sticky); after pull raise, set_hint floors with
      slc_desired (no tip seed; never DI half-seed)
    Tipped set is authority until RWD pull or disengage (zone changes do not
      clear tip); never follow DI_cruiseSet; SLC raise must not reclaim after tip.
    RWD pull clears tip and re-allows SLC raise (SLC tracking mode — no tip seed)
    tip_ms fed as slc.overridden_speed so Max Set Speed gas returns to the tip
  """

  RECENT_S = 0.8  # Tesla clears buttonEvents 80–240 ms before enabled rises
  TIP_STEP_MS = 1.0 * CV.MPH_TO_MS
  # Lowest software set a down tip can reach when the base is already at or
  # above this. A DN tip must never raise the set, so a crawl latch below 1 mph
  # stays at the latch (still > 0). tip_ms == 0 means "no tip", so a tip to 0
  # used to drop into SLC tracking (raise to posted+offset). Not tied to the
  # SLC posted-limit guard (15 mph floor) — tips may go below 15 mph.
  TIP_MIN_MS = 1.0 * CV.MPH_TO_MS
  # Light-detent hold repeats ±1 (stalk_repeat.py: 0.35 s delay, then every 0.2 s); it never upgrades to ±5. TIP_HOLD_S is unused.
  TIP_HOLD_S = 0.45
  # Float slack: nine 50 ms ticks sum to 0.44999999999999996, which must count as 0.45 s.
  TIP_HOLD_EPS_S = 1e-6
  V_CRUISE_MAX_MS = 145.0 * CV.KPH_TO_MS
  DT_DEFAULT = 0.05  # model tick; avoid importing realtime here

  def __init__(self, round_whole: bool = False, is_metric: bool = False):
    # AP1TipRoundSet (toggle default on; the class default
    # stays off and bogpilot_vcruise sets it): round the tip base to a whole display unit
    # before ±1 / next-5 / prev-5. Caller may update both attributes.
    self.round_whole = bool(round_whole)
    self.is_metric = bool(is_metric)
    self.sticky_vego = False
    self.latched_vego_ms = 0.0
    # AP1 openpilot long only (Ap1SpeedControl sets it): a stalk tap from 0 sets this instead of latching 0
    # (0.9.7 latched 0 here, bogpilot_vcruise.py @568fea947). 0 = off, the legacy behavior.
    self.tap_from_zero_ms = 0.0
    self.tip_ms = 0.0
    self.tip_dir = 0  # +1 tip-up, -1 tip-down, 0 idle
    self._tip_base_ms = 0.0
    self._tip_hold_s = 0.0
    self._tip_repeated = False
    self._tip_rpt = StalkTipRepeat()
    self._tip_press_active = False
    self._tip_upgraded = False
    self._prev_enabled = False
    self._prev_up = False
    self._prev_dn = False
    self._t = 0.0
    self._last_up_t = -1e9
    self._last_dn_t = -1e9
    self._last_rwd_t = -1e9
    # Engage stalk action for the current cruise session: "tap", "pull", "none" (no stalk seen at the cruise edge)
    # or None (cruise off). Set on the cruise edge, updated by newer presses, applied on the longitudinal edge.
    self.engage_kind = None
    self.engage_vego_ms = 0.0     # vEgo as of the tap / cruise-engage edge that set engage_kind
    self._tap_vego_ms = 0.0       # vEgo on the latest UP/DN press edge
    self._session_set_ms = 0.0    # driver latch (sticky / tip) last seen while long was engaged this cruise session
    self._prev_cruise = False
    self._prev_rwd = False
    # Travel speed acknowledged by the first tap latch, or by a later tap pulled down to travel.
    self._travel_ref_ms = 0.0
    # The travel speed a first moving tap latched, while that press is still down (0 = not a first-tap press). Lets a light
    # first tap that reaches the deep detent upgrade to the next / previous 5, and stops a held first tap from repeating.
    self._first_tap_travel_ms = 0.0
    # An up tap with the gas pressed: the set follows the whole-unit travel speed upward while the gas stays down and
    # takes the travel speed at the gas release (never lower than the set it had). False = not following.
    self._gas_follow = False
    # The first moving UP tap stepped from the cruise target: its base (whole display unit, m/s) while that press is still
    # down, so a light tap that reaches the deep detent snaps to the next multiple of 5 once. 0 = not a target-based up press.
    self._first_up_target_ms = 0.0

  @property
  def driver_set_ms(self) -> float:
    """The set the driver chose this cruise session, in m/s; 0 when there is none (pull engage, SLC tracking).

    A sticky tap / vEgo latch or an engaged tip; while longitudinal is briefly not ours (gas override) the last one
    seen while it was ours. Used as the Max Set Speed source under AP1 openpilot long.
    """
    if self.sticky_vego and float(self.latched_vego_ms) > 0.0:
      return float(self.latched_vego_ms)
    if float(self.tip_ms) > 0.0:
      return float(self.tip_ms)
    return max(float(self._session_set_ms), 0.0)

  @property
  def tap_latch_ms(self) -> float:
    """The travel-speed ceiling after a stalk tap, or 0 if there is none.

    An engaged tip, or a sticky set from a tap engage. A pull re-arms SLC (no ceiling). An unclassified
    rolling engage may sticky-latch vEgo, but that is not a tap latch and must not cap a passthrough set.
    """
    if float(self.tip_ms) > 0.0:
      return float(self.tip_ms)
    if self.sticky_vego and self.engage_kind == "tap" and float(self.latched_vego_ms) > 0.0:
      return float(self.latched_vego_ms)
    if (not self.sticky_vego) and float(self.tip_ms) <= 0.0 and self.engage_kind == "tap" and float(self._session_set_ms) > 0.0:
      return float(self._session_set_ms)
    return 0.0

  def forget_engage(self):
    """Drop the remembered engage action (cruise off, cancel, brake, any disengage)."""
    self.engage_kind = None
    self.engage_vego_ms = 0.0
    self._session_set_ms = 0.0

  def _clear_tip(self):
    self.tip_ms = 0.0
    self.tip_dir = 0
    self._tip_base_ms = 0.0
    self._tip_hold_s = 0.0
    self._tip_press_active = False
    self._tip_upgraded = False
    self._tip_repeated = False
    self._first_tap_travel_ms = 0.0
    self._gas_follow = False
    self._first_up_target_ms = 0.0
    self._tip_rpt.reset()

  def _latch_tap(self, v_ego_ms: float, direction: int = 1, deep: bool = False) -> bool:
    """Engaged tap while moving: the current travel speed (tap_travel_latch_ms) plus the first-tap step in the tap's
    direction, light +-1 or deep to the next / previous 5 (first_tap_set_ms). A light tap stays open to one deep upgrade while the lever is
    still held (update); a held first tap never repeats. False while stopped; the caller keeps the standstill rules.
    The caller resets the travel reference and the first-tap marker when this turns out to be a later tap."""
    latched = tap_travel_latch_ms(v_ego_ms, self.is_metric)
    if latched is None:
      return False
    travel = min(float(latched), self.V_CRUISE_MAX_MS)
    self.tip_ms = min(first_tap_set_ms(travel, direction, bool(deep), self.is_metric), self.V_CRUISE_MAX_MS)
    self._tip_base_ms = travel
    self._first_tap_travel_ms = travel
    self._tip_upgraded = bool(deep) or int(direction) < 0
    return True


  def _cap_later_step_at_travel(self, stepped_ms: float, latch_before_ms: float, travel_ms: float,
                                direction: int = 1, units: int = FIRST_TAP_LIGHT_UNITS) -> float:
    """Later taps keep the standard step, unless the car is already slower than the tap latch
    (CSC or a lead slowing it) and the standard step would stay above the travel speed. Then a DOWN tap takes the
    travel speed -1 (light) or the previous multiple of 5 below it (deep), so the set cannot stay above the speed the car is doing. An UP tap keeps
    its standard step from the latch and never lowers the set, so a car slowing behind a lead cannot ratchet the
    set down with each up tap (UP_TAP_MAY_PULL_DOWN_TO_TRAVEL switches that to travel +1 / the next 5).

    The travel speed recorded when the tap latch was made, or when a later tap was pulled down
    to travel, is the acknowledged travel. If the car is not slower than that, the set is above
    travel because the driver stepped it up, and a later tap keeps the standard step instead
    of falling back to the current travel speed."""
    stepped = float(stepped_ms)
    latch_before = float(latch_before_ms)
    travel = float(travel_ms)
    if latch_before > 0.0 and travel > 0.0 and travel < latch_before - 1e-3:
      ref = float(getattr(self, "_travel_ref_ms", 0.0) or 0.0)
      if ref > 0.0 and travel >= ref - 1e-3:
        return stepped
      if int(direction) > 0 and not UP_TAP_MAY_PULL_DOWN_TO_TRAVEL:
        return stepped
      if stepped > travel + 1e-3:
        # The standard step would stay above the travel speed: from the travel speed instead (+-1, or the next / previous 5).
        self._travel_ref_ms = travel
        return min(stepped, later_tap_from_travel_ms(travel, direction, units >= FIRST_TAP_DEEP_UNITS, self.is_metric))
    return stepped

  def _dn_set_ms(self, base_ms: float, candidate_ms: float) -> float:
    """Clamp a decrease: never below TIP_MIN when the base is at or above it,
    and never raise a latch that is already below TIP_MIN (still > 0)."""
    return min(float(base_ms), max(float(candidate_ms), self.TIP_MIN_MS))

  def update(self, enabled: bool, decel_pressed: bool, up_pressed: bool,
             rwd_pressed: bool, slc_target_ms: float, v_ego_ms: float,
             current_set_ms: float = 0.0, dt: float | None = None,
             tip_full: bool = False, cruise_on: bool | None = None, gas_pressed: bool = False):
    """Update state.

    enabled: openpilot longitudinal is ours (the hand-over edge).
    cruise_on: cruiseState.enabled (the engage edge the stalk action is classified on). None = same as enabled
    (single-edge callers and the 0.9.7 shape).

    gas_pressed: a moving tap with the gas pressed always latches the current (pressed) travel speed, a later tap too:
    no standard step from the tap latch, so a down tap never drops the set below the speed the driver is holding.

    tip_full: True when SpdCtrl is UP_2ND (4) or DN_2ND (8) — next-5 on rising
    edge (and mid-press upgrade). False → ±1 on edge; hold ≥ TIP_HOLD_S upgrades.

    Returns (allow_raise, sticky_vego_ms|None).
    sticky_vego_ms is the latched engage speed when UP/DN sticky mode is active.
    tip_ms (attribute) is the engaged tip latch in m/s when > 0 (authority).
    """
    enabled = bool(enabled)
    rising = enabled and not self._prev_enabled
    dt = self.DT_DEFAULT if dt is None else float(dt)
    self._t += dt

    if up_pressed:
      self._last_up_t = self._t
    if decel_pressed:
      self._last_dn_t = self._t
    if rwd_pressed:
      self._last_rwd_t = self._t

    recent_up = (self._t - self._last_up_t) <= self.RECENT_S
    recent_dn = (self._t - self._last_dn_t) <= self.RECENT_S
    recent_rwd = (self._t - self._last_rwd_t) <= self.RECENT_S
    up_edge = bool(up_pressed) and not self._prev_up
    dn_edge = bool(decel_pressed) and not self._prev_dn
    rwd_edge = bool(rwd_pressed) and not self._prev_rwd
    cruise = enabled if cruise_on is None else bool(cruise_on)
    cruise_rising = cruise and not self._prev_cruise
    if up_edge or dn_edge:
      self._tap_vego_ms = max(float(v_ego_ms), 0.0)

    tip_full = bool(tip_full)
    # Posted-limit changes never touch sticky or tip: a stalk-tip engage (sticky)
    # or engaged tip holds through higher AND lower limits until RWD pull or
    # disengage (never auto-raise into a faster zone). slc_target_ms is unused
    # here; SLC tracking (after a pull) follows limits in bogpilot_vcruise.

    # Engaged tip-up / tip-down / RES: continuous levels from caller (button_states).
    # tip_full (SpdCtrl 4/8) → next-5 / prev-5 on rising edge; else ±1.
    # Hold ≥ TIP_HOLD_S upgrades once when detent unknown. Mid-press tip_full
    # also upgrades once (DN_1ST→DN_2ND). RWD pull clears tip → SLC tracking.
    # Do not clear sticky on sustained UP after an UP-engage (only on up_edge / RWD).
    if enabled and self._prev_enabled:
      if rwd_pressed:
        self.sticky_vego = False
        self._clear_tip()
        self._travel_ref_ms = 0.0
      elif up_edge:
        prev_latch = float(self.tap_latch_ms)   # the tap latch holding before this press (read before sticky clears)
        self.sticky_vego = False
        base = max(float(self.tip_ms), float(current_set_ms), 0.0)
        self._tip_base_ms = base
        self._tip_hold_s = 0.0
        self._tip_repeated = False
        self._tip_press_active = True
        self.tip_dir = 1
        self._first_tap_travel_ms = 0.0
        self._first_up_target_ms = 0.0
        if self.tap_from_zero_ms > 0.0 and base <= 0.0 and float(v_ego_ms) < 0.1:
          self.tip_ms = float(self.tap_from_zero_ms)  # standstill tap from 0 (AP1 openpilot long)
          self._tip_upgraded = True
        elif self._latch_tap(v_ego_ms, 1, tip_full):
          # Moving: the first tap leaves SLC and latches the travel speed +1 (light) or the next 5 above it (deep). A later up tap follows
          # the standard step from that tap latch (light +1, deep to the next 5). A later light hold may repeat +1.
          # With the gas pressed the tap keeps the pressed travel speed (no step).
          if prev_latch > 0.0 and not gas_pressed:
            travel_ms = float(self._first_tap_travel_ms)   # _latch_tap just stored the current travel speed
            self._first_tap_travel_ms = 0.0
            if tip_full:
              stepped = min(next_5_ms(prev_latch, round_whole=self.round_whole, is_metric=self.is_metric), self.V_CRUISE_MAX_MS)
              self._tip_upgraded = True
            else:
              up1 = step_1_ms(prev_latch, 1, round_whole=True, is_metric=self.is_metric) if self.round_whole else prev_latch + self.TIP_STEP_MS
              stepped = min(up1, self.V_CRUISE_MAX_MS)
              self._tip_upgraded = False
            self.tip_ms = self._cap_later_step_at_travel(stepped, prev_latch, travel_ms, 1, 5 if tip_full else 1)
            self._tip_base_ms = prev_latch
          elif gas_pressed:
            # An up tap with the gas pressed (first or later, light or deep) never lowers the set: the higher of the set the
            # driver already had and the pressed travel speed, no step. The set then follows the travel speed upward while
            # the gas stays down and takes the travel speed at the gas release (below), not the speed at the tap.
            travel_ms = float(self._first_tap_travel_ms)
            self.tip_ms = min(max(travel_ms, float(prev_latch), float(base)), self.V_CRUISE_MAX_MS)
            self._travel_ref_ms = travel_ms
            self._first_tap_travel_ms = 0.0
            self._tip_upgraded = True
            self._gas_follow = True
          else:
            self._travel_ref_ms = float(self._first_tap_travel_ms)   # the travel speed the first tap acknowledged
            # First moving up tap: leave SLC and step up from the current cruise target speed (light +1, deep next 5), not
            # from the travel speed. A light tap stays open to one deep upgrade (next 5) while held; never repeats.
            if base > 0.0 and math.isfinite(base):
              target, to_ms = _speed_units(base, True, self.is_metric)
              self._first_up_target_ms = float(target) * to_ms
              self.tip_ms = min(up_tap_from_target_ms(base, self._travel_ref_ms, tip_full, self.is_metric), self.V_CRUISE_MAX_MS)
              self._tip_base_ms = self._first_up_target_ms
              self._first_tap_travel_ms = 0.0
              self._tip_upgraded = bool(tip_full)
        elif base <= 0.0:
          # Rolling with no existing set: latch vEgo in a whole display unit (v6; was exact; no 5 mph rounding, no tap-from-0).
          self.tip_ms = round_latch_ms(v_ego_ms, self.is_metric)
          self._tip_upgraded = True
        elif tip_full:
          self.tip_ms = min(next_5_ms(base, round_whole=self.round_whole, is_metric=self.is_metric), self.V_CRUISE_MAX_MS)
          self._tip_upgraded = True
        else:
          up1 = step_1_ms(base, 1, round_whole=True, is_metric=self.is_metric) if self.round_whole else base + self.TIP_STEP_MS
          self.tip_ms = min(up1, self.V_CRUISE_MAX_MS)
          self._tip_upgraded = False
      elif dn_edge:
        prev_latch = float(self.tap_latch_ms)   # the tap latch holding before this press (read before sticky clears)
        self.sticky_vego = False
        base = max(float(self.tip_ms), float(current_set_ms), 0.0)
        self._tip_base_ms = base
        self._tip_hold_s = 0.0
        self._tip_repeated = False
        self._tip_press_active = True
        self.tip_dir = -1
        self._first_tap_travel_ms = 0.0
        self._first_up_target_ms = 0.0
        if self.tap_from_zero_ms > 0.0 and base <= 0.0 and float(v_ego_ms) < 0.1:
          self.tip_ms = float(self.tap_from_zero_ms)  # standstill tap from 0 (AP1 openpilot long)
          self._tip_upgraded = True
        elif self._latch_tap(v_ego_ms, -1, tip_full):
          # Moving: the first down tap leaves SLC and latches the travel speed -1 (light) or the previous 5 below it (deep)
          # (SLC 30 at 14 mph -> 13 or 10). A later down tap follows the standard step from that tap latch (light -1, deep to the previous
          # 5), not the travel speed again (latch 22 -> deep 20 -> deep 15). A later light hold may repeat -1.
          # With the gas pressed the tap keeps the pressed travel speed, never a step below it.
          if prev_latch > 0.0 and not gas_pressed:
            travel_ms = float(self._first_tap_travel_ms)   # _latch_tap just stored the current travel speed
            self._first_tap_travel_ms = 0.0
            step = (prev_5_ms(prev_latch, round_whole=self.round_whole, is_metric=self.is_metric) if tip_full else
                    step_1_ms(prev_latch, -1, round_whole=True, is_metric=self.is_metric))
            stepped = self._dn_set_ms(prev_latch, step)
            self.tip_ms = self._cap_later_step_at_travel(stepped, prev_latch, travel_ms, -1, 5 if tip_full else 1)
            self._tip_base_ms = prev_latch
            self._tip_upgraded = bool(tip_full)
          elif gas_pressed:
            # A tap with the gas pressed (first or later): the set is the pressed travel speed, no step.
            self.tip_ms = float(self._first_tap_travel_ms)
            self._travel_ref_ms = self.tip_ms
            self._first_tap_travel_ms = 0.0
            self._tip_upgraded = True
            self._gas_follow = False   # a down tap ends any upward follow: it keeps the pressed speed, as before
          else:
            travel_ms = float(self._first_tap_travel_ms)
            self._travel_ref_ms = travel_ms   # the travel speed the first tap acknowledged
            # When already cruising at or above the active target (e.g. 46.6 mph under 47 mph SLC, or 31.6 mph
            # under 31 mph SLC), locking travel would be a no-op or raise the set on a down tap. Step down from
            # the current target instead (light -1, deep previous 5, light-held-into-deep upgrades once).
            if base > 0.0 and math.isfinite(base):
              target_u, to_ms = _speed_units(base, True, self.is_metric)
              target_ms = float(target_u) * to_ms
              if target_ms > 0.0 and travel_ms >= target_ms - 1e-3:
                step = (prev_5_ms(target_ms, round_whole=True, is_metric=self.is_metric) if tip_full else
                        step_1_ms(target_ms, -1, round_whole=True, is_metric=self.is_metric))
                self.tip_ms = self._dn_set_ms(target_ms, step)
                self._tip_base_ms = target_ms
                self._first_tap_travel_ms = 0.0
                self._tip_upgraded = bool(tip_full)
        elif base <= 0.0:
          self.tip_ms = round_latch_ms(v_ego_ms, self.is_metric)   # v6: whole display unit, as the tip-up latch above
          self._tip_upgraded = True
        elif tip_full:
          self.tip_ms = self._dn_set_ms(base, prev_5_ms(base, round_whole=self.round_whole, is_metric=self.is_metric))
          self._tip_upgraded = True
        else:
          dn1 = step_1_ms(base, -1, round_whole=True, is_metric=self.is_metric) if self.round_whole else base - self.TIP_STEP_MS
          self.tip_ms = self._dn_set_ms(base, dn1)
          self._tip_upgraded = False
      rpt_events = self._tip_rpt.update(1 if up_pressed else (-1 if decel_pressed else 0), tip_full, dt)
      if self._tip_press_active and not self._tip_upgraded and self._first_up_target_ms > 0.0:
        # First moving up tap from the cruise target, still held: reaching the deep detent snaps to the next 5, once.
        if tip_full and self.tip_dir > 0:
          self.tip_ms = min(up_tap_from_target_ms(self._first_up_target_ms, self._travel_ref_ms, True, self.is_metric),
                            self.V_CRUISE_MAX_MS)
          self._tip_upgraded = True
      elif self._tip_press_active and not self._tip_upgraded and self._first_tap_travel_ms > 0.0:
        # First moving up tap still held: a light tap that reaches the deep detent becomes the next 5 once; a held light tap
        # never repeats. (First moving down taps lock exact travel speed and ignore the mid-press deep upgrade.)
        if tip_full and self.tip_dir > 0:
          self.tip_ms = min(first_tap_set_ms(self._first_tap_travel_ms, self.tip_dir, True, self.is_metric), self.V_CRUISE_MAX_MS)
          self._tip_upgraded = True
      elif self._tip_press_active and not self._tip_upgraded:
        if tip_full:
          # Mid-press reach of the deep detent: one upgrade to next / prev 5, never repeats. From the press base, or from the
          # current tip once light repeats have stepped it (so 62 +1 +1 +1 -> deep gives 70, not a no-op back to 65).
          ref = float(self.tip_ms) if self._tip_repeated else self._tip_base_ms
          if self.tip_dir > 0:
            nxt = next_5_ms(ref, round_whole=self.round_whole, is_metric=self.is_metric)
            stepped = min(max(float(self.tip_ms), nxt), self.V_CRUISE_MAX_MS)
            self.tip_ms = self._cap_later_step_at_travel(stepped, self._tip_base_ms, round_latch_ms(v_ego_ms, self.is_metric), 1, 5)
          elif self.tip_dir < 0:
            stepped = self._dn_set_ms(ref, prev_5_ms(ref, round_whole=self.round_whole, is_metric=self.is_metric))
            self.tip_ms = self._cap_later_step_at_travel(stepped, self._tip_base_ms, round_latch_ms(v_ego_ms, self.is_metric), -1, 5)
          self._tip_upgraded = True
        else:
          # Light detent held: +-1 repeat (0.35 s, then every 0.2 s). Never a +-5 from the hold.
          for ev in rpt_events:
            if ev != "repeat":
              continue
            self._tip_repeated = True
            cur = float(self.tip_ms)
            travel_ms = round_latch_ms(v_ego_ms, self.is_metric)
            if self.tip_dir > 0:
              up1 = step_1_ms(cur, 1, round_whole=True, is_metric=self.is_metric) if self.round_whole else cur + self.TIP_STEP_MS
              stepped = min(up1, self.V_CRUISE_MAX_MS)
              self.tip_ms = self._cap_later_step_at_travel(stepped, self._tip_base_ms, travel_ms, 1, 1)
            elif self.tip_dir < 0:
              dn1 = step_1_ms(cur, -1, round_whole=True, is_metric=self.is_metric) if self.round_whole else cur - self.TIP_STEP_MS
              stepped = self._dn_set_ms(cur, dn1)
              self.tip_ms = self._cap_later_step_at_travel(stepped, self._tip_base_ms, travel_ms, -1, 1)
      if self._gas_follow:
        # After an up tap with the gas pressed: follow the travel speed upward while the gas stays down, and take it once
        # more on the release tick, so the set is the speed at the release, never lower than the set already held.
        travel = tap_travel_latch_ms(v_ego_ms, self.is_metric)
        if travel is not None and float(self.tip_ms) > 0.0:
          self.tip_ms = min(max(float(self.tip_ms), float(travel)), self.V_CRUISE_MAX_MS)
        if not gas_pressed:
          self._gas_follow = False
      # Release ends hold timing (tip_ms latched value remains until clear)
      if self.tip_dir > 0 and not up_pressed:
        self._tip_press_active = False
        self._tip_hold_s = 0.0
      if self.tip_dir < 0 and not decel_pressed:
        self._tip_press_active = False
        self._tip_hold_s = 0.0
    else:
      self._tip_rpt.reset()

    # Engage stalk action: classified on the CRUISE edge (0.9.7 frogpilot_vcruise.py:119 @04d560f3e), not on the
    # longitudinal edge. With the gas held longActive can rise seconds after the stalk, past RECENT_S.
    if not cruise:
      self.forget_engage()
    elif cruise_rising:
      # Prefer the most recent stalk in the recent window (UP/DN tap vs RWD pull)
      candidates = []
      if recent_up:
        candidates.append(("up", self._last_up_t))
      if recent_dn:
        candidates.append(("dn", self._last_dn_t))
      if recent_rwd:
        candidates.append(("rwd", self._last_rwd_t))
      kind = max(candidates, key=lambda c: c[1])[0] if candidates else None
      self._session_set_ms = 0.0
      if kind == "rwd":
        self.engage_kind, self.engage_vego_ms = "pull", max(float(v_ego_ms), 0.0)
      elif kind in ("up", "dn"):
        self.engage_kind, self.engage_vego_ms = "tap", float(self._tap_vego_ms)   # vEgo at the tap
      else:
        self.engage_kind, self.engage_vego_ms = "none", max(float(v_ego_ms), 0.0)  # vEgo at the engage edge
    elif rwd_edge:
      # A newer pull while cruise is on (lat-only second pull, or a re-pull while engaged) -> SLC.
      self.engage_kind, self._session_set_ms = "pull", 0.0
    elif (up_edge or dn_edge) and not enabled:
      # A newer tap while cruise is on but long is not ours (lat-only / gas held): latch vEgo at this tap.
      self.engage_kind, self.engage_vego_ms, self._session_set_ms = "tap", max(float(v_ego_ms), 0.0), 0.0
    elif (up_edge or dn_edge) and enabled:
      self.engage_kind = "tap"   # engaged tip: leaves SLC; the tipped set is remembered below

    if rising:
      kind = self.engage_kind
      if kind == "pull":
        self.sticky_vego = False
        self._clear_tip()
        self._travel_ref_ms = 0.0
      else:
        latched = self._session_set_ms if self._session_set_ms > 0.0 else max(float(self.engage_vego_ms), 0.0)
        if self._session_set_ms <= 0.0:
          latched = round_latch_ms(latched, self.is_metric)   # v6: the tip latch is a whole display unit
        if kind != "tap" and latched < 0.1:
          # Unclassified engage at a standstill: no vEgo-0 latch. The standstill rule is unchanged
          # (op_long_set_speed: limit+offset, a fresh tap's 15 mph, or NO_ENTRY ap1SpeedLimitUnknown).
          self.sticky_vego = False
        else:
          self.sticky_vego = True
          self.latched_vego_ms = latched
          if kind == "tap" and float(getattr(self, "_travel_ref_ms", 0.0) or 0.0) <= 0.0 and float(self.latched_vego_ms) > 0.0:
            self._travel_ref_ms = float(self.latched_vego_ms)
          if self.tap_from_zero_ms > 0.0 and self.latched_vego_ms < 0.1:
            # AP1 openpilot long: a tap engage at a standstill sets 15 mph, not a sticky 0 (0.9.7 latched vEgo 0).
            self.latched_vego_ms = float(self.tap_from_zero_ms)
        self._clear_tip()

    if enabled and cruise:
      # Remember the driver's latch so a long re-rise in this cruise session (gas override > DROP_S) restores it.
      if self.sticky_vego and float(self.latched_vego_ms) > 0.0:
        self._session_set_ms = float(self.latched_vego_ms)
      elif float(self.tip_ms) > 0.0:
        self._session_set_ms = float(self.tip_ms)
      else:
        self._session_set_ms = 0.0   # SLC tracking (pull): nothing to restore

    if not enabled:
      self.sticky_vego = False
      self._clear_tip()
    # A longitudinal drop while cruise stays on restores the driver set on the re-rise.
    # Keep the acknowledged travel across that drop so a later up tap does not snap back to travel.
    if not cruise:
      self._travel_ref_ms = 0.0

    self._prev_enabled = enabled
    self._prev_cruise = cruise
    self._prev_rwd = bool(rwd_pressed)
    self._prev_up = bool(up_pressed)
    self._prev_dn = bool(decel_pressed)

    # Tip or sticky blocks SLC raise; RWD pull clears tip so raise may re-latch.
    allow_raise = (not self.sticky_vego) and (float(self.tip_ms) <= 0.0)
    sticky = self.latched_vego_ms if self.sticky_vego else None
    if self.tap_from_zero_ms > 0.0 and sticky is not None and sticky <= 0.0:
      sticky = None  # AP1 openpilot long: a sticky 0 is no set
    return allow_raise, sticky


class Ap1SlcLimitGuard:
  """AP1 posted-limit sanity filter for SLC (logged drive: 45→5 mph blip ~1.4 s).

  Applied in bogpilot_vcruise to the SLC target/offset it uses and publishes
  (bogpilotPlan.slcSpeedLimit[+Offset]), so SLC tracking after a pull, pull
  engage (controlsd initialize_v_cruise) and the speed-limit sign all see it.
  Tip-engage / engaged-tip holds ignore limits anyway.

    - 0 / no limit (< 1 m/s): passed through unchanged (existing SLC behaviour).
    - Posted limit below MIN_VALID_MPH (15): not a limit — keep the previous
      accepted limit. 15 itself is valid (school zones).
    - Rises and normal drops: accepted immediately (as before).
    - Sudden drop (more than SUDDEN_DROP_MPH, or below SUDDEN_DROP_RATIO of the
      accepted limit): must persist CONFIRM_S before it is accepted.
    - Except a drop straight back to the limit that was in force before a rise
      less than RETURN_WINDOW_S ago: accepted immediately (logged drive: a bogus
      35->80 rise was otherwise held 2 s longer on the way back to 35).
  The offset is the one SLC reported for the accepted limit.
  """

  MIN_VALID_MPH = 15.0
  SUDDEN_DROP_MPH = 15.0   # 45→30 / 55→40 (−15) stay immediate; 45→25 confirms
  SUDDEN_DROP_RATIO = 0.5  # 30→15 stays immediate; 40→15 confirms
  CONFIRM_S = 2.0          # 02a blip lasted ~1.4 s
  SAME_MPH = 1.0           # candidate counts as "the same" within ±1 mph
  EPS_MPH = 0.25           # kph/mph float noise around the thresholds
  RETURN_WINDOW_S = 30.0   # drop back to the pre-rise limit within this time is immediate

  def __init__(self):
    self.target_ms = 0.0
    self.offset_ms = 0.0
    self._pending_ms = 0.0
    self._pending_s = 0.0
    self._pre_rise_ms = 0.0
    self._since_rise_s = 0.0

  def _accept(self, target_ms: float, offset_ms: float):
    if self.target_ms >= 1.0 and float(target_ms) > self.target_ms + 1e-3:
      self._pre_rise_ms = self.target_ms
      self._since_rise_s = 0.0
    self.target_ms = float(target_ms)
    self.offset_ms = float(offset_ms)
    self._pending_ms = 0.0
    self._pending_s = 0.0

  def update(self, raw_target_ms: float, raw_offset_ms: float, dt: float = 0.05):
    """Returns (target_ms, offset_ms) to use for SLC."""
    raw = float(raw_target_ms)
    raw_mph = raw * CV.MS_TO_MPH
    cur_mph = self.target_ms * CV.MS_TO_MPH
    self._since_rise_s += float(dt)
    back_to_pre_rise = (self._pre_rise_ms >= 1.0 and self._since_rise_s <= self.RETURN_WINDOW_S and
                        abs(raw - self._pre_rise_ms) * CV.MS_TO_MPH <= self.SAME_MPH)
    if raw < 1.0:
      self._accept(raw, raw_offset_ms)
    elif raw_mph < self.MIN_VALID_MPH - self.EPS_MPH:
      self._pending_ms = 0.0
      self._pending_s = 0.0
    else:
      sudden = cur_mph > 0.0 and raw_mph < cur_mph and (
        (cur_mph - raw_mph) > self.SUDDEN_DROP_MPH + self.EPS_MPH or
        raw_mph < cur_mph * self.SUDDEN_DROP_RATIO - self.EPS_MPH)
      if not sudden or back_to_pre_rise:
        self._accept(raw, raw_offset_ms)
      else:
        if self._pending_s > 0.0 and abs(raw - self._pending_ms) * CV.MS_TO_MPH <= self.SAME_MPH:
          self._pending_s += float(dt)
        else:
          self._pending_ms = raw
          self._pending_s = float(dt)
        if self._pending_s >= self.CONFIRM_S - 1e-6:
          self._accept(raw, raw_offset_ms)
    return self.target_ms, self.offset_ms


def ap1_cruise_ms(v_cruise_ms: float, sticky_vego_ms: float | None, tip_ms: float,
                  allow_raise: bool, slc_desired_ms: float | None, slc_target_ms: float,
                  cruising_speed_ms: float, sticky_zero_is_none: bool = False) -> float:
  """AP1 set authority after Ap1RaiseHoldoff.update (used by phase3_speed_control).

  Sticky (stalk-tip engage) and tipped set are the driver's set: they hold
  through posted-limit changes in BOTH directions until RWD pull / disengage.
  SLC tracking (after a pull, allow_raise) keeps the post-min value (follows
  lower limits) and lifts to SLC+offset on higher limits.

  The Curve Speed Controller acts through the planner's curve candidate, never through this set, so the former
  csc_controlling_speed / csc_target_ms arguments (always False / unused at the only caller) were removed in
  control-layering step 4 with no behavior change.
  """
  if sticky_zero_is_none and sticky_vego_ms is not None and float(sticky_vego_ms) <= 0.0:
    sticky_vego_ms = None  # AP1 openpilot long: a sticky 0 (0.9.7 standstill tap engage) is no set
  if sticky_vego_ms is not None:
    return float(sticky_vego_ms)
  if float(tip_ms) > 0.0:
    return float(tip_ms)
  if allow_raise:
    return apply_slc_raise_after_min(
      v_cruise_ms, slc_desired_ms, slc_target_ms, cruising_speed_ms,
      False, v_cruise_ms)
  return v_cruise_ms


def cluster_display_kph(v_cruise_cluster_kph: float, bogpilot_v_cruise_ms: float) -> float:
  """Comma / HUD set digit follows the SLC-raised planner cruise when higher.

  Never lowers the displayed set for curve-speed slowdowns — only lifts when
  bogpilotPlan.vCruise is above the DI-seeded cluster set.

  When pcmCruise standstill zeros DI set, VCruiseHelper publishes UNSET (255).
  Prefer the bogpilot plan digit over the sentinel so comma does not show ~158.
  """
  fp_kph = float(bogpilot_v_cruise_ms) * CV.MS_TO_KPH
  cluster = float(v_cruise_cluster_kph)
  if cluster >= V_CRUISE_UNSET_KPH - 0.5:
    return fp_kph if fp_kph > 0.0 else cluster
  if fp_kph > cluster:
    return fp_kph
  return cluster


def cruise_set_mph(set_speed_ms: float | None) -> float | None:
  """Convert OP set speed (m/s) to mph for DAS_accSpeedLimit (DBC factor 0.4).

  Returns None (keep stock IC set) for missing/non-positive speeds and for the
  V_CRUISE_UNSET sentinel (255 kph ≈ 158 mph) that pcmCruise publishes when
  DI_cruiseSet is 0 at standstill — packing that onto 0x389 made the cluster digital set lock ~90
  (logged drive). Also rejects values above V_CRUISE_MAX.
  """
  if set_speed_ms is None:
    return None
  speed = float(set_speed_ms)
  if speed <= 0.0:
    return None
  # UNSET leak: hud.setSpeed = 255 kph * KPH_TO_MS
  if speed >= V_CRUISE_UNSET_MS * 0.95:
    return None
  mph = speed * CV.MS_TO_MPH
  if mph <= 0.0 or mph > V_CRUISE_MAX_MPH + 0.5:
    return None
  return mph
