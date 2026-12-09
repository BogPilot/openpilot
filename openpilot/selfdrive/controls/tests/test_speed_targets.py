"""Step 3 (Phase B): stage 1, the speed target, extracted into two planner phases. Unit tests per contributor.

The bit-exact proof is the golden replay (test_planner_golden_replay.py); these tests pin each contributor of
speed_targets.py and the two phases on stand-in objects (no MPC, no Params).
"""
from types import SimpleNamespace as NS

import pytest

from openpilot.common.constants import CV
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX
from openpilot.selfdrive.controls.lib import speed_targets as st
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner


class SpeedControl:
  def __init__(self, out=None, fail=False):
    self.out, self.fail, self.seen = out, fail, []

  def update(self, sm, v_cruise, v_ego, dt):
    self.seen.append(v_cruise)
    if self.fail:
      raise RuntimeError("speed controller down")
    return v_cruise if self.out is None else self.out


def sm(v_cruise_kph, force_decel=False, **cs):
  car = NS(vCruise=v_cruise_kph, gasPressed=False, standstill=False, bogpilot=NS(accelPressed=False), **cs)
  return {"carState": car, "controlsState": NS(forceDecel=force_decel)}


def planner(speed_control, legacy=True):
  return NS(speed_control=speed_control, dt=0.05, no_accel_above_set=legacy)


def test_contributor_names():
  assert st.SPEED_TARGET_CONTRIBUTORS == ("driver_set", "force_decel", "slc", "tap_latch", "force_stop")


def test_force_decel_zero():
  assert st.force_decel_zero(20.0, False) == 20.0
  assert st.force_decel_zero(20.0, True) == 0.0
  assert st.force_decel_zero(20.0, 1) == 0.0


@pytest.mark.parametrize("legacy,v_set,v_ego,expected", [
  (True, 10.0, 12.0, True), (True, 12.0, 12.0, False), (True, 14.0, 12.0, False), (False, 10.0, 12.0, False)])
def test_is_above_set(legacy, v_set, v_ego, expected):
  assert st.is_above_set(legacy, v_set, v_ego) == expected


def test_driver_set_passes_through_unchanged():
  out = LongitudinalPlanner._speed_set(planner(SpeedControl()), sm(72.0), 15.0)
  assert isinstance(out, st.SpeedSet)
  assert out == (72.0, 72.0 * CV.KPH_TO_MS, 72.0 * CV.KPH_TO_MS, False)


def test_driver_set_is_capped_at_v_cruise_max():
  out = LongitudinalPlanner._speed_set(planner(SpeedControl()), sm(V_CRUISE_MAX + 50), 15.0)
  assert out.v_cruise_kph == V_CRUISE_MAX and out.v_set == V_CRUISE_MAX * CV.KPH_TO_MS


def test_slc_or_tap_latch_replaces_the_set_and_sets_above_set():
  out = LongitudinalPlanner._speed_set(planner(SpeedControl(out=11.0)), sm(72.0), 15.0)
  assert out.v_sc == 11.0 and out.v_set == 11.0 and out.above_set


def test_above_set_is_legacy_only():
  out = LongitudinalPlanner._speed_set(planner(SpeedControl(out=11.0), legacy=False), sm(72.0), 15.0)
  assert out.v_set == 11.0 and out.above_set is False


def test_force_decel_wins_over_a_stalk_set_and_the_controller_sees_zero():
  ctl = SpeedControl(out=11.0)
  out = LongitudinalPlanner._speed_set(planner(ctl), sm(72.0, force_decel=True), 15.0)
  assert ctl.seen == [0.0]                    # the speed controller keeps seeing the forceDecel-zeroed target
  assert out.v_sc == 11.0                     # its output (a stalk set) is recorded
  assert out.v_set == 0.0 and out.above_set   # and then zeroed again


def test_speed_controller_failure_keeps_the_driver_set():
  out = LongitudinalPlanner._speed_set(planner(SpeedControl(fail=True)), sm(72.0), 30.0)
  assert out.v_set == 72.0 * CV.KPH_TO_MS and out.above_set


class Stopping:
  def __init__(self, target=None, fail=False):
    self.target, self.fail, self.store, self.calls = target, fail, None, []

  def observe_model_stop(self, sm, long_accel, active):
    return "obs"

  def arbitrate_force_stop(self, v_cruise, **kw):
    self.calls.append((v_cruise, kw))
    if self.fail:
      raise RuntimeError("force stop down")
    return NS(target=v_cruise if self.target is None else min(v_cruise, self.target), forcing_stop=self.target is not None)


def fs_planner(stopping, long_accel=True):
  return NS(long_stopping=stopping, long_accel=NS(store="store") if long_accel else None, dt=0.05, force_stop_result="old")


def test_force_stop_lowers_the_target():
  p = fs_planner(Stopping(target=3.0))
  assert LongitudinalPlanner._force_stop_target(p, sm(72.0), 20.0, 19.0, False) == 3.0
  assert p.force_stop_result.forcing_stop and p.long_stopping.store == "store"
  v, kw = p.long_stopping.calls[0]
  assert v == 20.0 and kw["model_stop"] == "obs" and kw["longitudinal_active"] and kw["v_ego"] == 19.0


def test_force_stop_never_raises_the_target():
  p = fs_planner(Stopping())
  assert LongitudinalPlanner._force_stop_target(p, sm(72.0), 20.0, 19.0, True) == 20.0
  assert not p.long_stopping.calls[0][1]["longitudinal_active"]


@pytest.mark.parametrize("p", [fs_planner(Stopping(fail=True)), fs_planner(None), fs_planner(Stopping(), long_accel=False)])
def test_force_stop_unavailable_keeps_the_target(p):
  assert LongitudinalPlanner._force_stop_target(p, sm(72.0), 20.0, 19.0, False) == 20.0
  assert p.force_stop_result is None
