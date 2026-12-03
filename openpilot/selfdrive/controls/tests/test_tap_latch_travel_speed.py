"""Stalk tap rule for every legacy Tesla: a tap up or down, light or deep, latches the CURRENT travel speed at once.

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
from opendbc.car.tesla_ap1.slc_raise import Ap1RaiseHoldoff, tap_travel_latch_ms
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


# ---------------- AP1 Model S / Model X openpilot long ----------------

@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_slc_30_traveling_14_any_tap_gives_14(model, kind, spd):
  """School zone / neighbourhood: SLC set 30, car at 14. Light or deep, up or down: 14 (was 29 / 25 / 31 / 35)."""
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, kind, spd, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  assert run(ctl, sm, 25 * MPH, 14 * MPH, limit=25 * MPH, n=60) == pytest.approx(14 * MPH, abs=1e-3)
  assert ctl.holdoff.engage_kind == "tap"


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("slc", [True, False], ids=["slc_on", "slc_off"])
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_tap_latches_travel_speed_slc_on_and_off(model, slc, kind, spd):
  ctl, sm = ctl_for(model, slc)
  assert engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH) > 59 * MPH
  assert tap(ctl, sm, 60 * MPH, 46.3 * MPH, kind, spd) == pytest.approx(46 * MPH, abs=1e-3)
  assert run(ctl, sm, 60 * MPH, 46.3 * MPH, n=40) == pytest.approx(46 * MPH, abs=1e-3)   # holds; never back to 62 / 60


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
def test_tap_up_latches_travel_speed_not_a_step(model):
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 18.4 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(18 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_repeat_taps_step_down_from_the_latch(model):
  """Later taps use the standard steps from the tap latch: 14 -> light down 13 -> deep down 10 (previous 5).
  A later light up steps from 10 to 11, not back to the travel speed 17."""
  ctl, sm = school_zone(model)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "dn", 32, limit=25 * MPH) == pytest.approx(13 * MPH, abs=1e-3)   # quick 2nd: 13
  assert tap(ctl, sm, 25 * MPH, 12.2 * MPH, "dn", 8, limit=25 * MPH) == pytest.approx(10 * MPH, abs=1e-3)
  assert tap(ctl, sm, 25 * MPH, 16.8 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(11 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("slc", [True, False], ids=["slc_on", "slc_off"])
def test_repeated_deep_down_taps_slow_the_car(model, slc):
  """Set 30, car at 22: three deep down taps used to stay 22, 22, 22 and the car never slowed.
  Now 22 -> 20 -> 15. With the car at 24.8, five deep down taps give 25, 20, 15, 10, 5."""
  ctl, sm = ctl_for(model, slc)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8, limit=25 * MPH) for _ in range(3)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (22, 20, 15)]
  assert run(ctl, sm, 30 * MPH, 22.0 * MPH, limit=25 * MPH, n=40) == pytest.approx(15 * MPH, abs=1e-3)
  ctl, sm = ctl_for(model, slc)
  engage(ctl, sm, 24.8 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 24.8 * MPH, "dn", 8, limit=25 * MPH) for _ in range(5)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (25, 20, 15, 10, 5)]


@pytest.mark.parametrize("model", list(CPS))
def test_later_down_tap_latches_travel_when_csc_slowed_the_car(model):
  """Latch 22, CSC has slowed the car to 16.3: a later deep down tap latches the travel speed 16, not the previous 5 (20)."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "dn", 8) == pytest.approx(16 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_later_up_taps_keep_stepping_above_travel(model):
  """After the first tap latches 22, later deep up taps step 25, 30, 35 while the car stays at 22.
  They used to fall back to 22 on every other up tap."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  got = [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8) ]
  got += [tap(ctl, sm, 30 * MPH, 22.0 * MPH, "up", 4) for _ in range(3)]
  assert got == [pytest.approx(x * MPH, abs=1e-3) for x in (22, 25, 30, 35)]


@pytest.mark.parametrize("model", list(CPS))
def test_later_up_after_csc_sync_then_keeps_stepping(model):
  """Latch 22, CSC slowed the car to 16: a later up sets 16. The next deep up taps are normal steps, 20 then 25."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 22 * MPH, 25 * MPH, 30 * MPH)
  assert tap(ctl, sm, 30 * MPH, 22.0 * MPH, "dn", 8) == pytest.approx(22 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.3 * MPH, "up", 4) == pytest.approx(16 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.0 * MPH, "up", 4) == pytest.approx(20 * MPH, abs=1e-3)
  assert tap(ctl, sm, 30 * MPH, 16.0 * MPH, "up", 4) == pytest.approx(25 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("kind,spd", TAPS, ids=TAP_IDS)
def test_held_lever_never_steps_from_the_latch(model, kind, spd):
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH)
  outs = [run(ctl, sm, 60 * MPH, 50.2 * MPH, up=kind == "up", dn=kind == "dn", spd=spd) for _ in range(int(1.5 / DT))]
  assert all(o == pytest.approx(50 * MPH, abs=1e-3) for o in outs)


@pytest.mark.parametrize("model", list(CPS))
def test_light_then_deep_keeps_the_latch(model):
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 60 * MPH, 55 * MPH, 60 * MPH)
  run(ctl, sm, 60 * MPH, 50.2 * MPH, dn=True, spd=32)
  outs = [run(ctl, sm, 60 * MPH, 50.2 * MPH, dn=True, spd=8) for _ in range(int(1.0 / DT))]
  assert all(o == pytest.approx(50 * MPH, abs=1e-3) for o in outs)


