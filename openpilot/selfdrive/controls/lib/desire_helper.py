import math

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.phase3_lanechange import (
  LaneChangePolicy, LaneChangeSettings, LaneChangeSettingsReader, bsm_side_occupied,
  driver_override_aborts_lane_change)

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS
LANE_CHANGE_TIME_MAX = 10.
LANE_CHANGE_START_TIME = 0.5

# modeld reads these 100 Hz services once per 20 Hz model frame on conflated sockets, so the
# SubMaster average-frequency check (min 40 Hz) can never pass there. Gate on alive + valid only.
LANE_CHANGE_INPUTS = ('carState', 'carControl')


def lane_change_inputs_ok(sm) -> bool:
  return sm.all_alive(list(LANE_CHANGE_INPUTS)) and sm.all_valid(list(LANE_CHANGE_INPUTS))


def _direction_sign(direction) -> int:
  if direction == LaneChangeDirection.left:
    return 1
  if direction == LaneChangeDirection.right:
    return -1
  return 0


class DesireHelper:
  def __init__(self):
    self.lane_change_state = LaneChangeState.off
    self.lane_change_direction = LaneChangeDirection.none
    self.lane_change_timer = 0.0
    self.prev_one_blinker = False
    self.desire = log.Desire.none
    self.lane_change_policy = LaneChangePolicy()
    self.lane_change_settings = LaneChangeSettingsReader()

  @staticmethod
  def get_lane_change_direction(CS):
    return LaneChangeDirection.left if CS.leftBlinker else LaneChangeDirection.right

  def _abort_lane_change(self):
    self.lane_change_policy.abort()
    self.lane_change_state = LaneChangeState.off
    self.lane_change_direction = LaneChangeDirection.none
    self.lane_change_timer = 0.0

  def update(self, carstate, lateral_active, lane_change_prob, model=None, model_valid=False):
    try:
      settings = self.lane_change_settings.read()
      auto_requested = self.lane_change_policy.observe(
        carstate, lateral_active, self.lane_change_state == LaneChangeState.preLaneChange,
        settings, model, model_valid and math.isfinite(lane_change_prob), DT_MDL)
    except Exception:
      # Never crash modeld: fall back to stock-equivalent (no auto / no TurnDesires).
      settings = LaneChangeSettings()
      auto_requested = False
    v_ego = carstate.vEgo
    one_blinker = carstate.leftBlinker != carstate.rightBlinker
    # Stock nudge lane change keeps the stock 20 mph floor whatever the Lane Changes rows hold. The Minimum Lane
    # Change Speed setting (35 mph by default) applies only to automatic (nudgeless) lane changes, which
    # LaneChangePolicy checks itself (cs.vEgo >= settings.minimum_speed).
    below_lane_change_speed = not math.isfinite(v_ego) or v_ego < LANE_CHANGE_SPEED_MIN
    below_turn_desire_speed = not math.isfinite(v_ego) or v_ego < settings.minimum_speed

    if not lateral_active or self.lane_change_timer > LANE_CHANGE_TIME_MAX or not settings.enabled:
      self.lane_change_state = LaneChangeState.off
      self.lane_change_direction = LaneChangeDirection.none
      self.lane_change_timer = 0.0
    else:
      if self.lane_change_state == LaneChangeState.off and one_blinker and not self.prev_one_blinker and not below_lane_change_speed:
        direction = self.get_lane_change_direction(carstate)
        if driver_override_aborts_lane_change(carstate, _direction_sign(direction)):
          self._abort_lane_change()
        else:
          self.lane_change_state = LaneChangeState.preLaneChange
          self.lane_change_timer = 0.0
          # Initialize lane change direction to prevent UI alert flicker
          self.lane_change_direction = direction

      elif self.lane_change_state == LaneChangeState.preLaneChange:
        # Update lane change direction
        self.lane_change_direction = self.get_lane_change_direction(carstate)

        if driver_override_aborts_lane_change(carstate, _direction_sign(self.lane_change_direction)):
          self._abort_lane_change()
        else:
          torque_applied = carstate.steeringPressed and (
            (carstate.steeringTorque > 0 and self.lane_change_direction == LaneChangeDirection.left) or
            (carstate.steeringTorque < 0 and self.lane_change_direction == LaneChangeDirection.right)
          )

          torque_applied = torque_applied or auto_requested

          # SNA/stale/invalid encoded as OCCUPIED by Ap1Blindspot; bsm_side_occupied fail-closes.
          blindspot_detected = bsm_side_occupied(carstate, left=self.lane_change_direction == LaneChangeDirection.left)

          if not one_blinker or below_lane_change_speed or self.lane_change_policy.completed or carstate.standstill:
            self.lane_change_state = LaneChangeState.off
            self.lane_change_direction = LaneChangeDirection.none
            self.lane_change_timer = 0.0
          elif torque_applied and not blindspot_detected:
            self.lane_change_policy.started(settings)
            self.lane_change_state = LaneChangeState.laneChangeStarting
            self.lane_change_timer = 0.0

      elif self.lane_change_state == LaneChangeState.laneChangeStarting:
        if driver_override_aborts_lane_change(carstate, _direction_sign(self.lane_change_direction)):
          self._abort_lane_change()
        else:
          self.lane_change_timer += DT_MDL

          if lane_change_prob < 0.02 and self.lane_change_timer >= LANE_CHANGE_START_TIME:
            self.lane_change_timer = 0.0
            if one_blinker:
              self.lane_change_state = LaneChangeState.preLaneChange
              self.lane_change_direction = self.get_lane_change_direction(carstate)
            else:
              self.lane_change_state = LaneChangeState.off
              self.lane_change_direction = LaneChangeDirection.none

    # BogPilot: track the blinker even while lateral is off, so a blinker that was already on when
    # openpilot engaged (e.g. still on after a turn) is not taken as a new lane change request.
    self.prev_one_blinker = one_blinker

    self.desire = log.Desire.none
    if self.lane_change_state == LaneChangeState.laneChangeStarting:
      if self.lane_change_direction == LaneChangeDirection.left:
        self.desire = log.Desire.laneChangeLeft
      elif self.lane_change_direction == LaneChangeDirection.right:
        self.desire = log.Desire.laneChangeRight

    # 04d560f3 LateralTune -> TurnDesires consumer; never grants lateral engagement.
    if (settings.turn_desires and lateral_active and model_valid and math.isfinite(lane_change_prob) and one_blinker and below_turn_desire_speed and
        math.isfinite(v_ego) and v_ego > 0 and not carstate.standstill):
      turn_sign = 1 if carstate.leftBlinker else -1
      if driver_override_aborts_lane_change(carstate, turn_sign):
        self.lane_change_policy.abort()
      elif not self.lane_change_policy.override_aborted:
        self.desire = log.Desire.turnLeft if carstate.leftBlinker else log.Desire.turnRight
