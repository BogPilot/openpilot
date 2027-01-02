"""Lane Change & ALC (Automatic Lane Change) standing safety invariants (bp-alpha-csc)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib import phase3_lanechange as p3lc
from openpilot.selfdrive.controls.lib.desire_helper import (
  LANE_CHANGE_SPEED_MIN,
  DesireHelper,
)
from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULTS
from openpilot.selfdrive.ui.bogpilot.phase3_lanechange import display_bool

from .conftest import FakeParamsStore

LaneChangeState = log.LaneChangeState


def _cs(*, v_mph: float = 45.0, left: bool = False, right: bool = False,
        pressed: bool = False, torque: float = 0.0, ap1_yield: bool = False,
        standstill: bool = False, left_bsm: bool = False, right_bsm: bool = False):
  return SimpleNamespace(
    vEgo=v_mph * CV.MPH_TO_MS,
    leftBlinker=left,
    rightBlinker=right,
    steeringPressed=pressed,
    steeringTorque=torque,
    ap1DriverYield=ap1_yield,
    standstill=standstill,
    leftBlindspot=left_bsm,
    rightBlindspot=right_bsm,
  )


def _helper_with_store(store: FakeParamsStore) -> DesireHelper:
  dh = DesireHelper()
  dh.lane_change_settings = p3lc.LaneChangeSettingsReader(store=store)
  return dh


def _start_left_lane_change(dh: DesireHelper) -> None:
  # Prime blinker off
  dh.update(_cs(v_mph=45.0, left=False), lateral_active=True, lane_change_prob=0.5)
  # Blinker on + positive left nudge torque -> enters laneChangeStarting
  dh.update(_cs(v_mph=45.0, left=True, pressed=False, torque=0.0), lateral_active=True, lane_change_prob=0.5)
  dh.update(_cs(v_mph=45.0, left=True, pressed=True, torque=2.5), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting
  assert dh.desire == log.Desire.laneChangeLeft


def test_lc_driver_override_ap1_driver_yield_cancels_and_blocks_rearm():
  """ap1DriverYield during laneChangeStarting must cancel the lane change
  immediately and block re-arm until the blinker is cycled."""
  store = FakeParamsStore({"Phase3LaneChangeEnabled": "1", "LaneChanges": "1", "NudgelessLaneChange": "1", "LaneChangeTime": "0.5"})
  dh = _helper_with_store(store)
  _start_left_lane_change(dh)

  # Driver yields / overrides AP1 steering while blinker remains on
  dh.update(_cs(v_mph=41.0, left=True, pressed=True, torque=-3.8, ap1_yield=True),
            lateral_active=True, lane_change_prob=0.6)
  assert dh.lane_change_state == LaneChangeState.off, "ap1DriverYield must cancel laneChangeStarting"
  assert dh.desire == log.Desire.none

  # Driver eases off wheel while blinker is still on: must NOT re-arm automatically
  for _ in range(30):
    dh.update(_cs(v_mph=41.0, left=True, pressed=False, torque=0.0, ap1_yield=False),
              lateral_active=True, lane_change_prob=0.6)
    assert dh.lane_change_state != LaneChangeState.laneChangeStarting, "Must not re-arm until blinker is cycled"


def test_lc_driver_override_opposing_torque_cancels_and_blocks_rearm():
  """Opposing steering torque (steeringPressed + right torque during left lane change)
  must cancel the lane change immediately and block re-arm until blinker is cycled."""
  store = FakeParamsStore({"Phase3LaneChangeEnabled": "1", "LaneChanges": "1", "NudgelessLaneChange": "0"})
  dh = _helper_with_store(store)
  _start_left_lane_change(dh)

  # Driver steers right against the left lane change (-3.4 Nm)
  dh.update(_cs(v_mph=41.0, left=True, pressed=True, torque=-3.4),
            lateral_active=True, lane_change_prob=0.6)
  assert dh.lane_change_state == LaneChangeState.off, "Opposing torque must cancel laneChangeStarting"
  assert dh.desire == log.Desire.none

  # After easing off, must stay cancelled while blinker stays on
  for _ in range(10):
    dh.update(_cs(v_mph=41.0, left=True, pressed=False, torque=0.0),
              lateral_active=True, lane_change_prob=0.6)
    assert dh.lane_change_state == LaneChangeState.off


def test_lc_alc_off_by_default_fresh_install():
  """ALC (NudgelessLaneChange) must be OFF by default on fresh installs."""
  assert DEFAULTS["NudgelessLaneChange"] == "0"
  store = FakeParamsStore({})
  cfg = p3lc.read_settings(store)
  assert cfg.nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False


def test_lc_alc_off_after_migrating_097_params():
  """Migrating 0.9.7 params with a dormant NudgelessLaneChange='1' (unadopted)
  must keep ALC OFF until the user explicitly enables it."""
  store = FakeParamsStore({"NudgelessLaneChange": "1", "LaneChangeTime": "1.0"})
  cfg = p3lc.read_settings(store)
  assert cfg.nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False


def test_lc_settings_adoption_never_silently_wakes_dormant_alc():
  """If the UI displays Automatic Lane Changes as OFF (dormant 0.9.7 param),
  editing a DIFFERENT row in Lane Changes must NEVER silently turn ALC ON."""
  store = FakeParamsStore({"NudgelessLaneChange": "1", "LaneChangeTime": "1.0"})
  assert display_bool(store, "NudgelessLaneChange") is False
  assert p3lc.read_settings(store).nudgeless is False

  # User changes a completely different row (One Lane Change per signal)
  p3lc.configure(store, "OneLaneChange", "1")

  assert p3lc.read_settings(store).nudgeless is False, (
    "Editing an unrelated Lane Changes row silently woke dormant NudgelessLaneChange='1'!"
  )


def test_lc_stock_nudge_needs_torque_and_20mph_min():
  """Stock nudge lane change requires driver torque in blinker direction and
  has a 20 mph minimum speed."""
  assert LANE_CHANGE_SPEED_MIN == pytest.approx(20.0 * CV.MPH_TO_MS, abs=1e-6)
  store = FakeParamsStore({})
  dh = _helper_with_store(store)

  # Below 20 mph: blinker does not even enter preLaneChange
  dh.update(_cs(v_mph=18.0, left=False), lateral_active=True, lane_change_prob=0.5)
  dh.update(_cs(v_mph=18.0, left=True, pressed=True, torque=3.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.off

  # Above 20 mph without torque: stays in preLaneChange, does NOT start
  dh.update(_cs(v_mph=25.0, left=False), lateral_active=True, lane_change_prob=0.5)
  for _ in range(40):
    dh.update(_cs(v_mph=25.0, left=True, pressed=False, torque=0.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.preLaneChange

  # Applying torque in blinker direction starts the lane change
  dh.update(_cs(v_mph=25.0, left=True, pressed=True, torque=2.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting


def test_lc_alc_35mph_min_and_1p5s_default_delay():
  """ALC defaults to a 35 mph minimum speed and a 1.5 s delay when enabled."""
  assert DEFAULTS["MinimumLaneChangeSpeed"] == "35.0"
  assert DEFAULTS["LaneChangeTime"] == "1.5"
  assert p3lc.DEFAULT_MIN_SPEED == pytest.approx(35.0 * CV.MPH_TO_MS, abs=1e-6)

  store = FakeParamsStore({})
  p3lc.configure(store, "NudgelessLaneChange", "1")
  cfg = p3lc.read_settings(store)
  assert cfg.nudgeless is True
  assert cfg.minimum_speed == pytest.approx(35.0 * CV.MPH_TO_MS, abs=1e-3)
  assert cfg.delay == pytest.approx(1.5, abs=1e-3)


@pytest.mark.parametrize("setup", ["dormant", "alc_on", "min_speed_edited"])
@pytest.mark.parametrize("v_mph", [25.0, 30.0])
def test_lc_stock_nudge_keeps_20mph_min_after_lane_changes_rows_edited(setup, v_mph):
  """Stock nudge lane change keeps the 20 mph floor after ALC is turned on or the
  Minimum Lane Change Speed row is edited (35 mph applies only to ALC)."""
  store = FakeParamsStore({})
  if setup == "alc_on":
    p3lc.configure(store, "NudgelessLaneChange", "1")
  elif setup == "min_speed_edited":
    p3lc.configure(store, "MinimumLaneChangeSpeed", "35.0")
  cfg = p3lc.read_settings(store)
  if setup != "dormant":
    assert cfg.minimum_speed == pytest.approx(35.0 * CV.MPH_TO_MS, abs=1e-3)

  dh = _helper_with_store(store)
  dh.update(_cs(v_mph=v_mph, left=False), lateral_active=True, lane_change_prob=0.5)
  for _ in range(5):
    dh.update(_cs(v_mph=v_mph, left=True, pressed=True, torque=2.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.laneChangeStarting

  # Below the stock 20 mph floor the nudge still does not start, even after the rows are edited.
  dh = _helper_with_store(store)
  dh.update(_cs(v_mph=18.0, left=False), lateral_active=True, lane_change_prob=0.5)
  for _ in range(5):
    dh.update(_cs(v_mph=18.0, left=True, pressed=True, torque=2.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state == LaneChangeState.off


@pytest.mark.parametrize("v_mph", [25.0, 30.0])
def test_lc_alc_still_blocked_below_35mph_after_alc_on(v_mph):
  """Automatic (nudgeless) lane change keeps its 35 mph minimum."""
  store = FakeParamsStore({})
  p3lc.configure(store, "NudgelessLaneChange", "1")
  dh = _helper_with_store(store)
  dh.update(_cs(v_mph=v_mph, left=False), lateral_active=True, lane_change_prob=0.5)
  for _ in range(200):
    dh.update(_cs(v_mph=v_mph, left=True, pressed=False, torque=0.0), lateral_active=True, lane_change_prob=0.5)
  assert dh.lane_change_state != LaneChangeState.laneChangeStarting
