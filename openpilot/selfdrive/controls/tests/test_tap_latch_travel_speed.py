"""Stalk tap rule for every legacy Tesla: the first moving tap, up or down, latches the CURRENT travel speed moved in the
direction of the tap at once: light +-1, deep to the next / previous multiple of 5 (stock openpilot and Tesla TACC).

AP1 Model S and Model X openpilot long (planner holdoff, opendbc tesla_ap1/slc_raise.py) and Pre-AP with pedal (VCruiseHelper
detent, selfdrive/car/cruise.py) use the same helper (slc_raise.tap_travel_latch_ms), on the comma 3X and the comma 4 alike,
whatever controls the speed (SLC, CSC, plain cruise, a lead, Experimental). The tapped speed holds through lower and higher
posted limits until a stalk pull re-arms SLC. Only a planner forced stop may slow the car below it; an up tap cancels that.
"""
import math
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from opendbc.car.tesla_ap1 import slc_raise
from opendbc.car.tesla_ap1.slc_raise import (Ap1RaiseHoldoff, first_tap_set_ms, later_tap_from_travel_ms,
                                             tap_travel_latch_ms, up_tap_from_target_ms)
from openpilot.common.bogpilot_onroad_toggles import onroad_toggles
from openpilot.selfdrive.controls.lib import phase3_speed_control as sc
from openpilot.selfdrive.controls.lib.phase3_long_stopping import ForceStopController
from openpilot.selfdrive.controls.tests import test_stalk_repeat_1mph_preap as pa
from openpilot.selfdrive.controls.tests.test_phase3_speed_control import FakeStore, Sm, run

MPH = sc.MPH_TO_MS
KPH = sc.KPH_TO_MS
DT = sc.DT_MDL
ROOT = Path(__file__).resolve().parents[4]

CPS = {
  "AP1_S": NS(carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True, radarUnavailable=False, enableBsm=True),
  "AP1_X": NS(carFingerprint="TESLA_AP1_MODELX", openpilotLongitudinalControl=True, radarUnavailable=False, enableBsm=True),
}
CP_PREAP = NS(carFingerprint="TESLA_PREAP_MODELS", openpilotLongitudinalControl=True, pcmCruise=False, radarUnavailable=True,
              enableBsm=False)
TAPS = [("up", 16), ("dn", 32), ("up", 4), ("dn", 8)]
TAP_IDS = ["light_up", "light_dn", "deep_up", "deep_dn"]
def first_units(travel, spd):
  """The set a first moving tap gives, in display units, from the whole-unit travel speed: light +-1; deep the next
  multiple of 5 above (up) or the previous multiple of 5 below (down)."""
  if spd == 16:
    return travel + 1
  if spd == 32:
    return travel
  if spd == 4:
    return (travel // 5 + 1) * 5
  return travel


def first(travel_mph, spd):
  return first_units(travel_mph, spd) * MPH


def first_up(target, travel, spd):
  """The set a first moving UP tap gives, in display units: the cruise target +1 (light) / next multiple of 5 (deep),
  never below the travel-speed rule (travel +1 / the next 5 above travel)."""
  step = target + 1 if spd == 16 else (target // 5 + 1) * 5
  return max(step, first_units(travel, spd))


def ctl_for(model, slc=True, **vals):
  cp = CPS[model]
  vals.setdefault("SpeedLimitController", "1" if slc else "0")
  vals.setdefault("SLCPriority1", "Dashboard")
  t = onroad_toggles(FakeStore(**vals), cp)
  return sc.Ap1SpeedControl(cp, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True, auto_speed=True), Sm()


def engage(ctl, sm, v, limit, car_set):
  """Pull engage at v (SLC on: limit + offset; SLC off: the car set)."""
  run(ctl, sm, car_set, v, limit=limit, cruise=False, rwd=True)
  run(ctl, sm, car_set, v, limit=limit, cruise=False)
  return run(ctl, sm, car_set, v, limit=limit, cruise=True)


def tap(ctl, sm, car_set, v, kind, spd, ticks=1, **kw):
  out = None
  for _ in range(ticks):
    out = run(ctl, sm, car_set, v, up=kind == "up", dn=kind == "dn", spd=spd, **kw)
  run(ctl, sm, car_set, v, **kw)
  return out


def school_zone(model, **vals):
  """SLC engaged by a pull in a 25 zone: 25 + 5 (default band offset) = 30."""
  ctl, sm = ctl_for(model, **vals)
  assert engage(ctl, sm, 25 * MPH, 25 * MPH, 25 * MPH) == pytest.approx(30 * MPH, abs=1e-3)
  assert run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, n=20) == pytest.approx(30 * MPH, abs=1e-3)
  return ctl, sm


# ---------------- the shared helper ----------------

@pytest.mark.parametrize("v_mph,want", [(14.0, 14), (14.49, 14), (14.5, 15), (46.3, 46), (0.3, 0)])
def test_helper_rounds_half_up_like_the_engage_latch(v_mph, want):
  got = tap_travel_latch_ms(v_mph * MPH)
  assert got == pytest.approx(slc_raise.round_latch_ms(v_mph * MPH))
  if want:
    assert got == pytest.approx(want * MPH)


@pytest.mark.parametrize("v", [0.0, 0.05, float("nan"), -1.0])
def test_helper_is_none_while_stopped(v):
  assert tap_travel_latch_ms(v) is None


def test_helper_caps_at_cruise_max():
  assert tap_travel_latch_ms(200 * MPH) == pytest.approx(145 * KPH)


@pytest.mark.parametrize("v_mph,direction,deep,want", [
  (52, 1, False, 53), (52, 1, True, 55), (52, -1, False, 52), (52, -1, True, 52),
  (50, 1, True, 55), (54, 1, True, 55), (55, 1, True, 60), (50, -1, True, 50), (54, -1, True, 54), (51, -1, True, 51),
  (3, -1, True, 3), (3, -1, False, 3), (2, -1, True, 2), (5, -1, True, 5),
])
def test_first_tap_set_helper_steps_and_clamps(v_mph, direction, deep, want):
  assert first_tap_set_ms(v_mph * MPH, direction, deep) == pytest.approx(want * MPH)


def test_first_tap_set_helper_extremes():
  assert first_tap_set_ms(0.5 * MPH, -1, False) == pytest.approx(0.5 * MPH)    # a crawl under the floor never rises
  assert first_tap_set_ms(88 * MPH, 1, True) == pytest.approx(90 * MPH)        # 90 mph is still under the 145 km/h maximum
  assert first_tap_set_ms(90 * MPH, 1, True) == pytest.approx(145 * KPH)       # up is capped at the cruise maximum, 145 km/h
  assert first_tap_set_ms(145 * KPH, 1, False) == pytest.approx(145 * KPH)
  assert first_tap_set_ms(100 * KPH, 1, True, True) == pytest.approx(105 * KPH)   # metric: km/h multiples of 5
  assert first_tap_set_ms(83 * KPH, 1, True, True) == pytest.approx(85 * KPH)
  assert first_tap_set_ms(83 * KPH, -1, True, True) == pytest.approx(83 * KPH)
  assert first_tap_set_ms(100 * KPH, -1, False, True) == pytest.approx(100 * KPH)
  assert first_tap_set_ms(5 * KPH, -1, True, True) == pytest.approx(5 * KPH)


# ---------------- AP1 Model S / Model X openpilot long ----------------

@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_slc_30_traveling_14_first_tap_is_14_plus_or_minus_the_step(model, kind, spd):
  """School zone / neighbourhood: SLC set 30, car at 14. Light up 31, deep up 35 (the set +1 / +5); light down 13, deep down 10."""
  ctl, sm = school_zone(model)
  want = (first_up(30, 14, spd) if kind == "up" else first_units(14, spd)) * MPH
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, kind, spd, limit=25 * MPH) == pytest.approx(want, abs=1e-3)
  assert run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, n=60) == pytest.approx(want, abs=1e-3)
  assert ctl.holdoff.engage_kind == "tap"


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("slc", [True, False], ids=["slc_on", "slc_off"])
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_tap_latches_travel_speed_slc_on_and_off(model, slc, kind, spd):
  ctl, sm = ctl_for(model, slc)
  set_mph = round(engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH) / MPH)
  assert set_mph > 59
  # Up: the set +1 / +5. Down: 46.3 -> 46, -1 / previous 5.
  want = (first_up(set_mph, 46, spd) if kind == "up" else first_units(46, spd)) * MPH
  assert tap(ctl, sm, 60 * MPH, 46.3 * MPH, kind, spd) == pytest.approx(want, abs=1e-3)
  assert run(ctl, sm, 60 * MPH, 46.3 * MPH, n=40) == pytest.approx(want, abs=1e-3)   # holds


