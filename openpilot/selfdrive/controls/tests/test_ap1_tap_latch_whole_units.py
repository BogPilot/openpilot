"""AP1 / AP2 stalk tap latches land on a whole display unit, stored exactly.

AP1 Model S / Model X and AP2 S/X with openpilot longitudinal share Ap1RaiseHoldoff. A tap that latches the current travel
speed rounds it to the nearest whole mph (imperial) or km/h (metric). A down tap never raises the set."""
import pytest

from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla_ap1.slc_raise import Ap1RaiseHoldoff

MPH = CV.MPH_TO_MS
DT = Ap1RaiseHoldoff.DT_DEFAULT
CASES = [(False, 44.4, 44), (False, 44.6, 45), (True, 71.4, 71), (True, 71.6, 72)]


def unit_kph(metric):
  return 1.0 if metric else CV.MPH_TO_KPH


def unit_ms(metric):
  return CV.KPH_TO_MS if metric else MPH


def whole(x):
  return abs(x - round(x)) < 1e-6


def ap1_pull_engaged(set_units, v_units, metric):
  h = Ap1RaiseHoldoff()
  h.round_whole = True
  h.is_metric = metric
  k = unit_ms(metric)
  s, v = set_units * k, v_units * k
  h.update(False, False, False, True, s, v, current_set_ms=s, dt=DT)
  h.update(True, False, False, True, s, v, current_set_ms=s, dt=DT)
  h.update(True, False, False, False, s, v, current_set_ms=s, dt=DT)
  return h, s


def ap1_tap(h, s, v_units, metric, dn=False, up=False, deep=False, gas=False):
  v = v_units * unit_ms(metric)
  h.update(True, dn, up, False, s, v, current_set_ms=s, dt=DT, tip_full=deep, gas_pressed=gas)
  h.update(True, False, False, False, s, v, current_set_ms=s, dt=DT, gas_pressed=gas)
  return h.tip_ms / unit_ms(metric)


@pytest.mark.parametrize("metric,v,want", CASES)
@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize("gas", [False, True])
def test_ap1_first_down_tap_locks_nearest_whole_travel_speed(metric, v, want, deep, gas):
  h, s = ap1_pull_engaged(want + 15, v, metric)
  got = ap1_tap(h, s, v, metric, dn=True, deep=deep, gas=gas)
  assert got == pytest.approx(want, abs=1e-9)
  assert whole(got)
  assert whole(h.tip_ms * CV.MS_TO_KPH / unit_kph(metric))   # IC / pill value whole


@pytest.mark.parametrize("metric,v,want", CASES)
def test_ap1_later_down_tap_after_slowing_steps_from_nearest_whole_travel(metric, v, want):
  h, s = ap1_pull_engaged(want + 15, want + 10, metric)
  ap1_tap(h, s, want + 10, metric, dn=True)
  got = ap1_tap(h, s, v, metric, dn=True)
  assert got == pytest.approx(want - 1, abs=1e-9)
  got = ap1_tap(h, s, v, metric, dn=True, deep=True)
  assert whole(got) and got < want - 1


@pytest.mark.parametrize("metric", [False, True])
@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize("set_units,v", [(45, 44.6), (45, 45.4), (44, 44.4), (45, 45.0), (45, 44.5)])
def test_ap1_down_tap_never_raises_or_noops(metric, deep, set_units, v):
  h, s = ap1_pull_engaged(set_units, v, metric)
  got = ap1_tap(h, s, v, metric, dn=True, deep=deep)
  assert got < set_units - 1e-9
