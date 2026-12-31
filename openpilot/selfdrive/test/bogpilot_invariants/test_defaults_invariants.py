"""Standing shipping defaults invariants (bp-alpha-csc)."""
from __future__ import annotations

import pytest

from openpilot.selfdrive.controls.lib.curve_speed_planner import CURVE_TARGET_SPEED_INCREASE
from openpilot.selfdrive.controls.lib.stop_hold import STOP_HOLD_DEFAULT_S
from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULTS
from openpilot.selfdrive.ui.bogpilot.tesla_start_values import PROFILE_NAMES


def test_default_deceleration_profile_is_eco_plus():
  """Eco+ must be the DecelerationProfile default on legacy Tesla."""
  # PROFILE_NAMES['DecelerationProfile'] = ('Standard', 'Eco', 'Eco+')
  assert PROFILE_NAMES["DecelerationProfile"] == ("Standard", "Eco", "Eco+")
  # Legacy Tesla AP1/AP2/Pre-AP start value for DecelerationProfile must resolve to Eco+ (index 2)
  from openpilot.common.bogpilot_ap1_profile import AP1_FILE_TOGGLE_PROFILE, AP1_PARAM_PROFILE
  val = AP1_FILE_TOGGLE_PROFILE.get("DecelerationProfile", AP1_PARAM_PROFILE.get("DecelerationProfile"))
  assert str(val) == "2", f"Expected Eco+ ('2') in AP1 default profile, got {val!r}"


def test_default_curve_target_speed_increase_is_0_pct():
  """Increase Curve Target Speed must default to 0%."""
  assert CURVE_TARGET_SPEED_INCREASE == pytest.approx(0.0, abs=1e-6)


def test_default_stop_hold_is_0_00_s():
  """Stop Hold must default to 0.00 s (Off)."""
  assert STOP_HOLD_DEFAULT_S == pytest.approx(0.0, abs=1e-6)
  assert DEFAULTS["NudgelessLaneChange"] == "0"
  assert DEFAULTS["LaneChangeTime"] == "1.5"
