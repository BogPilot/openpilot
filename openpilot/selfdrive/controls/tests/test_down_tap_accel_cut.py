"""A down tap (or any lower set speed) above the new set: positive planned accel is cut to <= 0 on the same plan frame.

Legacy Teslas only (AP1 Model S / X, Pre-AP). Braking from 0 stays jerk limited; every other car keeps the stock law.
Synthetic checks (get_cruise_accel, CurveArbiter and the real LongitudinalPlanner), not a drive.
"""
import types

import numpy as np
import pytest

from opendbc.car.tesla_ap1.interface import CarInterface as Ap1Interface
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.ap1_curve_arbitration import COMFORT_JERK_DOWN, CurveArbiter
from openpilot.selfdrive.controls.lib.ap1_planning import AP1_CRUISE_GAIN, AP1_CRUISE_J_SCALE
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs

CP = types.SimpleNamespace(steerRatio=15.0, wheelbase=2.96)
MPH = 0.44704
DT = 0.05
V = 33.3 * MPH      # the car
V_NEW = 30 * MPH    # set speed after the down tap


def cruise(v_set, v, prev, shape=False, cut=True, profile=None):
  return lp.get_cruise_accel(False, v_set, v, prev, 0.0, CP, DT, -0.3, True, profile, ap1_shape=shape, above_set=cut and v_set < v)


def frames_to_nonpositive(v_set, v, prev, shape, cut):
  a = prev
  for i in range(1, 200):
    a = cruise(v_set, v, a, shape, cut)
    if a <= 0.0:
      return i
  return None


@pytest.mark.parametrize("shape", [False, True])
def test_positive_accel_is_cut_on_the_first_frame_above_the_set(shape):
  assert cruise(V_NEW, V, 0.40, shape, cut=True) <= 0.0
  assert frames_to_nonpositive(V_NEW, V, 0.40, shape, cut=True) == 1


@pytest.mark.parametrize("shape", [False, True])
def test_without_the_cut_the_old_tail_is_still_there(shape):
  # the shared planner jerk limit runs the positive accel down to 0 over several frames (~0.35 s at 15 m/s)
  n = frames_to_nonpositive(V_NEW, V, 0.40, shape, cut=False)
  assert n is not None and n >= 6


@pytest.mark.parametrize("shape", [False, True])
def test_braking_stays_jerk_limited_from_zero(shape):
  j = float(np.interp(V, lp.A_CRUISE_MAX_BP, lp.J_CRUISE_VALS)) * (AP1_CRUISE_J_SCALE if shape else 1.0)
  a = 0.40
  for _ in range(60):
    nxt = cruise(V_NEW, V, a, shape)
    assert nxt >= min(a, 0.0) - j * DT - 1e-9   # never steeper than the jerk limit, measured from 0 on the first frame
    assert nxt <= 0.0
    a = nxt
  # unchanged from the old law once it is at or below 0: same final plateau
  assert a == pytest.approx(cruise(V_NEW, V, a, shape, cut=False))


def test_it_never_raises_accel_and_does_not_change_anything_else():
  rng = np.random.default_rng(7)
  for _ in range(4000):
    v = float(rng.uniform(0.0, 40.0))
    v_set = float(rng.uniform(0.0, 40.0))
    prev = float(rng.uniform(-1.5, 1.5))
    shape = bool(rng.integers(2))
    new, old = cruise(v_set, v, prev, shape, True), cruise(v_set, v, prev, shape, False)
    assert new <= old + 1e-12
    if v_set >= v or prev <= 0.0:
      assert new == old          # at or below the set, or already braking: identical
    else:
      assert new <= 0.0          # above the set with positive prev: cut


def test_default_is_the_stock_law_for_every_other_car():
  stock = lp.get_cruise_accel(False, V_NEW, V, 0.40, 0.0, CP, DT, -0.3, True, None)
  assert stock == pytest.approx(0.40 - float(np.interp(V, lp.A_CRUISE_MAX_BP, lp.J_CRUISE_VALS)) * DT)


def test_a_lower_limit_or_set_while_at_the_set_is_not_a_cut_at_the_set():
  # at exactly the set speed nothing changes, the plan holds
  assert cruise(V, V, 0.05, False) == cruise(V, V, 0.05, False, cut=False)


def test_arbiter_drops_the_positive_comfort_state_before_the_slew():
  a = CurveArbiter(DT)
  a.arbitrate([("cruise", 0.40), ("mpc", 2.0)], DT, True)
  old, _, _ = CurveArbiter.arbitrate(_seeded(0.40), [("cruise", -0.05), ("mpc", 2.0)], DT, False)
  assert old == pytest.approx(0.40 - COMFORT_JERK_DOWN * DT)          # slewed: still +0.15 after one frame
  new, winner, _ = a.arbitrate([("cruise", -0.05), ("mpc", 2.0)], DT, False, above_set=True)
  assert new == pytest.approx(-0.05) and winner == "cruise"


