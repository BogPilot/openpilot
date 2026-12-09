"""Step 6 (Phase B): stage 3, one arbitration stage (LongitudinalPlanner._arbitrate, arbitration.py), same math and order.

Brake class (mpc, e2e, curve at or below the bypass) is never slewed; comfort class (cruise, curve above the bypass) is; the
transforms run after the min in the fixed order; StopHold only changes should_stop. The golden replay is the closed-loop
bit-exact proof.
"""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib import arbitration as arb
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import BYPASS_ACCEL, COMFORT_JERK_DOWN, CurveArbiter
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.lib.stop_hold import StopHold

DT = 0.05


class Clock:
  def step(self, sm):
    return DT


def planner(a_cruise, a_curve=0.0, csc=True, order=None):
  order = [] if order is None else order

  def lead_cap(sm, a, v_ego, t_follow, profile_limits):
    order.append(("lead_accel_cap", a))
    return a

  def shape(sm, a, active):
    order.append(("shape_stop", a))
    return a

  def regen(sm, a, v_ego, t_follow, reset_state):
    order.append(("comfort_regen", a))
    return a

  return NS(a_cruise=a_cruise, curve_speed=NS(a_curve=a_curve), mpc=NS(source=LongitudinalPlanSource.lead0),
            arbiter=CurveArbiter(DT) if csc else None, arbiter_clock=Clock(), stop_hold=StopHold(DT),
            _apply_lead_accel_cap=lead_cap, ap1_plan=NS(shape_stop=shape), _apply_comfort_regen=regen, output_should_stop=False)


def run(p, a_mpc, a_e2e=0.0, experimental=False, reset=False, v_ego=15.0, stop_mpc=False, stop_e2e=False):
  return LongitudinalPlanner._arbitrate(p, None, a_mpc, stop_mpc, a_e2e, stop_e2e, experimental, v_ego, reset, False, 1.45, None)


def test_tables():
  assert arb.CANDIDATE_ORDER == ("mpc", "cruise", "e2e", "curve")
  assert arb.TRANSFORMS == ("lead_accel_cap", "shape_stop", "comfort_regen")
  assert set(arb.BRAKE_CLASS) | set(arb.COMFORT_CLASS) | {"curve"} == set(arb.CANDIDATE_ORDER)


def test_build_candidates_order_and_presence():
  c = arb.build_candidates(-0.5, "src", True, 0.2, False, False, -2.0, True, 0.0)
  assert [x[0] for x in c] == [-0.5, 0.2]
  c = arb.build_candidates(-0.5, "src", True, 0.2, False, True, -2.0, True, -0.3)
  assert c == [(-0.5, "src", True), (0.2, LongitudinalPlanSource.cruise, False), (-2.0, LongitudinalPlanSource.e2e, True),
               (-0.3, LongitudinalPlanSource.cruise, False)]
  assert arb.build_named(-0.5, 0.2, True, -2.0, -0.3) == [("mpc", -0.5), ("cruise", 0.2), ("e2e", -2.0), ("curve", -0.3)]
  assert arb.build_named(-0.5, 0.2, False, -2.0, 0.0) == [("mpc", -0.5), ("cruise", 0.2)]


def test_plain_min_first_of_equal_values_wins():
  c = [(-1.0, "mpc", False), (-1.0, "cruise", False), (-1.0, "e2e", False)]
  assert arb.plain_min(c) == (-1.0, "mpc")


@pytest.mark.parametrize("csc", [True, False])
def test_mpc_brake_is_never_slewed(csc):
  p = planner(a_cruise=0.5, csc=csc)
  run(p, a_mpc=0.4)                                 # settle the comfort state at a positive value
  out, *_ = run(p, a_mpc=-2.5)                      # a hard lead brake arrives in one step
  assert out == -2.5


def test_e2e_brake_is_never_slewed():
  p = planner(a_cruise=0.5)
  run(p, a_mpc=0.4, experimental=True, a_e2e=0.3)
  out, *_ = run(p, a_mpc=0.4, experimental=True, a_e2e=-1.8)
  assert out == -1.8 and p.mpc.source == LongitudinalPlanSource.e2e


def test_curve_at_or_below_the_bypass_is_not_slewed_and_above_is():
  p = planner(a_cruise=0.5)
  run(p, a_mpc=1.0)
  p.curve_speed.a_curve = BYPASS_ACCEL - 0.2
  out, *_ = run(p, a_mpc=1.0)
  assert out == BYPASS_ACCEL - 0.2
  p = planner(a_cruise=0.5)
  run(p, a_mpc=1.0)
  p.curve_speed.a_curve = -0.6
  out, *_ = run(p, a_mpc=1.0)
  assert out == pytest.approx(0.5 - COMFORT_JERK_DOWN * DT)          # comfort class: slewed down from the previous comfort value


def test_cruise_is_comfort_class():
  p = planner(a_cruise=0.5)
  run(p, a_mpc=1.0)
  p.a_cruise = -0.8
  out, *_ = run(p, a_mpc=1.0)
  assert out == pytest.approx(0.5 - COMFORT_JERK_DOWN * DT)


def test_transforms_run_in_order_after_the_min_and_stop_hold_only_touches_should_stop():
  order = []
  p = planner(a_cruise=0.3, order=order)
  out, candidates, a_arb, a_lead_cap, a_shape = run(p, a_mpc=-0.7, stop_mpc=True, v_ego=0.0)
  assert [n for n, _ in order] == list(arb.TRANSFORMS)
  assert order[0][1] == a_arb == -0.7 and a_lead_cap == a_shape == out == -0.7
  assert p.output_should_stop is True and arb.stop_requested(candidates)


def test_plain_min_path_sets_the_candidate_source():
  p = planner(a_cruise=-0.4, csc=False)
  out, *_ = run(p, a_mpc=0.2)
  assert out == -0.4 and p.mpc.source == LongitudinalPlanSource.cruise
