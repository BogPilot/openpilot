"""Stage 3 arbitration property: lowest-wins plain_min never slews any candidate (mpc, e2e, curve, cruise),
transforms run after the min in fixed order, and StopHold only changes should_stop.
"""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib import arbitration as arb
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import LongitudinalPlanSource
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.lib.stop_hold import StopHold

DT = 0.05


class Clock:
  def step(self, sm):
    return DT


def planner(a_cruise, a_curve=None, order=None):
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
            arbiter_clock=Clock(), stop_hold=StopHold(DT, 0.45),
            _apply_lead_accel_cap=lead_cap, ap1_plan=NS(shape_stop=shape), _apply_comfort_regen=regen, output_should_stop=False)


def run(p, a_mpc, a_e2e=0.0, experimental=False, reset=False, v_ego=15.0, stop_mpc=False, stop_e2e=False, sm=None):
  return LongitudinalPlanner._arbitrate(p, sm, a_mpc, stop_mpc, a_e2e, stop_e2e, experimental, v_ego, reset, False, 1.45, None)


def test_tables():
  assert arb.CANDIDATE_ORDER == ("mpc", "cruise", "e2e", "curve")
  assert arb.TRANSFORMS == ("lead_accel_cap", "shape_stop", "comfort_regen")


def test_build_candidates_order_and_presence():
  c = arb.build_candidates(-0.5, "src", True, 0.2, False, False, -2.0, True, None)
  assert [x[0] for x in c] == [-0.5, 0.2]
  c = arb.build_candidates(-0.5, "src", True, 0.2, False, True, -2.0, True, -0.3)
  assert c == [(-0.5, "src", True), (0.2, LongitudinalPlanSource.cruise, False), (-2.0, LongitudinalPlanSource.e2e, True),
               (-0.3, LongitudinalPlanSource.cruise, False)]
  c0 = arb.build_candidates(0.5, "src", False, 0.8, False, False, 0.0, False, 0.0)
  assert c0[-1] == (0.0, LongitudinalPlanSource.cruise, False)


def test_plain_min_first_of_equal_values_wins():
  c = [(-1.0, "mpc", False), (-1.0, "cruise", False), (-1.0, "e2e", False)]
  assert arb.plain_min(c) == (-1.0, "mpc")


def test_mpc_brake_is_never_slewed():
  p = planner(a_cruise=0.8)
  run(p, a_mpc=1.0, reset=True)
  p.mpc.source = LongitudinalPlanSource.lead0
  out, _, a_arb, _, _ = run(p, a_mpc=-2.5)
  assert a_arb == -2.5 and out == -2.5 and p.mpc.source == LongitudinalPlanSource.lead0


def test_e2e_brake_is_never_slewed():
  p = planner(a_cruise=0.8)
  run(p, a_mpc=1.0, a_e2e=0.8, experimental=True, reset=True)
  out, _, a_arb, _, _ = run(p, a_mpc=1.0, a_e2e=-1.8, experimental=True)
  assert a_arb == -1.8 and out == -1.8 and p.mpc.source == LongitudinalPlanSource.e2e


@pytest.mark.parametrize("a_curve", [-0.35, -0.6, -1.2, -2.5, 0.0, 0.15])
def test_curve_candidate_is_never_slewed(a_curve):
  p = planner(a_cruise=0.8, a_curve=None)
  run(p, a_mpc=1.0, reset=True)
  p.curve_speed.a_curve = a_curve
  out, _, a_arb, _, _ = run(p, a_mpc=1.0)
  assert a_arb == pytest.approx(a_curve) and out == pytest.approx(a_curve)
  assert p.mpc.source == LongitudinalPlanSource.cruise


def test_transforms_run_in_order_after_the_min_and_stop_hold_only_touches_should_stop():
  order = []
  p = planner(a_cruise=0.2, order=order)
  sm_close = {'radarState': NS(leadOne=NS(present=True, dRel=4.0, vRel=0.0))}
  out, _, a_arb, _, _ = run(p, a_mpc=-0.7, reset=False, v_ego=0.0, stop_mpc=True, sm=sm_close)
  assert [n for n, _ in order] == list(arb.TRANSFORMS)
  assert all(a == -0.7 for _, a in order) and a_arb == -0.7 and out == -0.7 and p.output_should_stop
  order.clear()
  out, _, _, _, _ = run(p, a_mpc=0.5, v_ego=0.0, stop_mpc=False, sm=sm_close)
  assert out == 0.2 and p.output_should_stop


def test_plain_min_path_sets_the_candidate_source():
  p = planner(a_cruise=0.2)
  run(p, a_mpc=1.0, reset=True)
  assert p.mpc.source == LongitudinalPlanSource.cruise
  p.mpc.source = LongitudinalPlanSource.lead0
  run(p, a_mpc=-1.0)
  assert p.mpc.source == LongitudinalPlanSource.lead0
