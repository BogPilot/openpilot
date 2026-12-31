"""Gas-release seed rule, the -1.0 drive-release blend and the brake latency guard (synthetic, no panda)."""
from unittest import mock

import pytest

from opendbc.car import DT_CTRL, structs
from opendbc.car.tesla_ap1 import actuator_plan, long_smooth, tesla_tuning
from opendbc.car.tesla_ap1.long_smooth import (AP1_BRAKE_ALLOWANCE_SHALLOW_S, AP1_BRAKE_ALLOWANCE_STRONG_S, AP1_BRAKE_LATENCY_MAX_S,
                                               AP1_STANDSTILL_ENGAGE_ACCEL, Ap1AccelSmoother, Ap1BrakeLatencyGuard, ap1_brake_allowance)

V = 15.0
LIMIT_FRAMES = round(AP1_BRAKE_LATENCY_MAX_S / DT_CTRL)


def _press(s, a_ego, n=20):
  for _ in range(n):
    s.update(0.8, True, V, gas_neutral=True, a_ego=a_ego)


def _with_guard(s, g, target, active=True, **kw):
  out = s.update(target, active, V, **kw)
  sent = g.update(target, out, active and not kw.get("gas_neutral", False))
  if g.clamped:
    s.cap_last(sent)
  return sent


def test_allowance_scales_from_shallow_to_strong():
  assert AP1_BRAKE_ALLOWANCE_SHALLOW_S == pytest.approx(0.45)
  assert AP1_BRAKE_ALLOWANCE_STRONG_S == pytest.approx(0.12)
  assert AP1_BRAKE_LATENCY_MAX_S == pytest.approx(0.12)
  assert ap1_brake_allowance(0.0) == pytest.approx(0.45)
  assert ap1_brake_allowance(-0.5) == pytest.approx(0.16125)
  assert ap1_brake_allowance(-1.0) == pytest.approx(0.12)
  assert ap1_brake_allowance(-1.5) == pytest.approx(0.12)
  assert LIMIT_FRAMES == 12


@pytest.mark.parametrize("target", [-0.05, -0.4, -0.8, -1.2, -1.9])
def test_gas_release_into_braking_plan_never_sends_positive(target):
  s = Ap1AccelSmoother()
  _press(s, 1.2)
  out = [s.update(target, True, V) for _ in range(100)]
  assert max(out) <= 0.0
  assert out[0] >= -0.1 or target < long_smooth.AP1_BRAKE_URGENT_ACCEL   # starts at 0, not a step to the plan


@pytest.mark.parametrize("target", [0.5, 1.5])
def test_gas_release_into_positive_plan_keeps_the_seed(target):
  s = Ap1AccelSmoother()
  _press(s, 1.2)
  assert s.update(target, True, V) > 1.1


def test_gas_release_into_zero_plan_drops_the_seed():
  s = Ap1AccelSmoother()
  _press(s, 1.2)
  assert s.update(0.0, True, V) == 0.0


def test_cold_engage_on_throttle_into_braking_plan_starts_from_zero():
  s = Ap1AccelSmoother()
  assert s.update(-0.6, True, V, a_ego=1.0) <= 0.0
  s = Ap1AccelSmoother()
  assert s.update(0.2, True, V, a_ego=1.0) > 0.9      # positive plan: unchanged cold-engage start


def _time_to(start, target, n=300):
  s = Ap1AccelSmoother()
  s.update(start, True, V)
  for i in range(n):
    if s.update(target, True, V) <= target + 0.005:
      return (i + 1) * DT_CTRL
  return None


def test_no_timing_jump_at_minus_one():
  for start in (0.5, 1.0, 1.5, 2.0):
    t = [_time_to(start, -1.0 + d) for d in (0.01, 0.0, -0.01)]
    assert max(t) - min(t) <= 0.03 + 1e-9, (start, t)


def test_deeper_request_is_never_reached_later_through_the_blend():
  for start in (0.5, 1.0, 1.5):
    times = [_time_to(start, -0.5 - 0.02 * k) for k in range(26)]        # -0.5 .. -1.0
    times += [_time_to(start, -1.0 - 0.02 * k) for k in range(1, 26)]    # .. -1.5
    for a, b in zip(times[:-1], times[1:], strict=True):
      assert b <= a + 0.02 + 1e-9, (start, times)


def test_guard_passes_allowance_frames_then_holds_zero():
  g = Ap1BrakeLatencyGuard()
  out = [g.update(-1.0, 0.8, True) for _ in range(30)]
  assert out[:LIMIT_FRAMES] == [0.8] * LIMIT_FRAMES
  assert out[LIMIT_FRAMES:] == [0.0] * (30 - LIMIT_FRAMES)
  assert g.fire_count == 1 and g.clamped_frames == 30 - LIMIT_FRAMES


def test_guard_short_overlap_does_not_fire():
  g = Ap1BrakeLatencyGuard()
  for _ in range(LIMIT_FRAMES):
    assert g.update(-0.3, 0.5, True) == 0.5
  assert g.update(0.1, 0.5, True) == 0.5
  assert g.fire_count == 0 and not g.engaged


@pytest.mark.parametrize("request_, out, active", [(0.0, 0.8, True), (0.3, 0.8, True), (-0.5, 0.0, True),
                                                   (-0.5, -0.2, True), (-0.5, 0.8, False)])
def test_guard_ignores_frames_without_overlap(request_, out, active):
  g = Ap1BrakeLatencyGuard()
  for _ in range(50):
    assert g.update(request_, out, active) == out
  assert g.fire_count == 0 and g.clamped_frames == 0


