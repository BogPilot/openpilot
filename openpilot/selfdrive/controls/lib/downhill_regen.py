"""No-lead downhill regen-only speed-hold shaping for AP1 / AP2 openpilot longitudinal.

When cruising at or below the set speed with no detected lead and no active curve, speed-limit
drop, stop target, or driver pedal input, a brief downhill grade can carry vehicle speed slightly
above the set speed. Instead of snapping to full above-set gain/jerk and stabbing the friction
brakes, absorb small overspeeds with regen over a longer horizon.

Safety rules:
- Inactive whenever any lead is detected (lead behavior is unchanged bit-for-bit).
- Only arms while engaged at or below v_set with no lead, curve, set-speed drop, stop, or driver
  pedal input, so starting above set speed or releasing the accelerator pedal above set speed
  keeps the exact existing response.
- Exits immediately when a lead appears, CSC activates, v_set drops (stalk down-tap / SLC drop),
  forceDecel or force-stop activates, experimental mode is active, or the driver touches a pedal.
- Bounded overspeed: above DOWNHILL_OVERSPEED_BOUND (~3.4 mph) it smoothly blends back to the
  full above-set cruise law, reaching 100% normal braking (friction allowed) by
  DOWNHILL_OVERSPEED_FULL (~5.6 mph). Never limits braking that is truly needed.
- Never mutates the driver's stored set speed; keeps lowest-wins arbitration unchanged.
"""
import math

DOWNHILL_OVERSPEED_DEADBAND = 0.25   # m/s (~0.56 mph): absorb brief crest/grade ripples at 0 accel
DOWNHILL_HOLD_GAIN = 0.20            # (m/s^2)/(m/s): 5 s correction horizon (vs 1.0 s stock above_set)
DOWNHILL_HOLD_J_SCALE = 0.30         # scale on J_CRUISE_VALS inside the regen-only band
DOWNHILL_REGEN_MARGIN = 0.85         # keep requested decel inside available regen with 15% margin
DOWNHILL_OVERSPEED_BOUND = 1.50      # m/s (~3.35 mph): upper bound of pure regen-only speed hold
DOWNHILL_OVERSPEED_FULL = 2.50       # m/s (~5.59 mph): full normal above-set braking (friction allowed)

SET_DROP_THRESH_MPS = 0.65           # m/s (~1.45 mph): v_set drop that counts as intentional slowdown
SET_DROP_CLEAR_MPS = 0.25            # m/s (~0.56 mph): clear set-drop latch once v_ego settles near v_set
ARM_HOLD_S = 1.0                     # s: steady cruise at/below v_set required before arming downhill hold
DOWNHILL_ENTRY_EPS = 0.05            # m/s (~0.11 mph): ignore flat-ground float/quantization ripple above v_set


def downhill_cruise_target(v_over: float, a_regen_cap: float) -> tuple[float, float]:
  """Return (speed_error, j_scale) for no-lead downhill overspeed (v_over > 0).

  a_regen_cap: positive estimated regen-only decel capability (m/s^2) at current speed and pack temp.
  """
  if not math.isfinite(v_over) or v_over <= 0.0:
    return -max(0.0, v_over) if math.isfinite(v_over) else 0.0, 1.0

  cap = max(0.0, float(a_regen_cap)) if math.isfinite(a_regen_cap) else 0.0
  regen_floor = -DOWNHILL_REGEN_MARGIN * cap

  if v_over <= DOWNHILL_OVERSPEED_DEADBAND:
    a_hold = 0.0
  else:
    a_hold = max(-DOWNHILL_HOLD_GAIN * (v_over - DOWNHILL_OVERSPEED_DEADBAND), regen_floor)

  if v_over <= DOWNHILL_OVERSPEED_BOUND:
    return a_hold, DOWNHILL_HOLD_J_SCALE

  if v_over >= DOWNHILL_OVERSPEED_FULL:
    return -v_over, 1.0

  blend = (v_over - DOWNHILL_OVERSPEED_BOUND) / (DOWNHILL_OVERSPEED_FULL - DOWNHILL_OVERSPEED_BOUND)
  speed_error = a_hold + blend * (-v_over - a_hold)
  j_scale = DOWNHILL_HOLD_J_SCALE + blend * (1.0 - DOWNHILL_HOLD_J_SCALE)
  return speed_error, j_scale


class DownhillHoldGate:
  """Arms no-lead downhill speed hold after steady cruise at/below v_set (>= ARM_HOLD_S).

  Disarms immediately on reset, driver pedals, lead detection, CSC, forceDecel/force-stop, or an
  intentional v_set drop (stalk down-tap / SLC drop >= SET_DROP_THRESH_MPS).
  """

  def __init__(self):
    self._v_set_prev: float | None = None
    self._cruise_hold_s: float = 0.0
    self.armed: bool = False
    self.set_drop_active: bool = False

  def reset(self):
    self._v_set_prev = None
    self._cruise_hold_s = 0.0
    self.armed = False
    self.set_drop_active = False

  def update(self, v_set: float, v_ego: float, eligible: bool, reset: bool = False, dt: float = 0.05) -> bool:
    if reset or not math.isfinite(v_set) or not math.isfinite(v_ego):
      self.reset()
      return False

    if self._v_set_prev is not None:
      if v_set < self._v_set_prev - SET_DROP_THRESH_MPS:
        self.set_drop_active = True
        self._cruise_hold_s = 0.0
        self.armed = False
      elif v_set > self._v_set_prev + 0.1:
        self.set_drop_active = False

    if self.set_drop_active and v_ego <= v_set + SET_DROP_CLEAR_MPS:
      self.set_drop_active = False

    self._v_set_prev = float(v_set)

    if not eligible or self.set_drop_active:
      self._cruise_hold_s = 0.0
      self.armed = False
      return False

    if v_ego <= v_set + DOWNHILL_ENTRY_EPS:
      self._cruise_hold_s = min(ARM_HOLD_S, self._cruise_hold_s + max(0.0, float(dt)))
      if self._cruise_hold_s >= ARM_HOLD_S:
        self.armed = True
      return False

    return self.armed