def _seeded(v):
  a = CurveArbiter(DT)
  a.arbitrate([("cruise", v), ("mpc", 2.0)], DT, True)
  return a


def test_arbiter_above_set_never_touches_other_candidates_or_braking():
  a = _seeded(0.40)
  out, winner, _ = a.arbitrate([("cruise", -0.05), ("mpc", -0.8)], DT, False, above_set=True)
  assert out == pytest.approx(-0.8) and winner == "mpc"      # a lead brake still wins, unslewed
  a = _seeded(-0.5)
  out, _, _ = a.arbitrate([("cruise", -0.5), ("mpc", 2.0)], DT, False, above_set=True)
  assert out == pytest.approx(-0.5)                          # no positive state to drop
  a = _seeded(0.40)
  out, _, _ = a.arbitrate([("cruise", -0.9), ("mpc", 2.0)], DT, False, above_set=True)
  assert out == pytest.approx(-COMFORT_JERK_DOWN * DT)       # a deeper request is still slewed down, from 0 (not from +0.4)


def test_arbiter_default_is_unchanged():
  a = _seeded(0.40)
  out, _, _ = a.arbitrate([("cruise", -0.05), ("mpc", 2.0)], DT, False)
  assert out == pytest.approx(0.40 - COMFORT_JERK_DOWN * DT)


# --- the real planner: a car accelerating toward 35 mph, then a down tap to 30 mph at 33.3 mph --------------------------
def preap_cp():
  cp = Ap1Interface.get_non_essential_params("TESLA_PREAP_MODELS")
  cp.openpilotLongitudinalControl = True
  return cp


def other_cp():
  from opendbc.car.honda.interface import CarInterface as HondaInterface
  from opendbc.car.honda.values import CAR as HONDA
  return HondaInterface.get_non_essential_params(HONDA.HONDA_CIVIC)


def new_planner(cp, cut=None):
  p = lp.LongitudinalPlanner(cp, init_v=V)
  from openpilot.selfdrive.controls.lib.phase3_speed_control import Ap1SpeedControl
  p.speed_control = Ap1SpeedControl(p.CP, adopted=False)
  if cut is not None:
    p.no_accel_above_set = cut
  return p


def tap_run(p, a0=0.40, frames=30):
  """Warm up at +a0 plan accel below the new set, then drop the set to 30 mph. Returns plan accel after the tap, per frame."""
  v = V
  for _ in range(40):                       # hold the cruise candidate near a0 with a far-away set
    p.update(SM(msgs(v, 40 * MPH, a_ego=a0)))
  p.a_cruise = p.output_a_target = a0
  out = []
  for _ in range(frames):
    p.update(SM(msgs(v, V_NEW, a_ego=float(p.output_a_target))))
    out.append(float(p.output_a_target))
  return out


@pytest.mark.parametrize("cpf", [ap1_cp, preap_cp])
@pytest.mark.usefixtures("manual_speed")
def test_planner_cuts_positive_accel_on_the_tap_frame(cpf):
  new = tap_run(new_planner(cpf(), True))
  old = tap_run(new_planner(cpf(), False))
  assert new[0] <= 0.0
  assert max(new) <= 0.0
  assert old[0] > 0.0 and sum(a > 0.0 for a in old) >= 3     # the old tail (it is longer with the arbiter slew)
  # braking afterwards is the same law: once the old run is also <= 0 the two are within the jerk step of each other
  assert all(n <= o + 1e-9 for n, o in zip(new, old, strict=True))


def test_planner_flag_is_for_the_legacy_teslas_only():
  assert new_planner(ap1_cp()).no_accel_above_set
  assert new_planner(preap_cp()).no_accel_above_set
  assert not new_planner(other_cp()).no_accel_above_set


def test_planner_decides_above_set_from_the_set_speed_not_a_lowered_target(monkeypatch):
  seen = []
  real = lp.get_cruise_accel

  def spy(*args, **kwargs):
    seen.append(kwargs.get("above_set"))
    return real(*args, **kwargs)
  monkeypatch.setattr(lp, "get_cruise_accel", spy)
  p = new_planner(ap1_cp(), True)
  p.update(SM(msgs(V, V_NEW)))        # set 30 mph, car 33.3 mph
  p.update(SM(msgs(V, 40 * MPH)))     # set above the car
  assert seen == [True, False]
  seen.clear()
  p = new_planner(ap1_cp(), False)    # capability off (any other car): never
  p.update(SM(msgs(V, V_NEW)))
  assert seen == [False]
