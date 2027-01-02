"""Tap latches land on a whole display unit, stored exactly (Pre-AP detent path and AP1 / AP2 holdoff path).

A tap that latches the current travel speed rounds it to the nearest whole mph (imperial) or km/h (metric), and the stored
set is that whole value converted once, with no 0.1 kph rounding left over. A down tap never raises the set."""
import pytest

from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla_ap1.slc_raise import Ap1RaiseHoldoff
from openpilot.selfdrive.car.cruise import VCruiseHelper

MPH = CV.MPH_TO_MS
LIGHT_UP, LIGHT_DOWN, DEEP_UP, DEEP_DOWN = 16, 32, 4, 8


class NS:
  def __init__(self, **kw):
    self.__dict__.update(kw)


def unit_kph(metric):
  return 1.0 if metric else CV.MPH_TO_KPH


def unit_ms(metric):
  return CV.KPH_TO_MS if metric else MPH


def whole(x):
  return abs(x - round(x)) < 1e-6


# ---------- Pre-AP (VCruiseHelper detent path) ----------

def preap(set_units, metric):
  h = VCruiseHelper(NS(pcmCruise=False, carFingerprint="TESLA_PREAP_MODELS"))
  h.v_cruise_kph = set_units * unit_kph(metric)
  return h


def preap_cs(lever, v_ego, gas=False):
  return NS(cruiseState=NS(available=True, standstill=False, speed=0.0, speedCluster=0.0), bogpilot=NS(spdCtrlLvr=lever),
            buttonEvents=[], gasPressed=gas, vEgo=v_ego)


def preap_tap(h, lever, v_units, metric, gas=False):
  v = v_units * unit_ms(metric)
  for _ in range(8):
    h.update_v_cruise(preap_cs(lever, v, gas), True, metric)
  for _ in range(8):
    h.update_v_cruise(preap_cs(0, v, gas), True, metric)
  return h.v_cruise_kph


def preap_units(h, metric):
  return h.v_cruise_kph / unit_kph(metric)


CASES = [(False, 44.4, 44), (False, 44.6, 45), (True, 71.4, 71), (True, 71.6, 72)]


@pytest.mark.parametrize("metric,v,want", CASES)
@pytest.mark.parametrize("lever", [LIGHT_DOWN, DEEP_DOWN])
def test_preap_first_down_tap_locks_nearest_whole_travel_speed(metric, v, want, lever):
  h = preap(want + 15, metric)
  preap_tap(h, lever, v, metric)
  got = preap_units(h, metric)
  assert got == pytest.approx(want, abs=1e-9)
  assert whole(got)
  assert whole(h.v_cruise_cluster_kph / unit_kph(metric))   # the IC / pill value is whole too
  assert h.v_cruise_cluster_kph == h.v_cruise_kph


@pytest.mark.parametrize("metric,v,want", CASES)
@pytest.mark.parametrize("lever", [LIGHT_DOWN, DEEP_DOWN])
def test_preap_tap_with_accelerator_keeps_nearest_whole_travel_speed(metric, v, want, lever):
  h = preap(want + 15, metric)
  preap_tap(h, lever, v, metric, gas=True)
  assert preap_units(h, metric) == pytest.approx(want, abs=1e-9)


@pytest.mark.parametrize("metric,v,want", CASES)
def test_preap_later_down_tap_after_slowing_steps_from_nearest_whole_travel(metric, v, want):
  # First down tap at a higher speed latches it; the car is then slowed (CSC or a lead) to v.
  h = preap(want + 15, metric)
  first = preap_units(h, metric)
  preap_tap(h, LIGHT_DOWN, want + 10, metric)
  latched = preap_units(h, metric)
  assert latched < first
  preap_tap(h, LIGHT_DOWN, v, metric)
  got = preap_units(h, metric)
  assert got == pytest.approx(want - 1, abs=1e-9)
  preap_tap(h, DEEP_DOWN, v, metric)
  got = preap_units(h, metric)
  assert whole(got) and got < want - 1


@pytest.mark.parametrize("metric", [False, True])
@pytest.mark.parametrize("lever", [LIGHT_DOWN, DEEP_DOWN])
@pytest.mark.parametrize("set_units,v", [(45, 44.6), (45, 45.4), (44, 44.4), (45, 45.0), (45, 44.5)])
def test_preap_down_tap_never_raises_or_noops(metric, lever, set_units, v):
  h = preap(set_units, metric)
  preap_tap(h, lever, v, metric)
  assert preap_units(h, metric) < set_units - 1e-9


@pytest.mark.parametrize("metric,v", [(False, 44.4), (False, 44.6), (True, 71.4), (True, 71.6)])
def test_preap_capture_and_first_pull_store_whole_units(metric, v):
  for make in ("capture", "pull"):
    h = VCruiseHelper(NS(pcmCruise=False, carFingerprint="TESLA_PREAP_MODELS"))
    if make == "capture":
      h.capture_preap_full(v * unit_ms(metric), 0.0, is_metric=metric)
    else:
      h.initialize_v_cruise(preap_cs(0, v * unit_ms(metric)), False, 0.0, preap_from_stop_kph=24.14, is_metric=metric)
    assert whole(preap_units(h, metric))
    assert whole(h.v_cruise_cluster_kph / unit_kph(metric))


