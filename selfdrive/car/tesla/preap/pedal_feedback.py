"""Comma Pedal GAS_SENSOR feedback parser.

Credit: adapted from NotAutopilot (NAP) opendbc `opendbc/car/tesla/preap/pedal_feedback.py` (MIT, https://github.com/NotAutopilot/opendbc);
BogPilot changes: the pedal to DI mapping and constants come from BogPilot's pedal_controller and vdas_constants.
"""
from __future__ import annotations

from openpilot.selfdrive.car.tesla.preap.pedal_controller import pedal_to_di
from openpilot.selfdrive.car.tesla.preap.vdas_constants import PEDAL_DI_PRESSED

PEDAL_TIMEOUT_MS = 500
# Frozen-value detector. The Comma Pedal reports the raw ADC of both pedal sensor channels (INTERCEPTOR_GAS, INTERCEPTOR_GAS2)
# in every GAS_SENSOR frame. A live sensor is never quiet to the last bit: in every Pre-AP drive log on hand both channels
# together never repeated for longer than 2 frames (about 20 ms at 100 Hz or 50 Hz). A counter that keeps advancing while both
# channels stay bit-identical for PEDAL_FROZEN_MS means the pedal MCU is alive but the readings it sends are stale (frozen ADC,
# stuck sample buffer): the pedal is treated exactly like a counter that stopped (timeout, not available). 1 s is about 50x the
# longest identical run seen in the logs and still within the time a driver takes to notice a pedal that does nothing.
PEDAL_FROZEN_MS = 1000


class PedalFeedback:
  """Parses Comma Pedal GAS_SENSOR feedback and tracks pedal health."""

  def __init__(self):
    self.interceptor_value = 0.0
    self.interceptor_value2 = 0.0
    self.interceptor_state = 0
    self.idx = 0
    self.prev_idx = 0
    self.last_seen_ms = 0
    self.available = False
    self.timeout = True
    self.torque_level = 0.0
    self.counter_timeout = True     # the counter alone has not moved for PEDAL_TIMEOUT_MS (no frozen readings in it)
    self.frozen = False             # both sensor channels bit-identical for PEDAL_FROZEN_MS while the counter advances
    self._last_pair = None          # (INTERCEPTOR_GAS, INTERCEPTOR_GAS2) of the newest frame
    self._pair_since_ms = None      # when that pair was first seen

  def _update_frozen(self, frames, curr_time_ms, counter_timeout):
    for pair in frames:
      if pair != self._last_pair:
        self._last_pair = pair
        self._pair_since_ms = curr_time_ms
    # A stopped counter is its own fault (timeout); frozen only names a stream that keeps coming with stale readings.
    self.frozen = (not counter_timeout and self._pair_since_ms is not None
                   and (curr_time_ms - self._pair_since_ms) > PEDAL_FROZEN_MS)

  def update(self, gas_sensor_msg, curr_time_ms, frames=None):
    """frames: every (INTERCEPTOR_GAS, INTERCEPTOR_GAS2) pair received since the last update, oldest first (CANParser vl_all).
    Without it only the newest frame is used, when its counter moved."""
    try:
      if not gas_sensor_msg:
        return False

      self.prev_idx = self.idx
      interceptor_gas = float(gas_sensor_msg.get("INTERCEPTOR_GAS", 0.0))
      interceptor_gas2 = float(gas_sensor_msg.get("INTERCEPTOR_GAS2", 0.0))
      self.interceptor_state = int(gas_sensor_msg.get("STATE", 0))
      self.idx = int(gas_sensor_msg.get("IDX", 0))

      self.interceptor_value = float(pedal_to_di(interceptor_gas))
      self.interceptor_value2 = float(pedal_to_di(interceptor_gas2))

      if self.idx != self.prev_idx:
        self.last_seen_ms = curr_time_ms
        if frames is None:
          frames = ((interceptor_gas, interceptor_gas2),)

      self.counter_timeout = (curr_time_ms - self.last_seen_ms) > PEDAL_TIMEOUT_MS
      self._update_frozen(frames or (), curr_time_ms, self.counter_timeout)
      self.timeout = self.counter_timeout or self.frozen
      # Hearing GAS_SENSOR (IDX advancing within PEDAL_TIMEOUT_MS) means the
      # pedal is present. STATE==0 (NO_FAULT) is a separate PedalAuthority
      # check: FAULT_TIMEOUT / FAULT_STARTUP still need 0x551 keepalives.
      # Frozen readings count as not heard: PedalAuthority never enables, preapPedalNotResponding is raised.
      self.available = not self.timeout
      return True
    except Exception:
      self.available = False
      self.timeout = True
      self.counter_timeout = True
      self.frozen = False
      return False

  def update_torque(self, di_torque1_msg):
    try:
      self.torque_level = float(di_torque1_msg.get("DI_torqueMotor", 0) or 0)
    except Exception:
      self.torque_level = 0.0

  @property
  def gas_pressed(self):
    return self.interceptor_value > PEDAL_DI_PRESSED
