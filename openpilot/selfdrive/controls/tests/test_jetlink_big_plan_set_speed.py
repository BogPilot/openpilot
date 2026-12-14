"""Jetlink's big model can never plan above the set speed.

The big model's plan reaches the planner as an ordinary modelV2 (modelV2.big marks it), so it goes through the same min()
over the cruise candidate as every other model. Here a big-model plan asks for far more than the set speed, in chill and in
experimental mode with a strong e2e acceleration, on the real LongitudinalPlanner, and the simulated car never passes the set.
Synthetic, not a drive.
"""
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs
from openpilot.selfdrive.controls.tests.test_down_tap_accel_cut import other_cp, preap_cp

MPH = 0.44704
V_SET = 30 * MPH
TOL = 0.15   # m/s: the cruise candidate settles onto the set from below


def big_msgs(v, experimental, e2e_accel):
  m = msgs(v, V_SET, experimental=experimental, e2e_accel=e2e_accel, model_v=2.5 * V_SET, a_ego=0.0)
  m['modelV2'].big = True
  return m


def drive(cp, v0, experimental, e2e_accel, frames=600):
  p = lp.LongitudinalPlanner(cp, init_v=v0)
  p.speed_control = Ap1SpeedControl(cp, adopted=False)
  v, top, accel_at_set = v0, v0, []
  for _ in range(frames):
    p.update(SM(big_msgs(v, experimental, e2e_accel)))
    a = float(p.output_a_target)
    if v >= V_SET:
      accel_at_set.append(a)
    v = max(0.0, v + a * DT_MDL)
    top = max(top, v)
  return top, accel_at_set


@pytest.mark.parametrize("cpf", [ap1_cp, preap_cp, other_cp])
@pytest.mark.parametrize("experimental,e2e_accel", [(False, 0.0), (True, 2.0), (True, 4.0)])
@pytest.mark.parametrize("v0", [20 * MPH, V_SET])
def test_big_model_plan_never_exceeds_the_set_speed(cpf, experimental, e2e_accel, v0):
  top, accel_at_set = drive(cpf(), v0, experimental, e2e_accel)
  assert top <= V_SET + TOL
  # at or above the set the plan never asks for meaningful positive acceleration
  assert all(a <= 0.05 for a in accel_at_set)


def test_the_flag_is_on_the_message():
  assert big_msgs(V_SET, True, 2.0)['modelV2'].big is True
