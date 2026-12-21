"""Step 4 (Phase B): the tap-latch ceiling named in one helper, and the dead CSC arguments of ap1_cruise_ms removed.

All three latch points stay (they are separate paths to an output, see phase3_speed_control.LATCH_POINTS); the golden
replay proves the step is bit-exact. These tests pin the helper and where it is used.
"""
import inspect
import itertools
import math
import re
from pathlib import Path

import pytest

from opendbc.car.tesla_ap1 import slc_raise
from openpilot.selfdrive.controls.lib import phase3_speed_control as sc

MPH = 0.44704
VALUES = [0.0, 3.0, 6.7, 14 * MPH, 20 * MPH, 40.0, math.inf, -1.0]
LATCHES = [None, 0.0, -2.0, math.nan, math.inf, 6.7, 14 * MPH, 30.0]


def same(a, b):
  return (math.isnan(a) and math.isnan(b)) or a == b


@pytest.mark.parametrize("point", sc.LATCH_POINTS)
@pytest.mark.parametrize("value,latch", list(itertools.product(VALUES, LATCHES)))
def test_latch_ceiling_is_the_tap_latch_cap_and_idempotent(point, value, latch):
  once = sc.latch_ceiling(value, latch, point)
  assert same(once, slc_raise.cap_at_latch_ms(value, latch))
  assert same(sc.latch_ceiling(once, latch, point), once)
  ceiling = latch is not None and math.isfinite(latch) and latch > 0.0
  if ceiling and math.isfinite(value):
    assert once <= latch
  else:
    assert same(once, float(value))


def test_unknown_point_is_rejected():
  with pytest.raises(ValueError):
    sc.latch_ceiling(10.0, 5.0, "somewhere")


def test_points_are_named_and_each_is_used():
  assert sc.LATCH_POINTS == ("before_holdoff", "lateral_only", "after_holdoff")
  src = Path(sc.__file__).read_text()
  head, rest = src.split("def latch_ceiling(", 1)
  body = head + rest.split("\ndef ", 1)[1]                             # the module without the helper itself
  assert "cap_at_latch_ms(" not in body                                 # every cap goes through the named helper
  calls = re.findall(r'latch_ceiling\([^()]*(?:\([^()]*\)[^()]*)*, "(\w+)"\)', body)
  assert sorted(calls) == ["after_holdoff", "after_holdoff", "before_holdoff", "lateral_only"]   # after: set and override


def test_ap1_cruise_ms_has_no_csc_arguments():
  params = list(inspect.signature(slc_raise.ap1_cruise_ms).parameters)
  assert params == ["v_cruise_ms", "sticky_vego_ms", "tip_ms", "allow_raise", "slc_desired_ms", "slc_target_ms",
                    "cruising_speed_ms", "sticky_zero_is_none"]


@pytest.mark.parametrize("sticky,tip,allow", [(None, 0.0, False), (None, 0.0, True), (12.0, 0.0, True), (None, 9.0, True),
                                              (0.0, 0.0, True), (None, -1.0, True)])
@pytest.mark.parametrize("v,slc_desired,slc_target", [(8.0, 13.4, 11.2), (20.0, 13.4, 11.2), (8.0, None, 0.0), (5.0, 2.0, 1.0)])
@pytest.mark.parametrize("zero_is_none", [False, True])
def test_ap1_cruise_ms_matches_the_old_law_with_csc_off(sticky, tip, allow, v, slc_desired, slc_target, zero_is_none):
  """The old body with csc_controlling_speed=False, inlined: sticky, then tip, then the SLC raise, else v."""
  s = None if (zero_is_none and sticky is not None and float(sticky) <= 0.0) else sticky
  if s is not None:
    expected = float(s)
  elif float(tip) > 0.0:
    expected = float(tip)
  elif allow:
    expected = slc_raise.lift_cruise_ms(v, slc_desired, slc_target, 6.7)
  else:
    expected = v
  assert slc_raise.ap1_cruise_ms(v, sticky, tip, allow, slc_desired, slc_target, 6.7, sticky_zero_is_none=zero_is_none) == expected
