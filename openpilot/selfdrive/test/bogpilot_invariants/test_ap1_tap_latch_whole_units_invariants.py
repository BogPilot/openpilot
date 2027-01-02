"""BogPilot safety invariants: AP1 / AP2 stalk down-tap latches are whole display units and never raise the set."""
import pytest

from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla_ap1.slc_raise import Ap1RaiseHoldoff

MPH = CV.MPH_TO_MS
DT = Ap1RaiseHoldoff.DT_DEFAULT
SPEEDS = [(False, 44.4), (False, 44.6), (False, 30.5), (False, 62.49), (True, 71.4), (True, 71.6), (True, 50.5), (True, 99.49)]


def _um(metric):
  return CV.KPH_TO_MS if metric else MPH


def _whole(x):
  return abs(x - round(x)) < 1e-6


def _ap1(set_units, v_units, metric):
  h = Ap1RaiseHoldoff()
  h.round_whole = True
  h.is_metric = metric
  s, v = set_units * _um(metric), v_units * _um(metric)
  h.update(False, False, False, True, s, v, current_set_ms=s, dt=DT)
  h.update(True, False, False, True, s, v, current_set_ms=s, dt=DT)
  h.update(True, False, False, False, s, v, current_set_ms=s, dt=DT)
  return h, s


def _ap1_down(h, s, v_units, metric, deep):
  v = v_units * _um(metric)
  h.update(True, True, False, False, s, v, current_set_ms=s, dt=DT, tip_full=deep)
  h.update(True, False, False, False, s, v, current_set_ms=s, dt=DT)
  return h.tip_ms / _um(metric)


@pytest.mark.parametrize("metric,v", SPEEDS)
@pytest.mark.parametrize("deep", [False, True])
def test_ap1_down_tap_latch_is_whole_and_below_the_set(metric, v, deep):
  set_units = int(v + 0.5) + 10
  h, s = _ap1(set_units, v, metric)
  got = _ap1_down(h, s, v, metric, deep)
  assert _whole(got)
  assert got < set_units
  assert got <= int(v + 0.5) + 1e-9


@pytest.mark.parametrize("metric,v", SPEEDS)
def test_ap1_down_tap_at_or_above_target_steps_down(metric, v):
  set_units = int(v)   # travel at or above the set
  h, s = _ap1(set_units, v, metric)
  assert _ap1_down(h, s, v, metric, False) < set_units
