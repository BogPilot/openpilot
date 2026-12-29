"""Regression tests for post-lead brake release and positive-only anti-windup on legacy Teslas.

When lead MPC or e2e wins min() with deep braking, a_cruise must not inherit that negative acceleration: otherwise, once
the lead relaxes, leaves the lane, or vanishes, a_cruise unwinds at cruise jerk (~0.5 m/s^3 on AP1) and keeps braking for
seconds. Anti-windup still caps positive a_cruise at max(0.0, output_a_target) so down-taps while e2e or a lead holds
low acceleration respond at once, and post-release acceleration ramps smoothly up from 0.0 without a positive step.
"""
import pytest

from opendbc.car.tesla_ap1.interface import CarInterface as Ap1Interface
from openpilot.selfdrive.controls.lib.ap1_planning import AP1, PREAP
from openpilot.selfdrive.controls.tests.golden_replay_harness import SCENARIOS, run_scenario
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs, planner, road

MPH = 0.44704


def _cp(fp):
  cp = Ap1Interface.get_non_essential_params(fp)
  cp.openpilotLongitudinalControl = True
  return cp


@pytest.mark.parametrize("fp", [AP1, PREAP])
def test_deep_lead_braking_never_pulls_a_cruise_negative(fp):
  """While another candidate brakes hard, a_cruise is floored at 0.0 (never inherits negative braking)."""
  p = planner(_cp(fp))
  for _ in range(20):
    p.update(SM(msgs(15.0, 25.0, 0.0, road(), a_ego=0.5)))
  assert p.a_cruise > 0.2
  for _ in range(15):
    p.update(SM(msgs(15.0, 25.0, 0.0, road(), experimental=True, e2e_accel=-3.2)))
    assert p.output_a_target <= -3.0
    assert p.a_cruise == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("fp", [AP1, PREAP])
def test_post_brake_release_does_not_linger_or_step_positive(fp):
  """Once a deep-braking candidate relaxes, output releases promptly and ramps smoothly from 0.0 (no positive step)."""
  p = planner(_cp(fp))
  for _ in range(15):
    p.update(SM(msgs(15.0, 25.0, 0.0, road(), experimental=True, e2e_accel=-3.2)))
  assert p.output_a_target <= -3.0
  assert p.a_cruise == pytest.approx(0.0, abs=1e-6)
  p.update(SM(msgs(15.0, 25.0, 0.0, road(), experimental=True, e2e_accel=1.0)))
  assert p.output_a_target >= 0.0
  assert p.output_a_target < 0.25


def test_down_tap_while_lead_or_e2e_braking_has_no_positive_windup():
  """Even while e2e/lead is braking, a_cruise stays at 0.0 (not wound up positive) so a down-tap brakes at once."""
  p = planner()
  for _ in range(25):
    p.update(SM(msgs(23.5 * MPH, 30.0 * MPH, 0.0, road(), experimental=True, e2e_accel=-0.5)))
  assert p.a_cruise == pytest.approx(0.0, abs=1e-6)
  p.update(SM(msgs(23.5 * MPH, 20.0 * MPH, 0.0, road(), experimental=True, e2e_accel=0.5)))
  assert p.output_a_target < 0.0


def test_curve_or_downtap_a_cruise_preserved_under_deeper_braking():
  """If a_cruise is already negative on its own (down-tap / curve), deeper braking does not drag it further down."""
  p = planner()
  for _ in range(15):
    p.update(SM(msgs(25.0, 20.0, 0.0, road(), experimental=False)))
  assert p.a_cruise < -0.4
  a_before = float(p.a_cruise)
  p.update(SM(msgs(25.0, 20.0, 0.0, road(), experimental=True, e2e_accel=-3.2)))
  assert p.output_a_target <= -3.0
  assert p.a_cruise >= a_before - 0.15


def test_scenario_lead_relaxing_disengage_reengage_lead_braking():
  """disengage_reengage_lead_braking: lead settles at 10 m/s; braking must not linger down to 3.8 m/s."""
  rec = run_scenario(SCENARIOS["disengage_reengage_lead_braking"])
  v_end = rec["inputs"]["v_ego"][-1]
  assert v_end > 8.5, f"lingering post-lead braking dragged v_end down to {v_end:.2f} m/s"
  assert sum(1 for s in rec["plan"]["source"][170:260] if s == 1) >= 85


@pytest.mark.parametrize("name", ["red_light_force_stop", "red_light_force_stop_preap"])
def test_scenario_lead_leaving_lane_red_light_force_stop(name):
  """red_light_force_stop: lead turns out of lane; car stops cleanly before 120 m line without early stop + creep."""
  rec = run_scenario(SCENARIOS[name])
  v_end = rec["inputs"]["v_ego"][-1]
  s_end = rec["inputs"]["ego_s"][-1]
  assert v_end < 0.05, f"{name} ended creeping at {v_end:.2f} m/s"
  assert 100.0 < s_end < 120.0, f"{name} unexpected stop position {s_end:.2f} m"


@pytest.mark.parametrize("name", ["stopped_lead_15m_from_15ms", "stopped_lead_15m_from_15ms_preap"])
def test_scenario_lead_vanishing_stopped_lead_15m_from_15ms(name):
  """stopped_lead_15m_from_15ms: after the lead vanishes, braking releases promptly and never drags v_ego to 0."""
  rec = run_scenario(SCENARIOS[name])
  v_min = min(rec["inputs"]["v_ego"])
  v_end = rec["inputs"]["v_ego"][-1]
  assert v_min > 6.0, f"{name} lingering braking dragged v_min down to {v_min:.2f} m/s"
  assert v_end > 14.0, f"{name} slow recovery left v_end at {v_end:.2f} m/s"
