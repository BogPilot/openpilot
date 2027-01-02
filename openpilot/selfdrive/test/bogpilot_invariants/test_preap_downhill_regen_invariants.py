"""Pre-AP no-lead downhill regen hold invariants (pure functions, no planner construction)."""
from __future__ import annotations

import inspect
import types

import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.ap1_planning import Ap1Planning
from openpilot.selfdrive.controls.lib.downhill_regen import (
  DOWNHILL_OVERSPEED_BOUND,
  DOWNHILL_OVERSPEED_FULL,
  DOWNHILL_REGEN_MARGIN,
  DownhillHoldGate,
  downhill_cruise_target,
)

CP = types.SimpleNamespace(steerRatio=15.0, wheelbase=2.96)


def _plan(fp, long=True):
  return Ap1Planning(types.SimpleNamespace(carFingerprint=fp, openpilotLongitudinalControl=long), DT_MDL)


def _preap_cap():
  from opendbc.car.tesla_ap1.preap.vdas_constants import REGEN_MAX
  return -float(REGEN_MAX)


def test_preap_downhill_platform_and_cap_is_the_pedal_regen_limit():
  p = _plan("TESLA_PREAP_MODELS")
  assert p.active is False and p.downhill_hold_platform is True
  assert p.preap_downhill_regen_cap() == pytest.approx(_preap_cap())
  assert _plan("TESLA_PREAP_MODELS", long=False).downhill_hold_platform is False
  for fp in ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_AP2_MODELX"):
    a = _plan(fp)
    assert a.active is True and a.downhill_hold_platform is True
    assert a.preap_downhill_regen_cap() is None   # AP1/AP2 keep their own regen estimator
  assert _plan("HONDA_CIVIC").downhill_hold_platform is False


def test_preap_downhill_hold_respects_pedal_regen_limit_within_overspeed_bound():
  cap = _preap_cap()
  for over in (0.10, 0.25, 0.50, 1.00, DOWNHILL_OVERSPEED_BOUND):
    err, _ = downhill_cruise_target(over, cap)
    assert -DOWNHILL_REGEN_MARGIN * cap - 1e-9 <= err <= 0.0


def test_preap_downhill_hold_applies_without_ap1_shaping_and_is_gentler():
  cap = _preap_cap()
  a_hold = a_stock = 0.0
  for _ in range(40):
    a_hold = lp.get_cruise_accel(False, 20.0, 21.0, a_hold, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                                 ap1_shape=False, above_set=True, downhill_regen_cap=cap)
    a_stock = lp.get_cruise_accel(False, 20.0, 21.0, a_stock, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                                  ap1_shape=False, above_set=True, downhill_regen_cap=None)
  assert a_hold > a_stock + 1e-4
  assert a_hold >= -DOWNHILL_REGEN_MARGIN * cap - 1e-6


def test_preap_downhill_hold_never_limits_needed_braking_above_full_bound():
  a_hold = a_stock = 0.0
  for _ in range(80):
    a_hold = lp.get_cruise_accel(False, 20.0, 20.0 + DOWNHILL_OVERSPEED_FULL, a_hold, 0.0, CP, DT_MDL, -0.3, True,
                                 (-0.875, 1.0), ap1_shape=False, above_set=True, downhill_regen_cap=_preap_cap())
    a_stock = lp.get_cruise_accel(False, 20.0, 20.0 + DOWNHILL_OVERSPEED_FULL, a_stock, 0.0, CP, DT_MDL, -0.3, True,
                                  (-0.875, 1.0), ap1_shape=False, above_set=True, downhill_regen_cap=None)
  assert a_hold == pytest.approx(a_stock, abs=1e-9)


def test_preap_below_set_cruise_law_unchanged():
  """Below the set speed Pre-AP keeps the stock cruise law (no AP1 softer shaping, no hold)."""
  a = b = 0.0
  for _ in range(40):
    a = lp.get_cruise_accel(False, 21.0, 20.0, a, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                            ap1_shape=False, above_set=False, downhill_regen_cap=_preap_cap())
    b = lp.get_cruise_accel(False, 21.0, 20.0, b, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                            ap1_shape=False, above_set=False, downhill_regen_cap=None)
  assert a == b


def test_preap_planner_keeps_every_downhill_guard():
  src = inspect.getsource(lp.LongitudinalPlanner)
  i = src.index("downhill_eligible = (")
  block = src[i:src.index("\n    )", i)]
  for guard in ("self.ap1_plan.downhill_hold_platform", "not experimental", "not reset_state",
                "not lead_present(sm['radarState'].leadOne)", "self.curve_speed.a_curve is None",
                "forceDecel", "v_cruise >= v_set_before_stop", "not cs.gasPressed", "not cs.brakePressed",
                "not cs.standstill"):
    assert guard in block, guard


def test_downhill_gate_disarms_on_lead_or_ineligible_same_tick():
  g = DownhillHoldGate()
  for _ in range(25):
    g.update(20.0, 20.0, eligible=True, dt=0.05)
  assert g.update(20.0, 20.5, eligible=True, dt=0.05) is True
  assert g.update(20.0, 20.5, eligible=False, dt=0.05) is False
  assert g.armed is False
