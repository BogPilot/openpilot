"""Invariants for no-lead downhill regen-only speed-hold shaping."""
from __future__ import annotations

import types
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.downhill_regen import (
  DOWNHILL_OVERSPEED_BOUND,
  DOWNHILL_OVERSPEED_FULL,
  DOWNHILL_REGEN_MARGIN,
  downhill_cruise_target,
)

CP = types.SimpleNamespace(steerRatio=15.0, wheelbase=2.96)


def test_downhill_hold_respects_regen_cap_within_overspeed_bound():
  """Within DOWNHILL_OVERSPEED_BOUND, no-lead downhill speed hold never exceeds regen cap with margin."""
  for cap in (0.15, 0.30, 0.50, 0.90):
    for over in (0.10, 0.25, 0.50, 1.00, DOWNHILL_OVERSPEED_BOUND):
      err, _ = downhill_cruise_target(over, cap)
      assert err >= -DOWNHILL_REGEN_MARGIN * cap - 1e-9
      assert err <= 0.0


def test_downhill_hold_never_limits_needed_braking_above_full_bound():
  """At or above DOWNHILL_OVERSPEED_FULL, full cruise braking floor (friction allowed) is always reachable."""
  a = 0.0
  for _ in range(80):
    a = lp.get_cruise_accel(False, 20.0, 20.0 + DOWNHILL_OVERSPEED_FULL, a, 0.0, CP, DT_MDL,
                            -0.3, True, (-0.875, 1.0), ap1_shape=True, above_set=True, downhill_regen_cap=0.15)
  assert a == pytest.approx(-0.875, abs=1e-6)


def test_downhill_hold_inactive_when_cap_is_none():
  """When downhill_regen_cap is None (lead, curve, set drop, stop, driver pedal), get_cruise_accel is unchanged."""
  a = 0.0
  for _ in range(40):
    a = lp.get_cruise_accel(False, 20.0, 21.0, a, 0.0, CP, DT_MDL,
                            -0.3, True, (-0.875, 1.0), ap1_shape=True, above_set=True, downhill_regen_cap=None)
  assert a == pytest.approx(-0.875, abs=1e-6)

