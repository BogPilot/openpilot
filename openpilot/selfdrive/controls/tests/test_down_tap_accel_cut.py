"""A down tap (or any lower set speed) above the new set: positive planned accel is no longer cut to <= 0 on the tap frame.

Legacy Teslas only (AP1 Model S / X, Pre-AP, and AP2 on branches that have it) ever had that cut. Now, above the set
speed, a carried positive accel is no longer snapped to 0: while it is positive it lifts off at no less than
ABOVE_SET_LIFTOFF_JERK (1.5 m/s^3) down toward and through 0, and once it is <= 0 the normal cruise jerk shapes the regen
ramp (the comfort arbiter slews from its previous value). Every other car keeps the stock law.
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


def j_step(v, shape, above_set=False):
  return float(np.interp(v, lp.A_CRUISE_MAX_BP, lp.J_CRUISE_VALS)) * (AP1_CRUISE_J_SCALE if (shape and not above_set) else 1.0) * DT


def lift_step(v, shape):
  """Down step per frame above the set while a positive accel is carried: at least ABOVE_SET_LIFTOFF_JERK (2.0 m/s^3)."""
  return max(j_step(v, shape, above_set=True), lp.ABOVE_SET_LIFTOFF_JERK * DT)


def frames_to_nonpositive(v_set, v, prev, shape, cut):
  a = prev
  for i in range(1, 200):
    a = cruise(v_set, v, a, shape, cut)
    if a <= 0.0:
      return i
  return None


@pytest.mark.parametrize("shape", [False, True])
def test_positive_accel_ramps_down_smoothly_above_the_set(shape):
  j = lift_step(V, shape)
  assert lp.ABOVE_SET_LIFTOFF_JERK == 2.0
  first = cruise(V_NEW, V, 0.40, shape, cut=True)
  assert first > 0.0                                   # no single-frame snap to <= 0
  assert first == pytest.approx(0.40 - j)              # one lift-off step down from the carried +0.4, at >= 1.5 m/s^3
  assert first < cruise(V_NEW, V, 0.40, shape, cut=False)   # quicker lift-off than the plain cruise jerk
  n = frames_to_nonpositive(V_NEW, V, 0.40, shape, cut=True)
  assert n is not None and 2 <= n <= 7                 # the ramp through 0 takes a few frames, not one (~0.27 s from +0.4)


@pytest.mark.parametrize("shape", [False, True])
def test_ramp_from_positive_prev_is_jerk_limited_through_zero(shape):
  j = j_step(V, shape, above_set=True)
  jl = lift_step(V, shape)
  a = 0.40
  seq = [a]
  for _ in range(60):
    nxt = cruise(V_NEW, V, a, shape)
    limit = jl if a > 0.0 else j                       # positive: lift-off floor 1.5 m/s^3; <= 0: normal cruise jerk
    assert nxt >= a - limit - 1e-9                     # never steeper than that limit
    if a > 0.0 and nxt < a - j - 1e-9:
      assert a - nxt == pytest.approx(jl)              # while positive the lift-off really uses the 1.5 m/s^3 floor
    seq.append(nxt)
    a = nxt
  assert seq[0] > 0.0 and a < 0.0                      # started positive, ended braking
  crossings = [i for i in range(1, len(seq)) if seq[i - 1] > 0.0 >= seq[i]]
  assert len(crossings) == 1                           # passes through 0 once, continuously
  assert all(x >= y - 1e-12 for x, y in zip(seq, seq[1:], strict=False))   # monotone down
  # above_set bypasses AP1 soft shaping for crisp native-TACC-like regen (at least as strong as unshaped/shaped)
  assert a <= cruise(V_NEW, V, a, shape, cut=False) + 1e-12


def test_above_set_only_changes_the_liftoff_while_positive():
  rng = np.random.default_rng(7)
  changed = same = 0
  for _ in range(4000):
    v = float(rng.uniform(0.0, 40.0))
    v_set = float(rng.uniform(0.0, 40.0))
    prev = float(rng.uniform(-1.5, 1.5))
    shape = bool(rng.integers(2))
    new, old = cruise(v_set, v, prev, shape, True), cruise(v_set, v, prev, shape, False)
    above = v_set < v
    if above and (prev > 0.0 or shape):
      assert new <= old + 1e-12 or (shape and prev < new)
      changed += new != old
    else:
      assert new == old            # not above the set, or unshaped and already <= 0: unchanged
      same += 1
  assert changed > 0 and same > 0


def test_default_is_the_stock_law_for_every_other_car():
  stock = lp.get_cruise_accel(False, V_NEW, V, 0.40, 0.0, CP, DT, -0.3, True, None)
  assert stock == pytest.approx(0.40 - float(np.interp(V, lp.A_CRUISE_MAX_BP, lp.J_CRUISE_VALS)) * DT)


def test_a_lower_limit_or_set_while_at_the_set_is_not_a_cut_at_the_set():
  # at exactly the set speed nothing changes, the plan holds
  assert cruise(V, V, 0.05, False) == cruise(V, V, 0.05, False, cut=False)


def _seeded(v):
  a = CurveArbiter(DT)
  a.arbitrate([("cruise", v), ("mpc", 2.0)], DT, True)
  return a


def test_arbiter_slews_the_positive_comfort_state_down_instead_of_dropping_it():
  old, _, _ = CurveArbiter.arbitrate(_seeded(0.40), [("cruise", -0.05), ("mpc", 2.0)], DT, False)
  assert old == pytest.approx(0.40 - COMFORT_JERK_DOWN * DT)          # slewed: still +0.15 after one frame
  new, winner, _ = _seeded(0.40).arbitrate([("cruise", -0.05), ("mpc", 2.0)], DT, False, above_set=True)
  assert new == pytest.approx(old) and winner == "cruise"            # above_set no longer drops the state to 0


def test_arbiter_above_set_matches_the_plain_slew_and_keeps_lead_braking():
  for cands in ([("cruise", -0.05), ("mpc", -0.8)], [("cruise", -0.5), ("mpc", 2.0)], [("cruise", -0.9), ("mpc", 2.0)],
                [("cruise", 0.3), ("mpc", 2.0)]):
    for seed in (0.40, -0.5):
      a, _, _ = _seeded(seed).arbitrate(cands, DT, False, above_set=True)
      b, _, _ = _seeded(seed).arbitrate(cands, DT, False, above_set=False)
      assert a == pytest.approx(b)
  out, winner, _ = _seeded(0.40).arbitrate([("cruise", -0.05), ("mpc", -0.8)], DT, False, above_set=True)
  assert out == pytest.approx(-0.8) and winner == "mpc"      # a lead brake still wins, unslewed
  out, _, _ = _seeded(0.40).arbitrate([("cruise", -0.9), ("mpc", 2.0)], DT, False, above_set=True)
  assert out == pytest.approx(0.40 - COMFORT_JERK_DOWN * DT)  # a deeper request is slewed down from +0.4, at the slew limit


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


PLANNER_CASES = [ap1_cp, preap_cp]


@pytest.mark.parametrize("cpf", PLANNER_CASES)
def test_planner_ramps_positive_accel_through_zero_after_the_tap(cpf):
  new = tap_run(new_planner(cpf(), True))
  old = tap_run(new_planner(cpf(), False))
  assert new[0] > 0.0                                        # no snap to <= 0 on the tap frame
  assert sum(a > 0.0 for a in new) >= 3                      # the positive tail ramps down over several frames
  assert min(new) < 0.0                                      # and regen still comes in
  assert new[0] <= old[0] + 1e-12                            # never slower to lift off than the plain cruise jerk
  assert any(n < o - 1e-9 for n, o in zip(new, old, strict=False))   # quicker lift-off than the plain cruise jerk (1.5 m/s^3 floor)
  seq = [0.40] + new
  steps = [b - a for a, b in zip(seq, seq[1:], strict=False)]
  assert min(steps) >= -COMFORT_JERK_DOWN * DT_MDL - 1e-9     # no single-frame drop steeper than the comfort slew limit
  assert all(b <= a + 1e-9 for a, b in zip(new, new[1:], strict=False))   # monotone down from the first tap frame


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
