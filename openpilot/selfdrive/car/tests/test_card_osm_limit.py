"""card -> AP1 CarState.osm_limit_ms: the planner's Map Data limit (bogpilotPlan.slcMapSpeedLimit)."""
import math
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.bogpilot_card import osm_limit_from_plan, update_osm_limit

MPH = 0.44704


class FakeSm:
  def __init__(self, plan, alive=True, valid=True):
    self._plan = plan
    self.alive = {"bogpilotPlan": alive}
    self.valid = {"bogpilotPlan": valid}

  def __getitem__(self, key):
    assert key == "bogpilotPlan"
    return self._plan


@pytest.mark.parametrize("value,expected", [(55 * MPH, 55 * MPH), (0.0, 0.0), (-1.0, 0.0), (math.nan, 0.0), (math.inf, 0.0), (-math.inf, 0.0)])
def test_osm_limit_from_plan_values(value, expected):
  out = osm_limit_from_plan(SimpleNamespace(slcMapSpeedLimit=value))
  assert out == pytest.approx(expected)


def test_osm_limit_from_plan_missing_or_broken_reads_as_unknown():
  assert osm_limit_from_plan(None) == 0.0
  assert osm_limit_from_plan(SimpleNamespace()) == 0.0
  assert osm_limit_from_plan(SimpleNamespace(slcMapSpeedLimit="x")) == 0.0


def test_update_sets_the_car_state_from_a_fresh_plan():
  cs = SimpleNamespace(osm_limit_ms=0.0)
  update_osm_limit(cs, FakeSm(SimpleNamespace(slcMapSpeedLimit=35 * MPH)))
  assert cs.osm_limit_ms == pytest.approx(35 * MPH)


@pytest.mark.parametrize("alive,valid", [(False, True), (True, False), (False, False)])
def test_update_reads_a_stale_or_invalid_plan_as_unknown(alive, valid):
  cs = SimpleNamespace(osm_limit_ms=35 * MPH)
  update_osm_limit(cs, FakeSm(SimpleNamespace(slcMapSpeedLimit=55 * MPH), alive=alive, valid=valid))
  assert cs.osm_limit_ms == 0.0


def test_update_leaves_other_car_states_alone():
  cs = SimpleNamespace(other=1)   # Pre-AP / other brands have no osm_limit_ms
  update_osm_limit(cs, FakeSm(SimpleNamespace(slcMapSpeedLimit=55 * MPH)))
  assert not hasattr(cs, "osm_limit_ms") and cs.other == 1

