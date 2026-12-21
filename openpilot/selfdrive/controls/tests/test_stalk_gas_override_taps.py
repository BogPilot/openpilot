"""Stalk taps with the accelerator pressed (AP1 Model S / X openpilot long), and the set flash over a curve speed.

- Taps keep working for the whole accelerator override (no 1.0 s cut-off) and the driver's set is never wiped.
- An up tap with the gas pressed never lowers the set: max(set, whole-mph speed), the set follows the speed up while the
  gas stays down and is the whole-mph speed at the gas release (not the speed at the tap). Down taps keep the pressed speed.
- Every tap while engaged shows the stored set for SET_FLASH_S, also while Curve Speed Control is holding the car below it;
  a later up tap keeps stepping the stored set (+1 / +5).
"""
import pytest

from openpilot.selfdrive.controls.lib import phase3_speed_control as sc
from openpilot.selfdrive.controls.tests.test_tap_latch_travel_speed import CPS, ctl_for, engage, tap
from openpilot.selfdrive.controls.tests.test_phase3_speed_control import run

MPH = sc.MPH_TO_MS
LIM = 55 * MPH
GAS_TICKS = {"0.3s": 6, "1.5s": 30, "25s": 500}


def highway(model):
  """Pull engage on a 55 road at 58 mph (set 62), then deep up taps to a stored set of 75 (67, 70, 75)."""
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 58 * MPH, LIM, 62 * MPH)
  run(ctl, sm, 62 * MPH, 58 * MPH, limit=LIM, n=10)
  for want in (67, 70, 75):
    assert tap(ctl, sm, 62 * MPH, 58.4 * MPH, "up", 4, limit=LIM) == pytest.approx(want * MPH, abs=1e-3)
  return ctl, sm


def gas(ctl, sm, v, ticks, **kw):
  """Accelerator held for ticks: longActive drops at once (stock override), so past 1.0 s it is a long gas override."""
  return run(ctl, sm, 62 * MPH, v, limit=LIM, gas=True, long_active=False, n=ticks, **kw)


def release(ctl, sm, v, n=40):
  run(ctl, sm, 62 * MPH, v, limit=LIM, long_active=False)   # release tick, longActive not seen yet
  return run(ctl, sm, 62 * MPH, v, limit=LIM, n=n)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("held", list(GAS_TICKS))
