"""Golden replay, radard side: RadarD alone, fed the golden ego trajectory and the same synthetic modelV2 / radarTracks
(golden_replay_harness.py). radarState leadOne / leadTwo must match the golden file bit for bit on every tick.

Needs the native msgq build (AGNOS). A failure here is a behavior change: find the root cause, do not re-record."""
import pytest

from openpilot.selfdrive.controls.tests.golden_replay_harness import SCENARIOS, diff_channels, load_golden, run_radard_replay


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_radard_golden_replay(name):
  golden = load_golden(name)
  fresh = run_radard_replay(SCENARIOS[name], golden["inputs"])
  diffs = diff_channels(golden, fresh, ("radar",))
  assert not diffs, "\n".join(diffs[:40])
