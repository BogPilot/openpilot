"""Golden replay, planner side: closed loop through the LongitudinalPlanner, LongControl and the AP1 CarController (synthetic
inputs, golden_replay_harness.py), with radarState pinned to the golden one. Every recorded field must match bit for bit:
longitudinalPlan aTarget / shouldStop / source / fcw / allowThrottle / hasLead, every bogpilotPlan field, LongControl and
CarController accel, the packed DAS_control frame, the ego trajectory and, on the Pre-AP regen plant, what was requested and
delivered.

Needs the native msgq/acados build (AGNOS). A failure here is a behavior change: find the root cause, do not re-record."""
import pytest

from openpilot.selfdrive.controls.tests.golden_replay_harness import SCENARIOS, diff_channels, golden_path, load_golden, run_scenario

CHANNELS = ("inputs", "plan", "bp", "ctrl", "plant")   # "plant": regen plant runs only (requested / regen floor / delivered)


def test_every_scenario_has_a_golden_file():
  on_disk = {p.name[:-len(".json.xz")] for p in golden_path("x").parent.glob("*.json.xz")}
  assert on_disk == set(SCENARIOS)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_planner_golden_replay(name):
  golden = load_golden(name)
  fresh = run_scenario(SCENARIOS[name], pinned_radar=golden["radar"])
  assert (fresh["ticks"], fresh["frames"]) == (golden["ticks"], golden["frames"])
  diffs = diff_channels(golden, fresh, CHANNELS)
  assert not diffs, "\n".join(diffs[:40])
