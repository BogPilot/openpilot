"""Docs drift check: ensure docs/tesla/DIVERGENCES.md matches key longitudinal constants and rules."""
from pathlib import Path

from openpilot.selfdrive.controls.lib.curve_speed_planner import A_FRICTION_CAP

ROOT = Path(__file__).resolve().parents[4]
DIV_PATH = ROOT / "docs/tesla/DIVERGENCES.md"
LP_PATH = ROOT / "openpilot/selfdrive/controls/lib/longitudinal_planner.py"
LS_PATH = ROOT / "opendbc_repo/opendbc/car/tesla_ap1/long_smooth.py"


def test_divergences_matches_csc_cap_arbiter_and_bypass_rules():
  div = DIV_PATH.read_text()
  lp = LP_PATH.read_text()
  ls = LS_PATH.read_text()

  assert f"{A_FRICTION_CAP:.1f}" in div
  assert "plain_min(" in lp
  assert "plain_min" in div
  assert "elif urgent or (lead_braking and target <= self.hard_brake):" in ls
  assert "lead_braking" in div
  assert "CorroboratedBrakeTau" in div
