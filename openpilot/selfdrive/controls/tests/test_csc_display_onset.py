"""Display-only CSC onset debounce (resolve_display): short edge blips stay hidden, real curves show after ~0.15 s,
and the display turns off on the first tick the curve no longer holds. Synthetic inputs, not a log replay."""
import math

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.ap1_curve_speed import (DISPLAY_BRAKE_ACCEL, DISPLAY_ONSET_S, DISPLAY_SLOWING_ACCEL,
                                                              Ap1CurveSpeed)
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import ToggleStore, ap1_cp

MPH = 0.44704
V_SET = 40.0 * MPH
VT = 35.0 * MPH
V_EGO = 35.5 * MPH


def csc():
  c = Ap1CurveSpeed(ap1_cp(), DT_MDL, ToggleStore(True))
  assert c.available
  c.control_active = True
  c.v_envelope_target = VT
  c.a_ego_last = 0.0
  c.show_set = False
  return c


def tick(c, a_target=-0.5, a_ego=0.0, vt=VT, v_ego=V_EGO, v_set=V_SET, show_set=False, provisional=True):
  # update() writes a provisional self.controlling right before resolve_display(); mimic it.
  c.controlling = provisional
  c.v_envelope_target = vt
  c.a_ego_last = a_ego
  c.show_set = show_set
  c.resolve_display(a_target, v_set, v_ego)
  return c.controlling


def test_constants():
  assert DISPLAY_ONSET_S == pytest.approx(0.15)
  assert DISPLAY_ONSET_S / DT_MDL == pytest.approx(3.0)


@pytest.mark.parametrize("n", [1, 2])
def test_short_blips_at_envelope_edge_stay_hidden(n):
  c = csc()
  for _ in range(n):
    assert not tick(c, a_target=-0.3)
    assert c.v_cruise_out == pytest.approx(V_SET)
  for _ in range(5):
    assert not tick(c, a_target=0.02)
    assert c.v_cruise_out == pytest.approx(V_SET)


def test_three_consecutive_braking_ticks_turn_display_on():
  c = csc()
  assert not tick(c)
  assert not tick(c)
  assert tick(c)
  assert c.v_cruise_out < V_SET
  assert c.v_cruise_out == pytest.approx(VT)
  assert tick(c)


def test_non_consecutive_onset_ticks_do_not_accumulate():
  c = csc()
  for _ in range(4):
    assert not tick(c)
    assert not tick(c)
    assert not tick(c, a_target=0.0)   # gap resets the onset


def test_instant_off_on_first_false_tick():
  c = csc()
  for _ in range(3):
    tick(c)
  assert c.controlling
  assert not tick(c, vt=math.inf)      # curve cleared
  assert c.v_cruise_out == pytest.approx(V_SET)
  assert not tick(c, vt=math.inf)


def test_positive_plan_accel_with_noisy_a_ego_does_not_turn_on():
  c = csc()
  # provisional self.controlling True every tick must not count as "already showing"
  for i in range(20):
    a_ego = -0.4 if i % 2 == 0 else 0.02
    assert not tick(c, a_target=0.02, a_ego=a_ego, provisional=True)
    assert c.v_cruise_out == pytest.approx(V_SET)
  assert DISPLAY_SLOWING_ACCEL < -0.15 + 1e-9


def test_already_showing_stays_on_while_car_decelerates():
  c = csc()
  for _ in range(3):
    tick(c, a_target=-0.4, a_ego=-0.3)
  assert c.controlling
  for _ in range(10):
    assert tick(c, a_target=0.01, a_ego=-0.3)   # plan briefly above the brake threshold, car still slowing
    assert c.v_cruise_out < V_SET
  # neither the plan braking nor the car decelerating: off at once
  assert not tick(c, a_target=0.01, a_ego=-0.05)
  assert c.v_cruise_out == pytest.approx(V_SET)
  # and it does not come back on from aEgo alone
  for _ in range(6):
    assert not tick(c, a_target=0.01, a_ego=-0.3)


def test_show_set_flash_suppresses_and_resets_onset():
  c = csc()
  assert not tick(c)
  assert not tick(c)
  assert not tick(c, show_set=True)     # stalk tap flash on the third tick: suppressed, onset reset
  assert c.v_cruise_out == pytest.approx(V_SET)
  assert not tick(c)
  assert not tick(c)
  assert tick(c)                        # needs three fresh ticks
  assert not tick(c, show_set=True)     # flash while showing: off immediately
  assert c.v_cruise_out == pytest.approx(V_SET)


def test_release_resets_display_state():
  c = csc()
  for _ in range(3):
    tick(c)
  assert c._display_showing
  c._release(True, DT_MDL)
  assert not c._display_showing and c._display_onset_s == 0.0
  assert not tick(c)
  assert not tick(c)
  assert tick(c)


def test_resolve_display_does_not_touch_braking_state():
  c = csc()
  c.a_curve = -0.8
  before = (c.a_curve, c.v_envelope_target, c.curve_ahead, c.envelope_limiting, c.control_active)
  seq = [-0.5, -0.5, -0.5, 0.02, -0.5, 0.02]
  for a in seq:
    tick(c, a_target=a, a_ego=-0.2)
    assert (c.a_curve, c.v_envelope_target, c.curve_ahead, c.envelope_limiting, c.control_active) == before
  assert DISPLAY_BRAKE_ACCEL == -0.05