@pytest.mark.parametrize("spd", [16, 4], ids=["light", "deep"])
def test_up_tap_with_gas_never_lowers_the_stored_set(model, held, spd):
  # Set 75, gas pressed at 58.5 mph, deep up tap: the set stays 75 (it used to drop to 58), for any gas time.
  ctl, sm = highway(model)
  gas(ctl, sm, 58.5 * MPH, GAS_TICKS[held])
  out = tap(ctl, sm, 62 * MPH, 58.5 * MPH, "up", spd, limit=LIM, gas=True, long_active=False)
  assert out == pytest.approx(75 * MPH, abs=1e-3)
  assert gas(ctl, sm, 60.0 * MPH, 5) == pytest.approx(75 * MPH, abs=1e-3)
  assert release(ctl, sm, 61.0 * MPH) == pytest.approx(75 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("held", list(GAS_TICKS))
@pytest.mark.parametrize("spd", [16, 4], ids=["light", "deep"])
def test_release_above_the_tap_speed_takes_the_release_speed(model, held, spd):
  # Pull engage (62 = 55 + 7), gas to 68, up tap, keep accelerating to 72 and lift off: the set is 72, not 68 or 62.
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 58 * MPH, LIM, 62 * MPH)
  run(ctl, sm, 62 * MPH, 60 * MPH, limit=LIM, n=10)
  gas(ctl, sm, 68.2 * MPH, GAS_TICKS[held])
  assert tap(ctl, sm, 62 * MPH, 68.2 * MPH, "up", spd, limit=LIM, gas=True, long_active=False) == pytest.approx(68 * MPH, abs=1e-3)
  for v in (69.0, 70.1, 71.2, 72.0):
    assert gas(ctl, sm, v * MPH, 4) == pytest.approx(round(v) * MPH, abs=1e-3)   # follows the speed up
  assert gas(ctl, sm, 71.0 * MPH, 4) == pytest.approx(72 * MPH, abs=1e-3)       # never follows it down
  assert release(ctl, sm, 72.4 * MPH) == pytest.approx(72 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_long_gas_keeps_the_set_and_every_tap(model):
  # Gas held 22-28 s, five up taps at 68-69 mph were dropped and the set sat at 62. Now each one counts.
  ctl, sm = highway(model)
  assert gas(ctl, sm, 66.0 * MPH, 60) == pytest.approx(75 * MPH, abs=1e-3)      # never wiped to 62 (55 + 7)
  ctl2, sm2 = ctl_for(model)
  engage(ctl2, sm2, 58 * MPH, LIM, 62 * MPH)
  run(ctl2, sm2, 62 * MPH, 60 * MPH, limit=LIM, n=10)
  gas(ctl2, sm2, 69.1 * MPH, GAS_TICKS["25s"])
  outs = [tap(ctl2, sm2, 62 * MPH, v * MPH, "up", 4, limit=LIM, gas=True, long_active=False) for v in (69.1, 69.0, 68.4, 67.9, 68.1)]
  assert outs[0] == pytest.approx(69 * MPH, abs=1e-3)
  assert all(o == pytest.approx(69 * MPH, abs=1e-3) for o in outs)
  assert release(ctl2, sm2, 70.6 * MPH) == pytest.approx(71 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("held", list(GAS_TICKS))
@pytest.mark.parametrize("spd", [32, 8], ids=["light", "deep"])
def test_down_tap_with_gas_keeps_the_pressed_speed(model, held, spd):
  ctl, sm = highway(model)
  gas(ctl, sm, 66.3 * MPH, GAS_TICKS[held])
  assert tap(ctl, sm, 62 * MPH, 66.3 * MPH, "dn", spd, limit=LIM, gas=True, long_active=False) == pytest.approx(66 * MPH, abs=1e-3)
  gas(ctl, sm, 70.0 * MPH, 10)
  assert release(ctl, sm, 70.0 * MPH) == pytest.approx(66 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
def test_a_pull_with_the_gas_held_still_rearms_slc(model):
  ctl, sm = highway(model)
  gas(ctl, sm, 68.0 * MPH, 40)
  run(ctl, sm, 62 * MPH, 68.0 * MPH, limit=LIM, gas=True, long_active=False, rwd=True)
  out = gas(ctl, sm, 68.0 * MPH, 5)
  assert out == pytest.approx(62 * MPH, abs=1e-3)


@pytest.mark.parametrize("model", list(CPS))
@pytest.mark.parametrize("held", list(GAS_TICKS))
def test_set_flash_on_every_tap_also_with_gas(model, held):
  ctl, sm = highway(model)
  run(ctl, sm, 62 * MPH, 58 * MPH, limit=LIM, n=60)
  assert not ctl.set_flash
  gas(ctl, sm, 60.0 * MPH, GAS_TICKS[held])
  tap(ctl, sm, 62 * MPH, 60.0 * MPH, "up", 16, limit=LIM, gas=True, long_active=False)
  assert ctl.set_flash
  release(ctl, sm, 60.0 * MPH, n=int(sc.SET_FLASH_S / sc.DT_MDL) + 2)
  assert not ctl.set_flash


@pytest.mark.parametrize("model", list(CPS))
def test_later_up_tap_under_csc_steps_the_stored_set_and_flashes_it(model):
  # CSC holding 55.8 mph, stored set 70 (deep up taps from the pull set 62: 67, 70): a deep up tap steps it to 75 (it keeps
  # stepping) and the set digit shows 75 for SET_FLASH_S instead of the curve speed.
  ctl, sm = ctl_for(model)
  engage(ctl, sm, 58 * MPH, LIM, 62 * MPH)
  for want in (67, 70):
    tap(ctl, sm, 62 * MPH, 58.4 * MPH, "up", 4, limit=LIM)
  run(ctl, sm, 62 * MPH, 55.8 * MPH, limit=LIM, n=60)
  assert not ctl.set_flash
  assert tap(ctl, sm, 62 * MPH, 55.8 * MPH, "up", 4, limit=LIM) == pytest.approx(75 * MPH, abs=1e-3)
  assert ctl.set_flash
  assert tap(ctl, sm, 62 * MPH, 55.8 * MPH, "up", 16, limit=LIM) == pytest.approx(76 * MPH, abs=1e-3)


def test_curve_speed_shows_the_stored_set_during_the_flash():
  from pathlib import Path
  root = Path(__file__).resolve().parents[4]
  csc = (root / "openpilot/selfdrive/controls/lib/ap1_curve_speed.py").read_text()
  lp = (root / "openpilot/selfdrive/controls/lib/longitudinal_planner.py").read_text()
  assert 'v_cruise if bool(getattr(self, "show_set", False)) else min(self.target, v_cruise)' in csc
  assert lp.index("self.curve_speed.show_set = ") < lp.index("self.curve_speed.update(")
  assert lp.index("self.speed_control.update(") < lp.index("self.curve_speed.show_set = ")


class _Plan:
  def __init__(self, v):
    self.vCruise = v


def test_max_box_stays_unset_when_cruise_off_and_unset():
  # no speed limit: the plan publishes the 145 km/h (90 mph) ceiling; the MAX box must stay "-" (255)
  assert sc.cluster_set_kph(255.0, _Plan(145.0 / 3.6), True, v_ego_ms=10.0, follow_plan=True, cruise_unset=True) == 255.0
  assert sc.cluster_set_kph(255.0, _Plan(145.0 / 3.6), True, v_ego_ms=10.0, follow_plan=True) == pytest.approx(145.0)


def test_max_box_normal_when_engaged_or_a_limit_is_active():
  assert sc.cluster_set_kph(100.0, _Plan(62 * MPH), True, v_ego_ms=25.0, follow_plan=True) == pytest.approx(62 * MPH * 3.6)


def test_card_passes_cruise_unset():
  from pathlib import Path
  src = (Path(__file__).resolve().parents[4] / "openpilot/selfdrive/car/card.py").read_text()
  assert "cruise_unset=bool(not CS.cruiseState.enabled and CS.vCruise >= 254.5)" in src
