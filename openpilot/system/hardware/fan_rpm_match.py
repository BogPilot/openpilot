#!/usr/bin/env python3
"""Match a high-speed clone fan to the stock comma 3X fan.

The panda drives the fan open loop: a fan percent is a PWM duty (panda/board/drivers/fan.h), clamped to at least
PANDA_MIN_DUTY when it is not zero. Some 3X clones ship a fan that spins far faster than the stock 3X fan at the same
duty (about 4,300 rpm instead of about 2,520 rpm at 30 %), so the same fan percent is much louder on them.

FanRpmMatch watches the measured fan RPM. While the RPM is near what a stock 3X fan spins at that duty it never changes
the fan percent, so a stock 3X keeps exactly the stock output. Only after the RPM has stayed well above the stock 3X
reference at a steady duty does it latch on and slowly lower the duty until the measured RPM tracks the stock 3X RPM for
the percent asked for. It only ever lowers the duty, never below the panda minimum, and it hands back the stock percent
whenever RPM feedback is missing. The forced 100 % paths in hardwared (stale or missing temperatures, overheat) are
applied after it and are not touched.
"""
import numpy as np

# panda/board/drivers/fan.h: any nonzero fan power is clamped to at least this duty
PANDA_MIN_DUTY = 20

# Stock 3X fan RPM at a given duty, open loop, from 0.11.2 drives on a stock 3X (steady duty medians):
# 30 % 2,520, 40 % 3,360, 50 % 4,103, 60 % 4,740. Below 30 % and above 60 % are extrapolated along the measured slope.
REF_DUTY = [20., 30., 40., 50., 60., 100.]
REF_RPM = [1680., 2520., 3360., 4103., 4740., 7240.]

# detection: duty unchanged at least SETTLE_S, then RPM above DETECT_RATIO x reference for DETECT_HOLD_S more
DETECT_RATIO = 1.4
SETTLE_S = 10.
DETECT_HOLD_S = 20.

# trim loop: integral only, in duty percent per second per (rpm error / REF_RPM_PER_PCT)
REF_RPM_PER_PCT = 84.
K_I = 0.055
DEADBAND_RPM = 120.  # about half of one duty percent on a high-speed fan: no hunting between neighbouring duties
TRIM_SETTLE_S = 1.5  # let the fan and the panda RPM filter settle after an output change before trimming again


def panda_duty(percent: int) -> int:
  """The duty the panda actually applies for a fan percent."""
  return 0 if percent <= 0 else int(min(max(percent, PANDA_MIN_DUTY), 100))


def stock_rpm(duty: float) -> float:
  return float(np.interp(duty, REF_DUTY, REF_RPM))


class FanRpmMatch:
  def __init__(self, rate: int, enabled: bool) -> None:
    self.dt = 1. / rate
    self.enabled = enabled
    self.detected = False
    self.trim = 0.  # duty percent added to the panda duty, always <= 0
    self._last_out: int | None = None
    self._steady_s = 0.
    self._over_s = 0.

  def _track_steady(self, out: int) -> None:
    if out == self._last_out:
      self._steady_s += self.dt
    else:
      self._steady_s = 0.
    self._last_out = out

  def update(self, percent: int, rpm: float | None) -> int:
    """percent: fan percent from FanController. rpm: measured fan RPM, None when there is no fresh reading."""
    if not self.enabled:
      return percent

    if not self.detected:
      self._track_steady(percent)
      duty = panda_duty(percent)
      if duty > 0 and rpm is not None and self._steady_s >= SETTLE_S and rpm > DETECT_RATIO * stock_rpm(duty):
        self._over_s += self.dt
      else:
        self._over_s = 0.
      if self._over_s >= DETECT_HOLD_S:
        self.detected = True
        self._steady_s = 0.
      return percent

    duty = panda_duty(percent)
    if duty == 0 or rpm is None:
      # off, or no RPM feedback: stock output (fail loud, never quieter than asked for without feedback)
      self.trim = 0. if rpm is None else self.trim
      self._track_steady(percent)
      return percent

    if self._steady_s >= TRIM_SETTLE_S:
      err = stock_rpm(duty) - rpm
      if abs(err) > DEADBAND_RPM:
        self.trim += K_I * self.dt * err / REF_RPM_PER_PCT
    self.trim = min(max(self.trim, PANDA_MIN_DUTY - duty), 0.)

    out = int(round(duty + self.trim))
    out = min(max(out, PANDA_MIN_DUTY), duty)
    self._track_steady(out)
    # no trim in effect: hand back the percent exactly as asked for (the panda applies the same duty either way)
    return percent if out >= duty else out