@pytest.mark.parametrize("model", list(CPS))
def test_lower_limit_after_the_latch_keeps_it_and_a_pull_rearms_slc(model):
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  for limit in (15 * MPH, 20 * MPH, 45 * MPH):     # a lower school-zone sign, then a higher limit: neither moves it
    assert run(ctl, sm, 25 * MPH, 14 * MPH, limit=limit, n=60) == pytest.approx(14 * MPH, abs=1e-3)
  run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, n=60)
  run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, rwd=True)
  out = run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, rwd=True)   # a pull re-arms SLC: 25 + 5
  assert out == pytest.approx(30 * MPH, abs=1e-3)
  assert ctl.holdoff.tip_ms == 0.0


@pytest.mark.parametrize("model", list(CPS))
def test_tap_up_is_a_step_from_the_set_not_the_travel_speed(model):
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 18.4 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(31 * MPH, abs=1e-3)   # set 30 + 1


@pytest.mark.parametrize("model", list(CPS))
def test_repeat_taps_step_down_from_the_latch(model):
  """The first light down at 14 gives 13. Later taps use the standard steps from that latch: light down 12, deep down 10
  (previous 5). A later light up steps from 10 to 11, not back to the travel speed 17."""
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(13 * MPH, abs=1e-3)   # quick 2nd: 13
  assert tap(ctl, sm, 25 * MPH, 12.2 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(10 * MPH, abs=1e-3)
  assert tap(ctl, sm, 25 * MPH, 16.8 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(11 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("slc", [True, False], ids=["slc_on", "slc_off"])
def test_repeated_deep_down_taps_slow_the_car(model, slc):
  """Set 30, car at 22: three deep down taps used to stay 22, 22, 22 and the car never slowed.
  Now 20 -> 15 -> 10. With the car at 24.8, five deep down taps give 20, 15, 10, 5 and then the 1 mph floor."""
  ctl, sm = ctl_for(model, slc)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8, limit=25 * MPH) for _ in range(4)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (22, 20, 15, 10)]
  assert run(ctl, sm, 30 * MPH, 22.0 * MPH, limit=25 * MPH, n=40) == pytest.approx(10 * MPH, abs=1e-3)
  ctl, sm = ctl_for(model, slc)
  engage(ctl, sm, 24.8 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 24.8 * MPH, "dn", 8, limit=25 * MPH) for _ in range(6)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (25, 20, 15, 10, 5, 1)]


@pytest.mark.parametrize("model", list(CPS))
def test_later_down_tap_steps_from_the_travel_speed_when_csc_slowed_the_car(model):
  """Latch 22 (a first light down at 22), CSC has slowed the car to 16.3: a later deep down tap is the previous 5 below the
  travel speed 16 = 15, not the previous 5 of the latch (20); a later light down tap is 16 - 1 = 15. If the standard step
  is already below the travel speed it is kept (latch 22 -> previous 5 = 20 with the car at 22)."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "dn", 8) == pytest.approx(15 * MPH, abs=1e-3)
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "dn", 32) == pytest.approx(15 * MPH, abs=1e-3)
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8) == pytest.approx(20 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_later_up_taps_keep_stepping_above_travel(model):
  """After a first deep down tap at 22 gives 20, later deep up taps step 25, 30, 35 while the car stays at 22.
  They used to fall back to the travel speed on every other up tap."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8) ]
  got += [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "up", 4) for _ in range(3)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (22, 25, 30, 35)]


@pytest.mark.parametrize("model", list(CPS))
def test_later_up_after_csc_slowed_the_car_steps_up_from_the_latch_and_never_lowers_it(model):
  """Latch 21 (a first light down at 22), CSC slowed the car to 16: a later deep up tap steps from the latch to the next 5
  (25), it does not drop the set to the slower travel speed. The next deep up taps keep stepping, 30 then 35."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "up", 4) == pytest.approx(25 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.0 * MPH, "up", 4) == pytest.approx(30 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.0 * MPH, "up", 4) == pytest.approx(35 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_up_taps_while_slowing_behind_a_lead_never_chase_the_set_down(model):
  """SLC 55, the car slows through 30 behind a lead: a first light up tap is 56 (the set 55 + 1), a second light up tap while
  the car is at 28 is 57, never lower (the set never follows the falling travel speed on an up tap)."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 50 * MPH, 50 * MPH, 55 * MPH)
  assert tap(ctl, sm, 55 * MPH, 30.0 * MPH, "up", 16, limit=50 * MPH) == pytest.approx(56 * MPH, abs=1e-3)
  assert tap(ctl, sm, 55 * MPH, 28.2 * MPH, "up", 16, limit=50 * MPH) == pytest.approx(57 * MPH, abs=1e-3)
  assert tap(ctl, sm, 55 * MPH, 25.0 * MPH, "up", 16, limit=50 * MPH) == pytest.approx(58 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_up_tap_may_pull_down_to_travel_when_that_option_is_on(model, monkeypatch):
  """The option: a later up tap with the car already below the latch is travel +1 / the next 5 (it can lower the set)."""
  monkeypatch.setattr(slc_raise, "UP_TAP_MAY_PULL_DOWN_TO_TRAVEL", True)
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "up", 4) == pytest.approx(20 * MPH, abs=1e-3)    # min(25, next 5 above 16)
  assert tap(ctl, sm, 30 * MPH, 16.0 * MPH, "up", 4) == pytest.approx(25 * MPH, abs=1e-3)    # then normal steps


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_held_lever_never_steps_from_the_first_tap(model, kind, spd):
  ctl, sm = ctl_for(model)
  set_mph = round(engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH) / MPH)
  outs = [run(ctl, sm, 60 * MPH, 50.2 * MPH, up=kind == "up", dn=kind == "dn", spd=spd) for _ in range(int(1.5 / DT))]
  want = (first_up(set_mph, 50, spd) if kind == "up" else first_units(50, spd)) * MPH
  assert all(o == pytest.approx(want, abs=1e-3) for o in outs)


