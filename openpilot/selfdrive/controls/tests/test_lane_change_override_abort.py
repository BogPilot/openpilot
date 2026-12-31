"""Regression tests: driver steering override aborts lane changes with zero retries until blinker cycles."""
from types import SimpleNamespace as NS

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.controls.lib.phase3_lanechange import LaneChangeSettings, OPPOSING_TORQUE_ABORT_NM

LCS = log.LaneChangeState
LCD = log.LaneChangeDirection


def _car(**kw):
  d = dict(
    vEgo=18.0,
    leftBlinker=False,
    rightBlinker=False,
    leftBlindspot=False,
    rightBlindspot=False,
    steeringPressed=False,
    steeringTorque=0.0,
    standstill=False,
    bogpilot=NS(ap1DriverYield=False, bsmWaiting=False),
  )
  if "ap1DriverYield" in kw:
    d["bogpilot"] = NS(ap1DriverYield=kw.pop("ap1DriverYield"), bsmWaiting=False)
  return NS(**(d | kw))


def _dh(settings: LaneChangeSettings) -> DesireHelper:
  dh = DesireHelper()
  dh.lane_change_settings = NS(read=lambda: settings)
  return dh


def test_ap1_driver_yield_aborts_starting_lane_change_with_zero_retries():
  """Reproduces the 40 mph ALC-left + 3x counter-steer sequence with steeringPressed=False.

  Before the fix, laneChangeStarting stayed latched through all 3 counter-steers and kept
  commanding left whenever the driver eased off. After the fix, the first ap1DriverYield
  aborts immediately to off and blocks re-arm until the blinker turns off and back on.
  """
  settings = LaneChangeSettings(enabled=True, nudgeless=True, delay=1.0, minimum_speed=15.6, one_per_signal=False)
  dh = _dh(settings)

  # 1.0 s cruising straight, no blinker
  for _ in range(20):
    dh.update(_car(vEgo=18.8), True, 0.0, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.off

  # Left blinker on: enters preLaneChange and starts after 1.0 s ALC delay (20 frames at 20 Hz)
  started_frame = None
  for i in range(25):
    dh.update(_car(vEgo=18.2, leftBlinker=True), True, 0.1, model=None, model_valid=True)
    if dh.lane_change_state == LCS.laneChangeStarting and started_frame is None:
      started_frame = i
  assert started_frame is not None
  assert dh.lane_change_state == LCS.laneChangeStarting
  assert dh.desire == log.Desire.laneChangeLeft

  # 3x counter-steer pulses with ap1DriverYield=True, steeringPressed=False, separated by ease-off gaps
  # (mirrors the real 40 -> 25 mph maneuver where the driver fought three consecutive left-turn attempts)
  timeline = (
    [(17.0, True, -2.81)] * 11 +   # 1st counter-steer (~0.55 s)
    [(16.5, False, -0.13)] * 18 +  # ease-off gap (~0.9 s)
    [(15.5, True, -3.39)] * 13 +   # 2nd counter-steer (~0.65 s)
    [(14.5, False, -0.04)] * 19 +  # ease-off gap (~0.95 s)
    [(13.0, True, -3.48)] * 9 +    # 3rd counter-steer (~0.45 s)
    [(12.0, False, -0.12)] * 25    # remaining blinker-on window
  )
  states_after_override = []
  desires_after_override = []
  for v, yld, trq in timeline:
    dh.update(_car(vEgo=v, leftBlinker=True, ap1DriverYield=yld, steeringTorque=trq, steeringPressed=False),
              True, 0.5, model=None, model_valid=True)
    states_after_override.append(dh.lane_change_state)
    desires_after_override.append(dh.desire)

  assert all(s == LCS.off for s in states_after_override), f"unexpected retry states: {set(states_after_override)}"
  assert all(d == log.Desire.none for d in desires_after_override)

  # Cycling the blinker off then on re-arms normal lane change
  dh.update(_car(vEgo=18.5, leftBlinker=False), True, 0.0, model=None, model_valid=True)
  dh.update(_car(vEgo=18.5, leftBlinker=True), True, 0.0, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.preLaneChange


def test_opposing_torque_aborts_even_without_ap1_yield():
  settings = LaneChangeSettings(enabled=True, nudgeless=False, minimum_speed=8.94, one_per_signal=False)
  dh = _dh(settings)
  dh.update(_car(vEgo=25.0, rightBlinker=False), True, 0.0, model=None, model_valid=True)
  dh.update(_car(vEgo=25.0, rightBlinker=True), True, 0.0, model=None, model_valid=True)
  # Right nudge starts right lane change (negative torque = right)
  dh.update(_car(vEgo=25.0, rightBlinker=True, steeringPressed=True, steeringTorque=-1.0), True, 0.5, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.laneChangeStarting
  assert dh.lane_change_direction == LCD.right

  # Light opposing hand-rest (1.58 Nm < 2.0 Nm) does NOT falsely abort
  dh.update(_car(vEgo=25.0, rightBlinker=True, steeringPressed=True, steeringTorque=1.58), True, 0.5, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.laneChangeStarting

  # Opposing torque at/above threshold (+2.0 Nm against right LC) aborts immediately and blocks re-arm
  dh.update(_car(vEgo=25.0, rightBlinker=True, steeringPressed=False, steeringTorque=OPPOSING_TORQUE_ABORT_NM), True, 0.5, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.off
  assert dh.desire == log.Desire.none

  # Even a fresh nudge while blinker stays on does not re-arm
  for _ in range(10):
    dh.update(_car(vEgo=25.0, rightBlinker=True, steeringPressed=True, steeringTorque=-1.2), True, 0.5, model=None, model_valid=True)
    assert dh.lane_change_state == LCS.off


def test_pre_lane_change_aborts_on_override_and_blocks_rearm():
  settings = LaneChangeSettings(enabled=True, nudgeless=True, delay=0.5, minimum_speed=15.6, one_per_signal=False)
  dh = _dh(settings)
  dh.update(_car(vEgo=20.0, leftBlinker=False), True, 0.0, model=None, model_valid=True)
  dh.update(_car(vEgo=20.0, leftBlinker=True), True, 0.0, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.preLaneChange

  # Override during preLaneChange cancels immediately
  dh.update(_car(vEgo=20.0, leftBlinker=True, ap1DriverYield=True, steeringTorque=-2.5), True, 0.0, model=None, model_valid=True)
  assert dh.lane_change_state == LCS.off

  # Stays off even after override clears and ALC delay elapses
  for _ in range(30):
    dh.update(_car(vEgo=20.0, leftBlinker=True, ap1DriverYield=False, steeringTorque=0.0), True, 0.0, model=None, model_valid=True)
    assert dh.lane_change_state == LCS.off


def test_turn_desires_suppressed_after_override_until_blinker_cycles():
  settings = LaneChangeSettings(enabled=True, nudgeless=False, minimum_speed=15.6, turn_desires=True)
  dh = _dh(settings)
  dh.update(_car(vEgo=8.0, leftBlinker=True), True, 0.0, model=None, model_valid=True)
  assert dh.desire == log.Desire.turnLeft

  dh.update(_car(vEgo=8.0, leftBlinker=True, ap1DriverYield=True, steeringTorque=-3.0), True, 0.0, model=None, model_valid=True)
  assert dh.desire == log.Desire.none

  # Stays suppressed while blinker remains on
  dh.update(_car(vEgo=8.0, leftBlinker=True, ap1DriverYield=False, steeringTorque=0.0), True, 0.0, model=None, model_valid=True)
  assert dh.desire == log.Desire.none

  # Re-enables after blinker cycles
  dh.update(_car(vEgo=8.0, leftBlinker=False), True, 0.0, model=None, model_valid=True)
  dh.update(_car(vEgo=8.0, leftBlinker=True), True, 0.0, model=None, model_valid=True)
  assert dh.desire == log.Desire.turnLeft
