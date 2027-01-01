"""Pull-away relaxation of the lead-aware accel cap (Adaptive Accel Near Lead). Pure maths and state, no planner."""
import math

import pytest

from openpilot.selfdrive.controls.lib import lead_accel_cap as lac

DT = 0.05


def run(tracker, frames, t_follow=2.0):
  return [tracker.update(p, v, vl, al, t_follow) for (p, v, vl, al) in frames]


def pull(n, v=2.0, vl=6.0, al=1.0):
  return [(True, v, vl, al)] * n


def test_thresholds():
  assert lac.PULL_AWAY_SPEED_MARGIN == 0.3
  assert lac.PULL_AWAY_MIN_LEAD_ACCEL == 0.0
  assert lac.PULL_AWAY_CONFIRM_S == 0.3
  assert lac.LAUNCH_FLOOR == 0.8
  assert lac.FOLLOW_ACCEL[0] == 0.3   # the table itself is unchanged; the floor only applies while relaxed


def test_pull_away_relaxes_the_cap_only_after_the_confirm_window():
  tr = lac.PullAwayRelax(DT)
  out = run(tr, pull(6))
  assert out[:5] == [0.0] * 5            # 0.25 s: not yet confirmed
  assert out[5] > 0.0                   # 0.30 s: confirmed
  out += run(tr, pull(10))
  assert out[-1] == pytest.approx(1.0)  # fully relaxed after the ramp
  # close stopped lead at standstill: full cap is the 0.3 floor; relaxed, no cap at all
  assert lac.lead_accel_cap(1.6, 0.0, 5.0, 0.0, 2.0) == pytest.approx(0.3)
  assert lac.lead_accel_cap(1.6, 0.0, 5.0, 0.0, 2.0, relax=1.0) is None


def test_relaxed_launch_floor_is_raised_to_0_8_while_partially_relaxed():
  full = lac.lead_accel_cap(1.6, 0.0, 5.0, 0.0, 2.0)
  half = lac.lead_accel_cap(1.6, 0.0, 5.0, 0.0, 2.0, relax=0.5)
  assert full == pytest.approx(0.3)
  assert half == pytest.approx(1.6 * 0.5 + 0.8 * 0.5)


def test_lead_braking_during_pull_away_restores_full_strength_immediately():
  tr = lac.PullAwayRelax(DT)
  run(tr, pull(20))
  assert tr.relax == pytest.approx(1.0)
  assert tr.update(True, 4.0, 8.0, -0.05, 2.0) == 0.0
  assert tr.relax == 0.0 and tr.t_follow_floor is None


def test_closing_on_the_lead_restores_full_strength_immediately():
  tr = lac.PullAwayRelax(DT)
  run(tr, pull(20))
  assert tr.relax == pytest.approx(1.0)
  assert tr.update(True, 8.0, 7.0, 0.5, 2.0) == 0.0     # lead slower than the car
  run(tr, pull(20))
  assert tr.update(True, 8.0, 8.2, 0.5, 2.0) == 0.0     # lead faster, but not by more than the margin


def test_lead_levelling_off_keeps_relaxation_but_lead_lost_ends_it():
  tr = lac.PullAwayRelax(DT)
  run(tr, pull(20, al=0.0))
  assert tr.relax == pytest.approx(1.0)                 # aLead == 0 is "not slowing"
  assert tr.update(False, 2.0, 6.0, 1.0, 2.0) == 0.0


def test_single_noisy_frame_does_not_trigger():
  tr = lac.PullAwayRelax(DT)
  steady = (True, 10.0, 10.0, 0.0)
  frames = [steady] * 5 + [(True, 10.0, 12.0, 1.5)] + [steady] * 5 + [(True, 10.0, 12.0, 1.5)] * 3 + [steady]
  assert all(r == 0.0 for r in run(tr, frames))


def test_steady_lead_and_no_lead_never_relax():
  tr = lac.PullAwayRelax(DT)
  assert all(r == 0.0 for r in run(tr, [(True, 12.0, 12.0, 0.0)] * 100))
  assert all(r == 0.0 for r in run(tr, [(False, 0.0, 0.0, 0.0)] * 100))
  for relax in (0.0,):
    assert lac.lead_accel_cap(1.6, 3.0, 8.0, 3.0, 2.0, relax=relax) == lac.lead_accel_cap(1.6, 3.0, 8.0, 3.0, 2.0)


def test_bad_lead_accel_does_not_relax():
  tr = lac.PullAwayRelax(DT)
  assert all(r == 0.0 for r in run(tr, [(True, 2.0, 6.0, math.nan)] * 20))


def test_following_time_spring_back_does_not_reclamp_while_relaxed():
  tr = lac.PullAwayRelax(DT)
  # low speed: Human-Like Following shortens t_follow to 0.6, then it springs back to 2.0
  for tf in (0.6, 0.6, 0.6, 0.7, 0.8, 1.0, 1.2):
    tr.update(True, 3.0, 7.0, 1.0, tf)
  assert tr.relax > 0.0
  assert tr.t_follow_for_cap(2.0) == pytest.approx(0.6)
  tr.update(True, 8.0, 7.0, 1.0, 2.0)   # closing: full strength, current t_follow again
  assert tr.t_follow_for_cap(2.0) == pytest.approx(2.0)


def test_relaxed_cap_never_raises_the_ceiling_and_never_goes_negative():
  for relax in (0.0, 0.25, 0.5, 0.75, 1.0):
    for v in (0.0, 1.0, 5.0, 12.0, 25.0):
      for gap in (0.0, 3.0, 10.0, 40.0):
        for ceiling in (0.2, 0.9, 1.6, 2.0):
          cap = lac.lead_accel_cap(ceiling, v, gap, 0.0, 1.45, relax=relax)
          assert cap is None or 0.0 <= cap <= ceiling
          base = lac.lead_accel_cap(ceiling, v, gap, 0.0, 1.45)
          if base is not None and cap is not None:
            assert cap >= base - 1e-12   # relaxation only loosens the cap