@pytest.mark.parametrize("model", list(CPS))
def test_light_then_deep_ignores_upgrade_on_first_down_tap(model):
  """First moving down tap: light (32) passing through to deep (8) locks exact travel speed (50) and ignores the mid-press deep upgrade."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH)
  assert run(ctl, sm, 60 * MPH, 50.2 * MPH, dn=True, spd=32) == pytest.approx(50 * MPH, abs=1e-3)
  outs = [run(ctl, sm, 60 * MPH, 50.2 * MPH, dn=True, spd=8) for _ in range(int(1.0 / DT))]
  assert all(o == pytest.approx(50 * MPH, abs=1e-3) for o in outs)


@pytest.mark.parametrize("v_kph,want", [(73.6, 74), (73.4, 73), (73.5, 74)])
def test_metric_latch_is_whole_kph(v_kph, want):
  ctl, sm = ctl_for("AP1_S", IsMetric="1")
  engage(ctl, sm, 100 * KPH, 90 * KPH, 100 * KPH)
  assert tap(ctl, sm, 100 * KPH, v_kph * KPH, "up", 16) == pytest.approx(98 * KPH, abs=1e-3)   # the set (90 + 7) + 1 km/h


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind", ["up", "dn"])
def test_gas_pressed_tap_locks_the_pressed_speed(model, kind):
  """Set 30 (SLC), driver pushes to 36 and taps: the set is 36 after the gas comes off, up or down."""
  ctl, sm = school_zone(model)
  run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=3)
  tap(ctl, sm, 25 * MPH, 36.2 * MPH, kind, 16 if kind == "up" else 32, limit=25 * MPH, gas=True)
  run(ctl, sm, 25 * MPH, 36.2 * MPH, limit=25 * MPH, gas=True, n=3)
  out = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, n=40)
  assert out == pytest.approx(36 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind", ["up", "dn"])
def test_gas_held_past_override_tap_locks_the_pressed_speed(model, kind):
  """Long not ours while the gas is down (longActive False): the tap is remembered and the pressed speed latched on return."""
  ctl, sm = school_zone(model)
  run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, long_active=False, n=40)
  tap(ctl, sm, 25 * MPH, 36.2 * MPH, kind, 16 if kind == "up" else 32, limit=25 * MPH, gas=True, long_active=False)
  run(ctl, sm, 25 * MPH, 36.2 * MPH, limit=25 * MPH, gas=True, long_active=False, n=5)
  out = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, n=40)
  assert out == pytest.approx(36 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_later_gas_pressed_tap_locks_the_pressed_speed(model, kind, spd):
  """Latch 21 (a first light down at 22), then the driver pushes to 36 and taps again: the later tap keeps the pressed speed 36,
  never a standard step from the latch (22 / 25 / 20 / 15) that would drop the set below the speed the driver is holding."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(22 * MPH, abs=1e-3)
  run(ctl, sm, 30 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=3)
  tap(ctl, sm, 30 * MPH, 36.2 * MPH, kind, spd, limit=25 * MPH, gas=True)
  run(ctl, sm, 30 * MPH, 36.2 * MPH, limit=25 * MPH, gas=True, n=3)
  assert run(ctl, sm, 30 * MPH, 36 * MPH, limit=25 * MPH, n=40) == pytest.approx(36 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_standstill_keeps_the_stopped_rules(model):
  """Below 0.1 m/s there is no travel speed to latch: the old step from the set (and tap from 0) stays."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 20.0, 45 * MPH, 20.0)                  # 45 + 5 = 50
  assert tap(ctl, sm, 20.0, 0.0, "dn", 32) == pytest.approx(49 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_slc_off_tap_keeps_the_plan_valid_for_the_cluster(model):
  ctl, sm = ctl_for(model, slc=False)
  engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH)
  assert not ctl.tap_latched
  assert tap(ctl, sm, 60 * MPH, 46.3 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(46 * MPH, abs=1e-3)
  assert ctl.tap_latched and not ctl.active
  plan = NS()
  ctl.fill(plan)
  assert (plan.slcSpeedLimit, plan.slcSpeedLimitSource) == (0.0, "")
  run(ctl, sm, 60 * MPH, 46.3 * MPH, rwd=True, n=2)
  assert not ctl.tap_latched


@pytest.mark.parametrize("model", list(CPS))
def test_slc_off_without_taps_is_the_unchanged_passthrough(model):
  ctl, sm = ctl_for(model, slc=False)
  engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH)
  assert run(ctl, sm, 60 * MPH, 58 * MPH, n=20) == pytest.approx(60 * MPH, abs=1e-3)
  assert run(ctl, sm, 57 * MPH, 58 * MPH, n=5) == pytest.approx(57 * MPH, abs=1e-3)


# ---------------- forced stop: the only override ----------------

def _confirmed_stop(fs, v_cruise, v_ego):
  for _ in range(int(1.2 / DT)):
    res = fs.update(enabled=True, option=True, stop_light_detected=True, model_stopped=True, gas_pressed=False,
                    accel_pressed=False, standstill=False, model_length=40.0, v_ego=v_ego, v_cruise=v_cruise,
                    planner_time=10.0, dt=DT)
  return res


@pytest.mark.parametrize("model", list(CPS))
def test_forced_stop_overrides_a_down_tap_and_an_up_tap_cancels_it(model):
  ctl, sm = school_zone(model)
  fs = ForceStopController()
  res = _confirmed_stop(fs, 30 * MPH, 14 * MPH)
  assert res.forcing_stop and res.target < 14 * MPH
  # down tap during the stop: the set is the travel speed - 1, the stop still wins (lower target)
  set_ms = tap(ctl, sm, 25 * MPH, 12.3 * MPH, "dn", 32, limit=25 * MPH)
  assert set_ms == pytest.approx(12 * MPH, abs=1e-3)
  res = fs.update(enabled=True, option=True, stop_light_detected=True, model_stopped=True, gas_pressed=False,
                  accel_pressed=False, standstill=False, model_length=30.0, v_ego=12.3 * MPH, v_cruise=set_ms,
                  planner_time=10.0, dt=DT)
  assert res.forcing_stop and res.target < set_ms
  # later up tap: cancels the stop (accelPressed) and steps the latch up to 12, not down to the slower travel speed
  set_ms = run(ctl, sm, 25 * MPH, 9.6 * MPH, up=True, spd=16, limit=25 * MPH)
  res = fs.update(enabled=True, option=True, stop_light_detected=True, model_stopped=True, gas_pressed=False,
                  accel_pressed=True, standstill=False, model_length=20.0, v_ego=9.6 * MPH, v_cruise=set_ms,
                  planner_time=10.0, dt=DT)
  assert set_ms == pytest.approx(13 * MPH, abs=1e-3)
  assert not res.forcing_stop and res.target == pytest.approx(set_ms)
  assert run(ctl, sm, 25 * MPH, 9.6 * MPH, limit=25 * MPH, n=20) == pytest.approx(13 * MPH, abs=1e-3)


def test_force_decel_wins_after_the_stalk_set():
  """forceDecel (driver monitoring no response / soft disable) zeroes the target AFTER the SLC / tap set is applied."""
  src = (ROOT / "openpilot/selfdrive/controls/lib/longitudinal_planner.py").read_text()
  upd = src.index("v_cruise = self.speed_control.update(")
  again = src.index("if sm[\"controlsState\"].forceDecel:", upd)
  assert src.index("v_cruise = 0.0", again) < src.index("personality = sm['selfdriveState'].personality", upd)


# ---------------- Pre-AP with pedal (VCruiseHelper, 100 Hz) ----------------

@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_tap_latches_travel_speed(lever):
  want = first_up(50, 46, lever) if lever in (pa.LIGHT_UP, pa.DEEP_UP) else first_units(46, lever)
  assert pa.stepped(pa.drive(pa.make(50), [(lever, 0.10), (0, 0.5)], v_ego=46.3 * MPH)) == [want]


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_set_30_traveling_14_gives_14_plus_or_minus_the_step(lever):
  want = first_up(30, 14, lever) if lever in (pa.LIGHT_UP, pa.DEEP_UP) else first_units(14, lever)
  assert pa.stepped(pa.drive(pa.make(30), [(lever, 0.10), (0, 0.5)], v_ego=14 * MPH)) == [want]


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_held_lever_never_steps(lever):
  want = first_up(60, 50, lever) if lever in (pa.LIGHT_UP, pa.DEEP_UP) else first_units(50, lever)
  assert pa.stepped(pa.drive(pa.make(60), [(lever, 1.5), (0, 0.3)], v_ego=50.2 * MPH)) == [want]


def test_preap_light_then_deep_ignores_upgrade_on_first_down_tap():
  assert pa.stepped(pa.drive(pa.make(60), [(pa.LIGHT_DOWN, 0.05), (pa.DEEP_DOWN, 1.0), (0, 0.2)], v_ego=50.2 * MPH)) == [50]


def test_preap_repeat_taps_step_down_from_the_latch():
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.3)], v_ego=14 * MPH)) == [14]
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=12.2 * MPH)) == [10]
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_UP, 0.1), (0, 0.3)], v_ego=16.8 * MPH)) == [11]


def test_preap_repeated_deep_down_taps_slow_the_car():
  h = pa.make(30)
  got = []
  for _ in range(4):
    got += pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH))
  assert got == [22, 20, 15, 10]


def test_preap_later_up_taps_keep_stepping_above_travel():
  h = pa.make(30)
  got = []
  got += pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH))
  for _ in range(3):
    got += pa.stepped(pa.drive(h, [(pa.DEEP_UP, 0.1), (0, 0.3)], v_ego=22.0 * MPH))
  assert got == [22, 25, 30, 35]


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_later_gas_pressed_tap_locks_the_pressed_speed(lever):
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH)) == [22]
  assert pa.stepped(pa.drive(h, [(lever, 0.1), (0, 0.3)], gas=True, v_ego=36.2 * MPH)) == [36]


def test_preap_repeated_down_tap_with_gas_never_goes_below_vego():
  h = pa.make(30)
  pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], gas=True, v_ego=22.0 * MPH)
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], gas=True, v_ego=22.0 * MPH)) in ([], [22])


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN])
def test_preap_gas_pressed_tap_locks_the_pressed_speed(lever):
  assert pa.stepped(pa.drive(pa.make(30), [(lever, 0.1), (0, 0.2)], gas=True, v_ego=36.2 * MPH)) == [36]


@pytest.mark.parametrize("v_kph,want", [(73.6, 74), (73.4, 73)])
def test_preap_metric_half_up(v_kph, want):
  assert pa.stepped(pa.drive(pa.make(100, metric=True), [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], metric=True, v_ego=v_kph * KPH)) == [want]


def test_preap_standstill_keeps_step_rules():
  assert pa.stepped(pa.drive(pa.make(50), [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], standstill=True, v_ego=0.0)) == [49]


def test_preap_auto_speed_planner_adopts_the_car_layer_latch_once():
  """Pre AP Auto Speed on: VCruiseHelper latched 14; the planner holdoff must not step it again (was 15 / 20)."""
  t = onroad_toggles(FakeStore(SpeedLimitController="1", SLCPriority1="Dashboard"), CP_PREAP)
  ctl = sc.Ap1SpeedControl(CP_PREAP, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True, auto_speed=True)
  sm = Sm()
  engage(ctl, sm, 25 * MPH, 25 * MPH, 30 * MPH)
  for kind, spd in TAPS:
    out = tap(ctl, sm, 14 * MPH, 14 * MPH, kind, spd, limit=25 * MPH)
    assert out == pytest.approx(14 * MPH, abs=1e-3), (kind, spd)
  assert run(ctl, sm, 14 * MPH, 14 * MPH, limit=15 * MPH, n=40) == pytest.approx(14 * MPH, abs=1e-3)


# ---------------- comma 3X vs comma 4 parity ----------------

DEVICE_FREE = [
  "opendbc_repo/opendbc/car/tesla_ap1/slc_raise.py",
  "opendbc_repo/opendbc/car/tesla_ap1/stalk_repeat.py",
  "opendbc_repo/opendbc/car/tesla_ap1/op_long_set_speed.py",
  "openpilot/selfdrive/car/cruise.py",
  "openpilot/selfdrive/controls/lib/phase3_speed_control.py",
  "openpilot/selfdrive/controls/lib/longitudinal_planner.py",
  "openpilot/selfdrive/controls/lib/phase3_long_stopping.py",
]


@pytest.mark.parametrize("rel", DEVICE_FREE)
def test_tap_code_has_no_device_branch(rel):
  src = (ROOT / rel).read_text()
  for needle in ("get_device_type", "big_ui", "BIG_UI", "\"mici\"", "'mici'", "\"tizi\"", "'tizi'", "\"tici\"", "'tici'"):
    assert needle not in src, f"{rel} reads {needle}"


def _trace(model):
  ctl, sm = school_zone(model)
  out = [tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 8, limit=25 * MPH), tap(ctl, sm, 25 * MPH, 18.4 * MPH, "up", 16, limit=25 * MPH),
         run(ctl, sm, 25 * MPH, 18 * MPH, limit=15 * MPH, n=20)]
  h = pa.make(30)
  out.append(pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.2)], v_ego=14 * MPH)))
  return out


@pytest.mark.parametrize("model", list(CPS))
def test_comma_3x_and_comma_4_give_the_same_sets(model, monkeypatch):
  from openpilot.common.hardware import HARDWARE
  got = {}
  for device in ("tizi", "mici"):
    monkeypatch.setattr(HARDWARE, "get_device_type", lambda d=device: d)
    got[device] = _trace(model)
  assert got["tizi"] == got["mici"]
  assert got["tizi"][0] == pytest.approx(14 * MPH, abs=1e-3) and got["tizi"][3] == [14]


def test_ap1_holdoff_direct_engaged_deep_down_from_slc():
  """The holdoff itself (no planner): engaged at SLC 30, moving 14, deep down -> the previous 5 below 14 = 10."""
  h = Ap1RaiseHoldoff(round_whole=True)
  h.update(False, False, False, True, 30 * MPH, 14 * MPH, current_set_ms=0.0, cruise_on=True)
  for _ in range(5):
    h.update(True, False, False, False, 30 * MPH, 14 * MPH, current_set_ms=30 * MPH, cruise_on=True)
  h.update(True, True, False, False, 30 * MPH, 14 * MPH, current_set_ms=30 * MPH, tip_full=True, cruise_on=True)
  assert h.tip_ms == pytest.approx(14 * MPH)
  assert math.isfinite(h.tip_ms)

# ---------------- after a latch, nothing may command a set or target above it ----------------

def test_cap_at_latch_helper():
  assert slc_raise.cap_at_latch_ms(20 * MPH, 14 * MPH) == pytest.approx(14 * MPH)
  assert slc_raise.cap_at_latch_ms(10 * MPH, 14 * MPH) == pytest.approx(10 * MPH)
  assert slc_raise.cap_at_latch_ms(20 * MPH, 0.0) == pytest.approx(20 * MPH)
  assert slc_raise.cap_at_latch_ms(20 * MPH, None) == pytest.approx(20 * MPH)


@pytest.mark.parametrize("model", list(CPS))
def test_higher_slc_limit_cannot_raise_the_latch(model):
  """A higher posted limit after the latch must not lift the set (SLC raise used to, after a pull)."""
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  for limit in (35 * MPH, 45 * MPH, 70 * MPH):
    assert run(ctl, sm, 25 * MPH, 14 * MPH, limit=limit, n=40) == pytest.approx(14 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_set_with_gas_pedal_does_not_raise_the_set_after_a_latch(model):
  """Default SLC override (Set With Gas Pedal): gas after a latch may speed the car up, but the set stays at 15."""
  ctl, sm = school_zone(model, SLCOverride="1")
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(31 * MPH, abs=1e-3)   # set 30 + 1
  during = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=20)
  after = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=False, n=20)
  assert during == pytest.approx(31 * MPH, abs=1e-3)
  assert after == pytest.approx(31 * MPH, abs=1e-3)
  assert ctl.slc.overridden_speed <= 31 * MPH + 1e-3


@pytest.mark.parametrize("model", list(CPS))
def test_gas_held_while_long_is_not_ours_does_not_raise_the_set(model):
  ctl, sm = school_zone(model, SLCOverride="1")
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  during = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, long_active=False, n=40)
  after = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=False, long_active=True, n=20)
  assert during == pytest.approx(14 * MPH, abs=1e-3)
  assert after == pytest.approx(14 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_max_set_speed_override_returns_to_the_latch(model):
  ctl, sm = school_zone(model, SLCOverride="2")
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "up", 4, limit=25 * MPH) == pytest.approx(35 * MPH, abs=1e-3)   # set 30 + 5
  run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=10)
  assert run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, n=10) == pytest.approx(35 * MPH, abs=1e-3)
  assert ctl.slc.overridden_speed <= 35 * MPH + 1e-3


@pytest.mark.parametrize("model", list(CPS))
def test_experimental_fallback_cannot_raise_the_latch(model):
  """No posted limit + Experimental fallback: the planner may go experimental, but the set stays at the latch."""
  ctl, sm = school_zone(model, SLCFallback="1")
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  out = run(ctl, sm, 25 * MPH, 14 * MPH, limit=0.0, n=20)
  assert out == pytest.approx(14 * MPH, abs=1e-3)
  assert ctl.experimental_mode is True


def test_experimental_and_lead_depart_cruise_accel_does_not_exceed_the_latch():
  """The cruise candidate (and the e2e-boosted one) tracks the latched v_cruise; at the latch it does not accelerate.
  A lead departing is the same cruise candidate returning to that set."""
  from openpilot.selfdrive.controls.lib.longitudinal_planner import get_cruise_accel
  cp = NS(steerRatio=15.0, wheelbase=2.96)
  latch = 14 * MPH
  for e2e in (True, False):
    at = get_cruise_accel(e2e, latch, latch, 0.0, 0.0, cp, DT, -0.3, True)
    assert at <= 0.05
    approaching = get_cruise_accel(e2e, latch, 10 * MPH, 0.0, 0.0, cp, DT, -0.3, True)
    assert approaching > 0.0


def test_csc_recovery_returns_to_the_latch_not_above():
  """CSC may drop the displayed plan set below the latch, then recover to the latch, never above it."""
  from openpilot.selfdrive.controls.lib.ap1_curve_speed import Ap1CurveSpeed
  csc = Ap1CurveSpeed(CPS["AP1_S"], store=FakeStore())
  latch = 14 * MPH
  assert csc._inactive(latch, True) == pytest.approx(latch)
  assert csc.v_cruise_out == pytest.approx(latch)
  csc.controlling = True
  csc.target = 10 * MPH
  csc.v_cruise_out = min(csc.target, latch)
  assert csc.v_cruise_out < latch
  assert csc._inactive(latch, False) == pytest.approx(latch)
  assert csc.v_cruise_out == pytest.approx(latch)


def test_cluster_follow_plan_shows_the_latch_not_a_higher_engage_set():
  """AP1 openpilot long: the IC digit follows the plan set (the latch), not a higher car-layer / DI engage set."""
  plan = NS(vCruise=14 * MPH)
  shown = sc.cluster_set_kph(30 * sc.MS_TO_KPH, plan, True, follow_plan=True)
  assert shown == pytest.approx(14 * MPH * sc.MS_TO_KPH, abs=1e-6)


def test_preap_auto_speed_higher_limit_keeps_the_latch():
  t = onroad_toggles(FakeStore(SpeedLimitController="1", SLCPriority1="Dashboard"), CP_PREAP)
  ctl = sc.Ap1SpeedControl(CP_PREAP, toggles_fn=lambda: t, clock=lambda: 0.0, adopted=True, auto_speed=True)
  sm = Sm()
  engage(ctl, sm, 14 * MPH, 25 * MPH, 30 * MPH)
  latch = 14 * MPH
  run(ctl, sm, latch, 14 * MPH, limit=25 * MPH, up=True, dn=False, spd=16)
  run(ctl, sm, latch, 14 * MPH, limit=25 * MPH)
  assert run(ctl, sm, latch, 14 * MPH, limit=25 * MPH) == pytest.approx(latch, abs=1e-3)
  assert run(ctl, sm, latch, 14 * MPH, limit=55 * MPH, n=40) == pytest.approx(latch, abs=1e-3)


def test_preap_gas_without_a_tap_does_not_raise_the_helper_set():
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.2)], v_ego=14 * MPH)) == [14]
  assert pa.stepped(pa.drive(h, [(0, 0.5)], gas=True, v_ego=36 * MPH)) == [14]


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd,want", [("up", 16, 53), ("up", 4, 55), ("dn", 32, 51), ("dn", 8, 50)],
                         ids=TAP_IDS)
def test_cruising_52_with_slc_set_52_the_first_tap_always_moves_the_set(model, kind, spd, want):
  """52 mph, SLC engaged by a pull at a 47 limit (47 + 5 = 52): the first tap is never empty."""
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 52 * MPH, 47 * MPH, 52 * MPH) == pytest.approx(52 * MPH, abs=1e-3)
  assert tap(ctl, sm, 52 * MPH, 52.0 * MPH, kind, spd, limit=47 * MPH) == pytest.approx(want * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_top_clamp_the_first_up_tap_never_passes_145_kph(model):
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 90 * MPH, 80 * MPH, 90 * MPH)
  assert tap(ctl, sm, 90 * MPH, 90.0 * MPH, "up", 4, limit=80 * MPH) == pytest.approx(145 * KPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_bottom_clamp_the_first_down_tap_locks_travel_and_second_clamps_to_1_mph(model):
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 3 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 3.0 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(3 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 3.0 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(1 * MPH, abs=1e-3)


def test_preap_later_up_tap_after_csc_slowed_the_car_steps_up_from_the_latch():
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH)) == [22]
  assert pa.stepped(pa.drive(h, [(pa.DEEP_UP, 0.1), (0, 0.3)], v_ego=16.3 * MPH)) == [25]


def test_preap_later_down_tap_after_csc_slowed_the_car_steps_from_the_travel_speed():
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH)) == [22]
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=16.3 * MPH)) == [15]


def test_preap_light_up_taps_while_slowing_never_chase_the_set_down():
  h = pa.make(55)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_UP, 0.1), (0, 0.3)], v_ego=30.0 * MPH)) == [56]   # the set 55 + 1
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_UP, 0.1), (0, 0.3)], v_ego=28.2 * MPH)) == [57]


@pytest.mark.parametrize("v_mph,lever,want", [(52.0, pa.DEEP_UP, 55), (50.2, pa.DEEP_UP, 55), (52.0, pa.DEEP_DOWN, 52),
                                              (50.2, pa.DEEP_DOWN, 50), (53.6, pa.DEEP_UP, 55)])
def test_preap_first_deep_tap_snaps_to_a_multiple_of_5(v_mph, lever, want):
  if lever == pa.DEEP_UP:
    want = 65   # the set 60 + 5
  assert pa.stepped(pa.drive(pa.make(60), [(lever, 0.1), (0, 0.3)], v_ego=v_mph * MPH)) == [want]


@pytest.mark.parametrize("v_kph,lever,want", [(83.0, pa.DEEP_UP, 85), (83.0, pa.DEEP_DOWN, 83), (80.2, pa.DEEP_UP, 85)])
def test_preap_metric_first_deep_tap_snaps_to_a_km_h_multiple_of_5(v_kph, lever, want):
  if lever == pa.DEEP_UP:
    want = 105   # the set 100 + 5 km/h
  assert pa.stepped(pa.drive(pa.make(100, metric=True), [(lever, 0.1), (0, 0.3)], metric=True, v_ego=v_kph * KPH)) == [want]


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("v_mph,kind,want", [(50.0, "up", 55), (54.0, "up", 55), (50.0, "dn", 50), (52.0, "dn", 52)])
def test_first_deep_tap_snaps_to_a_multiple_of_5(model, v_mph, kind, want):
  ctl, sm = ctl_for(model)
  set_mph = round(engage(ctl, sm, v_mph * MPH, 55 * MPH, 60 * MPH) / MPH)
  if kind == "up":
    want = (set_mph // 5 + 1) * 5   # next multiple of 5 above the set
  assert tap(ctl, sm, 60 * MPH, v_mph * MPH, kind, 4 if kind == "up" else 8, limit=55 * MPH) == pytest.approx(want * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_metric_first_deep_tap_snaps_to_a_km_h_multiple_of_5(model):
  ctl, sm = ctl_for(model, IsMetric="1")
  set_kph = round(engage(ctl, sm, 100 * KPH, 90 * KPH, 100 * KPH) / KPH)
  assert tap(ctl, sm, 100 * KPH, 83.0 * KPH, "up", 4) == pytest.approx(((set_kph // 5 + 1) * 5) * KPH, abs=1e-3)   # next 5 km/h above the set


@pytest.mark.parametrize("model", list(CPS))
def test_first_down_tap_23_2_mph_locks_exact_23_and_ignores_midpress_deep_upgrade(model):
  """Leaving SLC 30 at 23.2 mph: light (0->32->0) -> 23; deep pass-through (0->32->8->0) -> still 23;
  then subsequent taps from latched 23: light -> 22, deep pass-through (0->32->8->0) -> 22 then 20, next deep -> 15."""
  # 1) Light press (0 -> 32 -> 0) -> 23 mph
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 30 * MPH, 23.2 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(23 * MPH, abs=1e-3)
  # Next light press -> 22 mph
  assert tap(ctl, sm, 30 * MPH, 23.2 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(22 * MPH, abs=1e-3)

  # 2) Deep pass-through (0 -> 32 -> 8 -> 0) -> still 23 mph (mid-press upgrade ignored)
  ctl, sm = school_zone(model)
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH, dn=True, spd=32) == pytest.approx(23 * MPH, abs=1e-3)
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH, dn=True, spd=8) == pytest.approx(23 * MPH, abs=1e-3)
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH) == pytest.approx(23 * MPH, abs=1e-3)
  # Next press: deep pass-through (0 -> 32 -> 8 -> 0) -> 22 on 32, upgrades to 20 on 8
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH, dn=True, spd=32) == pytest.approx(22 * MPH, abs=1e-3)
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH, dn=True, spd=8) == pytest.approx(20 * MPH, abs=1e-3)
  assert run(ctl, sm, 30 * MPH, 23.2 * MPH, limit=25 * MPH) == pytest.approx(20 * MPH, abs=1e-3)
  # Next deep press from 20 -> 15
  assert tap(ctl, sm, 30 * MPH, 20.0 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(15 * MPH, abs=1e-3)


def test_preap_first_down_tap_23_2_mph_locks_exact_23_and_ignores_midpress_deep_upgrade():
  # Light press (0 -> 32 -> 0) -> 23, next light -> 22
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], v_ego=23.2 * MPH)) == [23]
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], v_ego=23.2 * MPH)) == [22]
  # Deep pass-through (0 -> 32 -> 8 -> 0) -> still 23; next deep pass-through -> [22, 20]; next deep -> [15]
  h = pa.make(30)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.08), (pa.DEEP_DOWN, 0.08), (0, 0.2)], v_ego=23.2 * MPH)) == [23]
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.08), (pa.DEEP_DOWN, 0.08), (0, 0.2)], v_ego=23.2 * MPH)) == [22, 20]
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.2)], v_ego=20.0 * MPH)) == [15]


# ---------------- non-multiple-of-5 deep-up snap & later-down travel pull ----------------

@pytest.mark.parametrize("target,travel,deep,metric,want", [
  (36, 36, True, False, 40),
  (36, 32, True, False, 40),
  (40, 32, True, False, 45),
  (36, 36, False, False, 37),
  (36, 41, True, False, 45),     # floor at travel-speed rule (next 5 above 41)
  (36, 41, False, False, 42),    # floor at travel-speed rule (41 + 1)
  (88, 88, True, False, 90),
  (58, 58, True, True, 60),      # metric non-multiple of 5
  (58, 50, True, True, 60),
  (60, 50, True, True, 65),
  (58, 58, False, True, 59),
  (58, 63, True, True, 65),      # metric floor at travel-speed rule
  (144, 144, True, True, 145),   # cruise max cap
])
def test_up_tap_from_target_snaps_deep_to_next_5_mph_and_metric(target, travel, deep, metric, want):
  unit = KPH if metric else MPH
  assert up_tap_from_target_ms(target * unit, travel * unit, deep, metric) == pytest.approx(want * unit, abs=1e-4)


def test_up_tap_from_target_caps_at_cruise_max_mph():
  assert up_tap_from_target_ms(90 * MPH, 90 * MPH, True, False) == pytest.approx(145 * KPH, abs=1e-4)


@pytest.mark.parametrize("travel,direction,deep,metric,want", [
  (36, -1, False, False, 35),
  (36, -1, True, False, 35),
  (35, -1, False, False, 34),
  (35, -1, True, False, 30),
  (23, -1, False, False, 22),
  (23, -1, True, False, 20),
  (3, -1, True, False, 1),       # TIP_MIN clamp
  (1, -1, False, False, 1),      # TIP_MIN clamp
  (0.5, -1, False, False, 0.5),  # crawl below TIP_MIN never rises
  (58, -1, False, True, 57),     # metric
  (58, -1, True, True, 55),
  (55, -1, True, True, 50),
  (3, -1, True, True, 1 * MPH / KPH),  # metric TIP_MIN clamp (1 mph)
])
def test_later_tap_from_travel_restores_down_step_and_tip_min_clamp(travel, direction, deep, metric, want):
  unit = KPH if metric else MPH
  assert later_tap_from_travel_ms(travel * unit, direction, deep, metric) == pytest.approx(want * unit, abs=1e-4)


@pytest.mark.parametrize("model", list(CPS))
def test_ap1_first_deep_up_and_light_upgrade_from_36_snap_to_40(model):
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 36 * MPH, 31 * MPH, 36 * MPH) == pytest.approx(36 * MPH, abs=1e-3)
  assert tap(ctl, sm, 36 * MPH, 36.0 * MPH, "up", 4, limit=31 * MPH) == pytest.approx(40 * MPH, abs=1e-3)

  # Light held into deep detent: 36 -> 37 -> 40
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 36 * MPH, 31 * MPH, 36 * MPH) == pytest.approx(36 * MPH, abs=1e-3)
  assert run(ctl, sm, 36 * MPH, 36.0 * MPH, limit=31 * MPH, up=True, spd=16) == pytest.approx(37 * MPH, abs=1e-3)
  outs = [run(ctl, sm, 36 * MPH, 36.0 * MPH, limit=31 * MPH, up=True, spd=4) for _ in range(15)]
  assert all(o == pytest.approx(40 * MPH, abs=1e-3) for o in outs)


@pytest.mark.parametrize("model", list(CPS))
def test_ap1_metric_first_deep_up_and_light_upgrade_from_non_multiple_of_5(model):
  ctl, sm = ctl_for(model, IsMetric="1")
  # 51 km/h limit + 7 km/h default offset -> 58 km/h target
  target_kph = round(engage(ctl, sm, 58 * KPH, 51 * KPH, 58 * KPH) / KPH)
  assert target_kph % 5 != 0
  want_kph = (target_kph // 5 + 1) * 5
  assert tap(ctl, sm, target_kph * KPH, target_kph * KPH, "up", 4, limit=51 * KPH) == pytest.approx(want_kph * KPH, abs=1e-3)

  ctl, sm = ctl_for(model, IsMetric="1")
  target_kph = round(engage(ctl, sm, 58 * KPH, 51 * KPH, 58 * KPH) / KPH)
  want_kph = (target_kph // 5 + 1) * 5
  assert run(ctl, sm, target_kph * KPH, target_kph * KPH, limit=51 * KPH, up=True, spd=16) == pytest.approx((target_kph + 1) * KPH, abs=1e-3)
  assert run(ctl, sm, target_kph * KPH, target_kph * KPH, limit=51 * KPH, up=True, spd=4) == pytest.approx(want_kph * KPH, abs=1e-3)


def test_preap_first_deep_up_and_light_upgrade_from_36_and_metric_58():
  # mph: 36 deep up -> 40; light held into deep -> 37 -> 40
  assert pa.stepped(pa.drive(pa.make(36), [(pa.DEEP_UP, 0.1), (0, 0.2)], v_ego=36 * MPH)) == [40]
  assert pa.stepped(pa.drive(pa.make(36), [(pa.DEEP_UP, 0.1), (0, 0.2)], v_ego=32 * MPH)) == [40]
  assert pa.stepped(pa.drive(pa.make(36), [(pa.LIGHT_UP, 0.05), (pa.DEEP_UP, 0.3), (0, 0.2)], v_ego=36 * MPH)) == [37, 40]
  # metric: 58 deep up -> 60; light held into deep -> 59 -> 60
  assert pa.stepped(pa.drive(pa.make(58, metric=True), [(pa.DEEP_UP, 0.1), (0, 0.2)], metric=True, v_ego=58 * KPH)) == [60]
  assert pa.stepped(pa.drive(pa.make(58, metric=True), [(pa.LIGHT_UP, 0.05), (pa.DEEP_UP, 0.3), (0, 0.2)], metric=True, v_ego=58 * KPH)) == [59, 60]


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("v_slow,spd,want", [
  (36.3, 32, 35), (36.3, 8, 35), (35.0, 32, 34), (35.0, 8, 30),
  (23.2, 32, 22), (23.2, 8, 20), (3.0, 8, 1),
])
def test_ap1_later_down_tap_pulled_to_travel_steps_down_non_multiples_and_clamps(model, v_slow, spd, want):
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 50 * MPH, 45 * MPH, 50 * MPH)
  assert tap(ctl, sm, 50 * MPH, 45.0 * MPH, "dn", 32) == pytest.approx(45 * MPH, abs=1e-3)
  assert tap(ctl, sm, 50 * MPH, v_slow * MPH, "dn", spd) == pytest.approx(want * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("v_slow,spd,want", [(58.2, 32, 57), (58.2, 8, 55), (55.0, 8, 50)])
def test_ap1_metric_later_down_tap_pulled_to_travel_steps_down(model, v_slow, spd, want):
  ctl, sm = ctl_for(model, IsMetric="1")
  engage(ctl, sm, 80 * KPH, 70 * KPH, 80 * KPH)
  assert tap(ctl, sm, 80 * KPH, 70.0 * KPH, "dn", 32) == pytest.approx(70 * KPH, abs=1e-3)
  assert tap(ctl, sm, 80 * KPH, v_slow * KPH, "dn", spd) == pytest.approx(want * KPH, abs=1e-3)


@pytest.mark.parametrize("v_slow,lever,want", [
  (36.3, pa.LIGHT_DOWN, 35), (36.3, pa.DEEP_DOWN, 35),
  (35.0, pa.LIGHT_DOWN, 34), (35.0, pa.DEEP_DOWN, 30),
  (23.2, pa.LIGHT_DOWN, 22), (23.2, pa.DEEP_DOWN, 20),
])
def test_preap_later_down_tap_pulled_to_travel_mph(v_slow, lever, want):
  h = pa.make(50)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], v_ego=45.0 * MPH)) == [45]
  assert pa.stepped(pa.drive(h, [(lever, 0.1), (0, 0.2)], v_ego=v_slow * MPH)) == [want]


@pytest.mark.parametrize("v_slow,lever,want", [
  (58.2, pa.LIGHT_DOWN, 57), (58.2, pa.DEEP_DOWN, 55), (55.0, pa.DEEP_DOWN, 50),
])
def test_preap_later_down_tap_pulled_to_travel_metric(v_slow, lever, want):
  h = pa.make(80, metric=True)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], metric=True, v_ego=70.0 * KPH)) == [70]
  assert pa.stepped(pa.drive(h, [(lever, 0.1), (0, 0.2)], metric=True, v_ego=v_slow * KPH)) == [want]


# ---------------- first down tap at or above active cruise target ----------------

@pytest.mark.parametrize("model", list(CPS))
def test_ap1_first_down_tap_at_active_target_steps_down_and_upgrades_to_prev_5(model):
  """Cruising at 46.6 mph under a 47 mph SLC target: light-to-deep down pass-through (0->32->8->0)
  must step 47 -> 46 -> 45 instead of latching 47 as a no-op, and a follow-up deep down steps 45 -> 40."""
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 46.6 * MPH, 42 * MPH, 47 * MPH) == pytest.approx(47 * MPH, abs=1e-3)
  assert run(ctl, sm, 47 * MPH, 46.6 * MPH, limit=42 * MPH, dn=True, spd=32) == pytest.approx(46 * MPH, abs=1e-3)
  assert run(ctl, sm, 47 * MPH, 46.6 * MPH, limit=42 * MPH, dn=True, spd=8) == pytest.approx(45 * MPH, abs=1e-3)
  assert run(ctl, sm, 47 * MPH, 46.6 * MPH, limit=42 * MPH) == pytest.approx(45 * MPH, abs=1e-3)
  assert tap(ctl, sm, 47 * MPH, 45.2 * MPH, "dn", 8, limit=42 * MPH) == pytest.approx(40 * MPH, abs=1e-3)

  # Direct deep down at 46.6 mph under 47 mph SLC -> 45 mph immediately
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 46.6 * MPH, 42 * MPH, 47 * MPH) == pytest.approx(47 * MPH, abs=1e-3)
  assert tap(ctl, sm, 47 * MPH, 46.6 * MPH, "dn", 8, limit=42 * MPH) == pytest.approx(45 * MPH, abs=1e-3)

  # Slightly below target (46.4 mph -> rounds to 46 < 47): still locks exact 46 and ignores mid-press deep upgrade
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 46.4 * MPH, 42 * MPH, 47 * MPH) == pytest.approx(47 * MPH, abs=1e-3)
  assert run(ctl, sm, 47 * MPH, 46.4 * MPH, limit=42 * MPH, dn=True, spd=32) == pytest.approx(46 * MPH, abs=1e-3)
  assert run(ctl, sm, 47 * MPH, 46.4 * MPH, limit=42 * MPH, dn=True, spd=8) == pytest.approx(46 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_ap1_first_down_tap_above_active_target_never_raises_set(model):
  """Cruising at 31.6 mph under a 31 mph SLC target: a down tap must step 31 -> 30, never raise 31 -> 32."""
  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 31.6 * MPH, 26 * MPH, 31 * MPH) == pytest.approx(31 * MPH, abs=1e-3)
  assert tap(ctl, sm, 31 * MPH, 31.6 * MPH, "dn", 32, limit=26 * MPH) == pytest.approx(30 * MPH, abs=1e-3)

  ctl, sm = ctl_for(model)
  assert engage(ctl, sm, 31.6 * MPH, 26 * MPH, 31 * MPH) == pytest.approx(31 * MPH, abs=1e-3)
  assert tap(ctl, sm, 31 * MPH, 31.6 * MPH, "dn", 8, limit=26 * MPH) == pytest.approx(30 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_ap1_metric_first_down_tap_at_active_target_steps_down(model):
  ctl, sm = ctl_for(model, IsMetric="1")
  target_kph = round(engage(ctl, sm, 70 * KPH, 60 * KPH, 70 * KPH) / KPH)
  want_deep = target_kph - 5 if target_kph % 5 == 0 else (target_kph // 5) * 5
  assert run(ctl, sm, target_kph * KPH, target_kph * KPH, limit=60 * KPH, dn=True, spd=32) == pytest.approx((target_kph - 1) * KPH, abs=1e-3)
  assert run(ctl, sm, target_kph * KPH, target_kph * KPH, limit=60 * KPH, dn=True, spd=8) == pytest.approx(want_deep * KPH, abs=1e-3)


def test_preap_first_down_tap_at_or_above_active_target_steps_down():
  # 46.6 mph under 47 mph target: light-to-deep pass-through -> 46 then 45; next deep -> 40
  h = pa.make(47)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.08), (pa.DEEP_DOWN, 0.08), (0, 0.2)], v_ego=46.6 * MPH)) == [46, 45]
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.2)], v_ego=45.2 * MPH)) == [40]

  # 31.6 mph under 31 mph target: light down -> 30 (never raises to 32)
  h = pa.make(31)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.2)], v_ego=31.6 * MPH)) == [30]

  # 46.4 mph under 47 mph target: below target, still locks exact 46 and ignores mid-press deep upgrade
  h = pa.make(47)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.08), (pa.DEEP_DOWN, 0.08), (0, 0.2)], v_ego=46.4 * MPH)) == [46]

  # Metric: 70 km/h under 70 km/h target: light-to-deep -> 69 then 65
  h = pa.make(70, metric=True)
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_DOWN, 0.08), (pa.DEEP_DOWN, 0.08), (0, 0.2)], metric=True, v_ego=70.0 * KPH)) == [69, 65]