def test_guard_counts_each_event_and_logs_once_per_event():
  g = Ap1BrakeLatencyGuard()
  with mock.patch.object(long_smooth.carlog, "warning") as warn:
    for _ in range(2):
      for _ in range(30):
        g.update(-0.5, 0.8, True)
      g.update(-0.5, 0.8, False)          # long inactive ends the event
    for _ in range(30):
      g.update(-0.5, 0.8, True)
  assert g.fire_count == 3 and warn.call_count == 3
  assert "brake latency guard" in warn.call_args[0][0]


def test_guard_resets_on_inactive_and_reset():
  g = Ap1BrakeLatencyGuard()
  for _ in range(LIMIT_FRAMES):
    g.update(-0.5, 0.8, True)
  g.update(-0.5, 0.8, False)
  for _ in range(LIMIT_FRAMES):
    assert g.update(-0.5, 0.8, True) == 0.8
  g.reset()
  assert g.overlap_s == 0.0 and not g.engaged and not g.clamped


def test_smoother_exits_positive_within_deadline_without_guard_cutoff():
  s, g = Ap1AccelSmoother(), Ap1BrakeLatencyGuard()
  s.update(1.5, True, V)
  sent = [_with_guard(s, g, -1.0) for _ in range(150)]
  pos = sum(1 for a in sent if a > 0.0)
  assert pos <= LIMIT_FRAMES
  assert g.fire_count == 0                                     # deadline built into rate: no abrupt cutoff
  after = sent[LIMIT_FRAMES:]
  assert max(after) <= 0.0                                     # no drive torque comes back
  assert min(after) >= -1.0 - 1e-6 and after[-1] == pytest.approx(-1.0, abs=0.01)
  assert after[1] - after[0] >= -0.05                          # regen still ramps in from 0, no regen step


def test_guard_deepening_agrees_with_smoother():
  s, g = Ap1AccelSmoother(), Ap1BrakeLatencyGuard()
  s.update(1.5, True, V)
  for _ in range(25):
    _with_guard(s, g, -0.05)
  for _ in range(50):
    _with_guard(s, g, -1.5)
  assert g.fire_count == 0


def test_cap_last_only_lowers():
  s = Ap1AccelSmoother()
  s.update(1.0, True, V)
  s.cap_last(2.0)
  assert s.last == 1.0
  s.cap_last(0.0)
  assert s.last == 0.0 and s.neg_frac == 0.0 and s.release_j == 0.0
  Ap1AccelSmoother().cap_last(0.0)                             # no state yet: nothing to cap


def test_standby_accel_min_stays_inside_panda_floor():
  assert actuator_plan.AP1_STANDBY_ACCEL_FLOOR == -1.5
  assert actuator_plan.AP1_STANDBY_ACCEL_FLOOR <= actuator_plan.AP1_STANDBY_ACCEL_MIN <= 0.0
  assert AP1_STANDSTILL_ENGAGE_ACCEL >= actuator_plan.AP1_STANDBY_ACCEL_FLOOR
  row = next(r for r in tesla_tuning.ROWS if r.key == "AP1StandbyAccelMin")
  assert row.lo >= actuator_plan.AP1_STANDBY_ACCEL_FLOOR
  assert row.clamp(-2.5) == actuator_plan.AP1_STANDBY_ACCEL_FLOOR
  # DBC packing: raw = (a + 15) / 0.04; the panda floor is raw 337 (-1.52).
  assert int((actuator_plan.AP1_STANDBY_ACCEL_FLOOR + 15.0) / 0.04) >= 337


def _controller_run(plan, gas_frames=()):
  from collections import deque
  from types import SimpleNamespace
  from opendbc.car.tesla_ap1.tests.ap1_harness import decode, make_controller
  ctl = make_controller(long=True, raw=True)
  ctl.cluster = None
  rows = []
  for i, a in enumerate(plan):
    gas = i in gas_frames
    CC = structs.CarControl()
    CC.enabled = True
    CC.latActive = True
    CC.longActive = not gas
    CC.actuators.accel = a
    CS = SimpleNamespace(
      out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=V, gasPressed=gas, standstill=False, aEgo=1.2 if gas else 0.0),
      steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE",
      acc_state=4, das_control_counters=deque([i % 8]), msg_stw_actn_req={}, cluster_stock={},
    )
    _, can = ctl.update(CC, CS, i * 10_000_000)
    wire = [decode(m[0], bytes(m[1]))[1] for m in can if m[0] == 0x2b9]
    rows.append((a, wire[0]["DAS_accelMax"], gas))
  return ctl, rows


def _longest_overlap(rows):
  best = run = 0
  for req, acc_max, gas in rows:
    run = run + 1 if (not gas and req < 0.0 and acc_max > 0.02) else 0
    best = max(best, run)
  return best


def test_controller_lift_from_strong_drive_into_braking_is_bounded():
  ctl, rows = _controller_run([1.5] * 150 + [-0.4] * 100)
  assert _longest_overlap(rows) <= round(ap1_brake_allowance(-0.4) / DT_CTRL)
  assert ctl.ap1_brake_guard.fire_count == 0
  ctl2, rows2 = _controller_run([1.5] * 150 + [-0.5] * 100)
  assert _longest_overlap(rows2) <= round(ap1_brake_allowance(-0.5) / DT_CTRL)
  assert ctl2.ap1_brake_guard.fire_count == 0
  ctl3, rows3 = _controller_run([1.5] * 150 + [-1.0] * 100)
  assert _longest_overlap(rows3) <= LIMIT_FRAMES
  assert ctl3.ap1_brake_guard.fire_count == 0


def test_controller_gas_release_into_braking_has_no_overlap():
  ctl, rows = _controller_run([0.5] * 50 + [-0.8] * 100, gas_frames=set(range(20, 50)))
  assert _longest_overlap(rows) == 0
  assert ctl.ap1_brake_guard.fire_count == 0
