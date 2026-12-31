"""Stalk down-tap rules invariants for AP1/AP2 (slc_raise.py) and Pre-AP (cruise.py)."""
from __future__ import annotations

import pytest

from openpilot.common.constants import CV
from opendbc.car.tesla_ap1.slc_raise import (
  later_tap_from_travel_ms,
  prev_5_ms,
  round_latch_ms,
  step_1_ms,
  tap_travel_latch_ms,
)


def _mph(v_ms: float) -> float:
  return v_ms / CV.MPH_TO_MS


def test_stalk_first_down_tap_leaving_slc_below_target_locks_rounded_travel():
  """When rounded travel speed < rounded SLC target, first down tap locks exact
  rounded travel speed."""
  target_ms = 47.0 * CV.MPH_TO_MS
  travel_ms = 42.4 * CV.MPH_TO_MS
  latched = tap_travel_latch_ms(travel_ms, is_metric=False)
  assert latched is not None
  assert _mph(latched) == pytest.approx(42.0, abs=0.05)
  assert latched < target_ms


def test_stalk_first_down_tap_leaving_slc_at_or_above_target_steps_down():
  """When rounded travel speed >= rounded SLC target (e.g. 46.6 mph under 47 mph SLC),
  first down tap steps down from target: -1 light, previous multiple of 5 deep."""
  target_ms = 47.0 * CV.MPH_TO_MS
  travel_ms = 46.6 * CV.MPH_TO_MS
  # Rounded travel is 47 mph == rounded target (47 mph), so must step down from target
  assert _mph(round_latch_ms(travel_ms, is_metric=False)) >= _mph(round_latch_ms(target_ms, is_metric=False)) - 1e-6

  light_ms = step_1_ms(target_ms, -1, round_whole=True, is_metric=False)
  deep_ms = prev_5_ms(target_ms, round_whole=True, is_metric=False)
  assert _mph(light_ms) == pytest.approx(46.0, abs=0.05)
  assert _mph(deep_ms) == pytest.approx(45.0, abs=0.05)


def test_stalk_down_tap_never_noops_and_never_raises_set_speed():
  """Across target/travel pairs in mph and km/h, a down tap leaving SLC must NEVER
  no-op and NEVER raise the set speed."""
  for is_metric in (False, True):
    unit = CV.KPH_TO_MS if is_metric else CV.MPH_TO_MS
    for target_u in (30, 31, 35, 45, 47, 50, 65):
      target_ms = target_u * unit
      for travel_u in (target_u - 5.2, target_u - 0.6, target_u - 0.3, target_u, target_u + 0.6, target_u + 4.0):
        travel_ms = travel_u * unit
        r_travel = round_latch_ms(travel_ms, is_metric=is_metric)
        r_target = round_latch_ms(target_ms, is_metric=is_metric)
        if r_travel < r_target - 1e-6:
          new_light = r_travel
          new_deep = r_travel
        else:
          new_light = step_1_ms(target_ms, -1, round_whole=True, is_metric=is_metric)
          new_deep = prev_5_ms(target_ms, round_whole=True, is_metric=is_metric)
        assert new_light < r_target - 1e-6, f"Light down tap no-oped or raised: target={target_u}, travel={travel_u}"
        assert new_deep < r_target - 1e-6, f"Deep down tap no-oped or raised: target={target_u}, travel={travel_u}"


def test_stalk_later_down_taps_step_1_light_prev5_deep():
  """Later down taps step -1 light and round down to previous multiple of 5 deep."""
  # From 47 mph: light -> 46, deep -> 45
  assert _mph(later_tap_from_travel_ms(47.0 * CV.MPH_TO_MS, -1, False, False)) == pytest.approx(46.0, abs=0.05)
  assert _mph(later_tap_from_travel_ms(47.0 * CV.MPH_TO_MS, -1, True, False)) == pytest.approx(45.0, abs=0.05)
  # From exact multiple of 5 (45 mph): light -> 44, deep -> 40
  assert _mph(later_tap_from_travel_ms(45.0 * CV.MPH_TO_MS, -1, False, False)) == pytest.approx(44.0, abs=0.05)
  assert _mph(later_tap_from_travel_ms(45.0 * CV.MPH_TO_MS, -1, True, False)) == pytest.approx(40.0, abs=0.05)