@pytest.mark.parametrize("v_kph,want", [(73.6, 74), (73.4, 73), (73.5, 74)])
def test_metric_latch_is_whole_kph(v_kph, want):
  ctl, sm = ctl_for("AP1_S", IsMetric="1")
  engage(ctl, sm, 100 * KPH, 90 * KPH, 100 * KPH)
  assert tap(ctl, sm, 100 * KPH, v_kph * KPH, "up", 16) == pytest.approx(want * KPH, abs=1e-3)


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
  """Latch 22, then the driver pushes to 36 and taps again: the later tap keeps the pressed speed 36, never a standard
  step from the latch (23 / 25 / 21 / 20) that would drop the set below the speed the driver is holding."""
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
  # down tap during the stop: the set is the travel speed, the stop still wins (lower target)
  set_ms = tap(ctl, sm, 25 * MPH, 12.3 * MPH, "dn", 32, limit=25 * MPH)
  assert set_ms == pytest.approx(12 * MPH, abs=1e-3)
  res = fs.update(enabled=True, option=True, stop_light_detected=True, model_stopped=True, gas_pressed=False,
                  accel_pressed=False, standstill=False, model_length=30.0, v_ego=12.3 * MPH, v_cruise=set_ms,
                  planner_time=10.0, dt=DT)
  assert res.forcing_stop and res.target < set_ms
  # later up tap: cancels the stop (accelPressed) and, because the car is already slower than the tap latch,
  # latches the current travel speed 10 rather than stepping the latch up to 13
  set_ms = run(ctl, sm, 25 * MPH, 9.6 * MPH, up=True, spd=16, limit=25 * MPH)
  res = fs.update(enabled=True, option=True, stop_light_detected=True, model_stopped=True, gas_pressed=False,
                  accel_pressed=True, standstill=False, model_length=20.0, v_ego=9.6 * MPH, v_cruise=set_ms,
                  planner_time=10.0, dt=DT)
  assert set_ms == pytest.approx(10 * MPH, abs=1e-3)
  assert not res.forcing_stop and res.target == pytest.approx(set_ms)
  assert run(ctl, sm, 25 * MPH, 9.6 * MPH, limit=25 * MPH, n=20) == pytest.approx(10 * MPH, abs=1e-3)


def test_force_decel_wins_after_the_stalk_set():
  """forceDecel (driver monitoring no response / soft disable) zeroes the target AFTER the SLC / tap set is applied."""
  src = (ROOT / "openpilot/selfdrive/controls/lib/longitudinal_planner.py").read_text()
  upd = src.index("v_cruise = self.speed_control.update(")
  again = src.index("if sm[\"controlsState\"].forceDecel:", upd)
  assert src.index("v_cruise = 0.0", again) < src.index("personality = sm['selfdriveState'].personality", upd)


# ---------------- Pre-AP with pedal (VCruiseHelper, 100 Hz) ----------------

@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_tap_latches_travel_speed(lever):
  assert pa.stepped(pa.drive(pa.make(50), [(lever, 0.10), (0, 0.5)], v_ego=46.3 * MPH)) == [46]


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_set_30_traveling_14_gives_14(lever):
  assert pa.stepped(pa.drive(pa.make(30), [(lever, 0.10), (0, 0.5)], v_ego=14 * MPH)) == [14]


@pytest.mark.parametrize("lever", [pa.LIGHT_UP, pa.LIGHT_DOWN, pa.DEEP_UP, pa.DEEP_DOWN])
def test_preap_held_lever_never_steps(lever):
  assert pa.stepped(pa.drive(pa.make(60), [(lever, 1.5), (0, 0.3)], v_ego=50.2 * MPH)) == [50]


def test_preap_light_then_deep_keeps_latch():
  assert pa.stepped(pa.drive(pa.make(60), [(pa.LIGHT_DOWN, 0.05), (pa.DEEP_DOWN, 1.0), (0, 0.2)], v_ego=50.2 * MPH)) == [50]


def test_preap_repeat_taps_step_down_from_the_latch():
  h = pa.make(30)
  pa.drive(h, [(pa.LIGHT_DOWN, 0.1), (0, 0.3)], v_ego=14 * MPH)
  assert pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=12.2 * MPH)) == [10]
  assert pa.stepped(pa.drive(h, [(pa.LIGHT_UP, 0.1), (0, 0.3)], v_ego=16.8 * MPH)) == [11]


def test_preap_repeated_deep_down_taps_slow_the_car():
  h = pa.make(30)
  got = []
  for _ in range(3):
    got += pa.stepped(pa.drive(h, [(pa.DEEP_DOWN, 0.1), (0, 0.3)], v_ego=22.0 * MPH))
  assert got == [22, 20, 15]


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
  """The holdoff itself (no planner): engaged at SLC 30, moving 14, deep down -> 14 (was prev-5 = 25)."""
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
  """Default SLC override (Set With Gas Pedal): gas after a latch may speed the car up, but the set stays at 14."""
  ctl, sm = school_zone(model, SLCOverride="1")
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "up", 16, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  during = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=20)
  after = run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=False, n=20)
  assert during == pytest.approx(14 * MPH, abs=1e-3)
  assert after == pytest.approx(14 * MPH, abs=1e-3)
  assert ctl.slc.overridden_speed <= 14 * MPH + 1e-3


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
  assert tap(ctl, sm, 25 * MPH, 14 * MPH, "up", 4, limit=25 * MPH) == pytest.approx(14 * MPH, abs=1e-3)
  run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, gas=True, n=10)
  assert run(ctl, sm, 25 * MPH, 36 * MPH, limit=25 * MPH, n=10) == pytest.approx(14 * MPH, abs=1e-3)
  assert ctl.slc.overridden_speed <= 14 * MPH + 1e-3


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
