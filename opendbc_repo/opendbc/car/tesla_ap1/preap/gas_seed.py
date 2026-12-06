"""Pre-AP pedal engage seed from the driver's gas press (BogPilot).

The AP1 path already starts long from the driver's gas (tesla_ap1/long_smooth.py, AP1_GAS_SEED_*). Pre-AP never had an
equivalent. On the pedal ACQUIRE frame the command started at max(pedal reading, zero-torque) with commanded accel 0, and
neither term helps on an engage after a gas press:
  - the pedal reading on that frame is always the released foot: the authority is only asked for once the gas is up
    (PreAPLongController._driver_holds_pedal);
  - the zero-torque estimate (pedal_controller.PedalZeroTorque) is 0 DI after every card start and is only learned while
    pedal long runs.
Logged on a Pre-AP car with the Comma Pedal: the first engage after a gas press started the pedal at about 2.6 DI where
that car's zero torque is about 13.5 DI. The motor went to about -100 Nm and the car lost 4.7 mph in 4 s while the request
stayed at +0.03 to +0.25. The later engage, after the estimate had been learned, had no dip.

The press itself measures that zero-torque point. While the driver holds the pedal the car reports the pedal position
(Comma Pedal reading, DI) and the rear motor torque (DI_torqueMotor, already read for the zero-torque learner). Zero torque
is about pedal - torque / GAS_SEED_TORQUE_PER_DI. On the ACQUIRE frame that estimate seeds the zero-torque learner
(PedalZeroTorque.seed: only ever raises it, the learner keeps refining it as before), so the old start
max(pedal reading, zero torque) and the feedforward already put the pedal there and the car holds speed instead of
regenerating. It is the learner's own value, so nothing has to be unwound when the learner later converges. A fresh press
also continues the driver's accel like AP1 does.

Rules:
  - Existing reads only: CarState gasPressed, vEgo, aEgo, the Comma Pedal reading (pedal_interceptor_value) and the motor
    torque already parsed into CS.pedal.torque_level. No new polling, no Params.
  - The estimate never lowers a learned zero torque and is never above GAS_SEED_ZERO_TORQUE_MAX; a press with too few
    positive-torque samples gives none.
  - The commanded-accel seed is used only from a fresh press (GAS_SEED_HOLD_S), only when the request on the ACQUIRE frame
    is at or above 0, and is never above that request or the personality envelope: it never asks for more than the planner
    did (no command above the set speed or a tap latch). A lower plan is reached through the jerk limiter.
  - No accel continuation at or above the set speed (openpilot's set, CarControl hudControl.setSpeed, already in the CC
    the controller gets): within GAS_SEED_AT_SET_MARGIN of the set counts as at the set, and no set (0 or unset) counts as
    not below it. The zero-torque seed still applies there: it only puts the pedal back at the car's coast point.
  - A press older than GAS_SEED_HOLD_S (engage from a coast) still gives the zero-torque estimate, up to
    GAS_SEED_TRIM_HOLD_S. No press in that time: the old start, unchanged.
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

# Same window and hold as the AP1 seed (long_smooth.AP1_GAS_SEED_WINDOW / AP1_GAS_SEED_HOLD).
GAS_SEED_WINDOW_S = 0.5
GAS_SEED_HOLD_S = 2.0
# How long a press still gives the zero-torque estimate (engage from a coast after the driver let go).
GAS_SEED_TRIM_HOLD_S = 30.0
# m/s (5 mph). Below this the feedforward does not use the zero-torque offset either (pedal_controller.get_zero_torque).
GAS_SEED_MIN_SPEED = 5.0 * 0.44704
# Nm of rear motor torque per pedal DI above zero torque. The logged Pre-AP car fits 7.0 to 8.5 Nm/DI between 6 and
# 14 m/s (zero torque 13.3 to 14.2 DI, the value pedal long later learned). The lower 6.0 is used so the estimate errs low:
# a low estimate leaves a little of the old dip, a high one would push the car on.
GAS_SEED_TORQUE_PER_DI = 6.0
# Nm. Only press samples with motor torque in this range count (positive torque, where the pedal map is close to linear).
GAS_SEED_TORQUE_MIN = 0.0
GAS_SEED_TORQUE_MAX = 200.0
# DI. Upper bound on the estimate (the logged car: 13.3 to 14.2).
GAS_SEED_ZERO_TORQUE_MAX = 25.0
# m/s^2. The commanded seed is never above the panda / AP1 seed ceiling either.
GAS_SEED_ACCEL_MAX = 2.0
# Samples needed in the window for a press to count (0.2 s at 100 Hz): a tap of the pedal is not a measurement.
GAS_SEED_MIN_SAMPLES = 20

# m/s. No accel continuation at or above the set speed; within 0.5 mph of the set counts as at the set.
GAS_SEED_AT_SET_MARGIN = 0.5 * 0.44704
# m/s. openpilot's unset set speed is 255 km/h (selfdrived reads vCruise > 250 as unset): treated as no set.
GAS_SEED_SET_UNSET = 250.0 / 3.6


def below_set_speed(v_ego: float, set_speed: float) -> bool:
  """True only with a real set speed more than GAS_SEED_AT_SET_MARGIN above v_ego. No set (0, unset, non-finite) is False."""
  return math.isfinite(set_speed) and math.isfinite(v_ego) and 0.0 < set_speed < GAS_SEED_SET_UNSET \
    and v_ego < set_speed - GAS_SEED_AT_SET_MARGIN


class PreAPGasSeed:
  """Keeps what the driver's last gas press measured, for the pedal ACQUIRE frame."""

  def __init__(self, dt: float = 0.01):
    self.dt = dt
    self._window = deque(maxlen=max(1, int(round(GAS_SEED_WINDOW_S / dt))))
    self._pressing = False
    self.zero_torque_est = None   # DI, zero-torque pedal measured by the last press
    self.accel_peak = 0.0         # m/s^2, peak aEgo of that press (0 once used)
    self.age_s = 0.0              # time since that press ended

  def reset(self):
    self._window.clear()
    self._pressing = False
    self.zero_torque_est = None
    self.accel_peak = 0.0
    self.age_s = 0.0

  def observe(self, gas_pressed: bool, v_ego: float, a_ego: float, pedal_di: float, torque_nm: float):
    """Every controller frame. While the driver presses keep the last GAS_SEED_WINDOW_S of samples; on the release frame
    freeze the estimate. One append per frame; the medians only on the release frame."""
    finite = all(math.isfinite(x) for x in (v_ego, a_ego, pedal_di))
    if gas_pressed and finite and v_ego >= GAS_SEED_MIN_SPEED:
      if not self._pressing:
        self._window.clear()
        self._pressing = True
      self._window.append((pedal_di, a_ego, torque_nm))
      return
    if self._pressing:
      self._pressing = False
      zt = [p - t / GAS_SEED_TORQUE_PER_DI for p, _, t in self._window
            if math.isfinite(t) and GAS_SEED_TORQUE_MIN <= t <= GAS_SEED_TORQUE_MAX]
      if len(zt) >= GAS_SEED_MIN_SAMPLES:
        # Per-sample estimates, median: samples from the lift itself (pedal already falling, torque not yet) read low.
        self.zero_torque_est = float(np.median(zt))
        self.accel_peak = float(max(a for _, a, _ in self._window))
        self.age_s = 0.0
      self._window.clear()
      return
    if self.zero_torque_est is not None:
      self.age_s += self.dt
      if self.age_s > GAS_SEED_TRIM_HOLD_S:
        self.zero_torque_est = None
        self.accel_peak = 0.0

  def engage_seed(self, request: float, v_ego: float, engage_a_max: float, *, set_speed: float) -> tuple[float, float | None]:
    """(commanded accel seed, zero-torque estimate or None) for the ACQUIRE frame; (0.0, None) is the old start.
    set_speed: openpilot's set (m/s). At or above it (below_set_speed False) the accel seed is 0; the zero-torque one stays."""
    if self.zero_torque_est is None or not (v_ego >= GAS_SEED_MIN_SPEED):
      return 0.0, None
    zero_torque = float(np.clip(self.zero_torque_est, 0.0, GAS_SEED_ZERO_TORQUE_MAX))
    seed = 0.0
    if self.age_s <= GAS_SEED_HOLD_S and request >= 0.0 and below_set_speed(v_ego, set_speed):
      seed = float(np.clip(min(self.accel_peak, request, engage_a_max), 0.0, GAS_SEED_ACCEL_MAX))
    self.accel_peak = 0.0          # the accel continuation is used once; the zero-torque estimate stays until it ages out
    if not (math.isfinite(zero_torque) and math.isfinite(seed)):
      return 0.0, None
    return seed, zero_torque
