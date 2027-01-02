"""BogPilot safety invariants: Pre-AP stalk down-tap latches are whole display units and never raise the set."""
import pytest

from opendbc.car.common.conversions import Conversions as CV
from openpilot.selfdrive.car.cruise import VCruiseHelper

MPH = CV.MPH_TO_MS
LIGHT_DOWN, DEEP_DOWN = 32, 8
SPEEDS = [(False, 44.4), (False, 44.6), (False, 30.5), (False, 62.49), (True, 71.4), (True, 71.6), (True, 50.5), (True, 99.49)]


class NS:
  def __init__(self, **kw):
    self.__dict__.update(kw)


def _uk(metric):
  return 1.0 if metric else CV.MPH_TO_KPH


def _um(metric):
  return CV.KPH_TO_MS if metric else MPH


def _whole(x):
  return abs(x - round(x)) < 1e-6


def _preap(set_units, metric):
  h = VCruiseHelper(NS(pcmCruise=False, carFingerprint="TESLA_PREAP_MODELS"))
  h.v_cruise_kph = set_units * _uk(metric)
  return h


def _preap_tap(h, lever, v_units, metric):
  cs = lambda lever: NS(cruiseState=NS(available=True, standstill=False, speed=0.0, speedCluster=0.0),
                        bogpilot=NS(spdCtrlLvr=lever), buttonEvents=[], gasPressed=False, vEgo=v_units * _um(metric))
  for lv in (lever, 0):
    for _ in range(8):
      h.update_v_cruise(cs(lv), True, metric)
  return h.v_cruise_kph / _uk(metric)


@pytest.mark.parametrize("metric,v", SPEEDS)
@pytest.mark.parametrize("lever", [LIGHT_DOWN, DEEP_DOWN])
def test_preap_down_tap_latch_is_whole_and_below_the_set(metric, v, lever):
  set_units = int(v + 0.5) + 10
  h = _preap(set_units, metric)
  got = _preap_tap(h, lever, v, metric)
  assert _whole(got)
  assert _whole(h.v_cruise_cluster_kph / _uk(metric))
  assert got < set_units
  assert got <= int(v + 0.5) + 1e-9


@pytest.mark.parametrize("metric,v", SPEEDS)
def test_preap_down_tap_at_or_above_target_steps_down(metric, v):
  set_units = int(v)   # travel at or above the set
  h = _preap(set_units, metric)
  assert _preap_tap(h, LIGHT_DOWN, v, metric) < set_units
