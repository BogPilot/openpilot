"""Stop hold: stopped behind a car, the plan has to ask for a launch continuously for the Stop Hold time before the stop is released.

While stopped, the lead speed noise of a close lead moves the planned acceleration around the 0.1 m/s^2 release threshold. Each
touch released the stop for a moment, the brake let go, and the car re-applied it a moment later (brake hunting). Requiring the
launch request to hold for the Stop Hold time before the release removes those false releases and delays a real launch by the same
time. It only ever keeps an existing stop for a little longer: it cannot start a stop, cannot raise any acceleration, and has no
effect once the car is moving.

Stop Hold (Gas / Brake, Tesla Tuning file store key TeslaTuningStopHold) is a time from 0.00 s (Off, the default) to 0.60 s in
0.05 s steps, read live at most once a second. It only applies to stops behind a close lead (lead present and closer than
STOP_HOLD_LEAD_M): with no lead, or a distant one, a stop is released as soon as the plan asks to move (Experimental Mode
red-to-green pullaways).
"""
import math
import time

STOP_HOLD_S = 0.45          # s, the former fixed hold (kept for callers that pass it explicitly)
STOP_HOLD_DEFAULT_S = 0.0   # s, Off by default (fresh installs and cars without the setting)
STOP_HOLD_MAX_S = 0.60
STOP_HOLD_STEP_S = 0.05
STOP_HOLD_KEY = "StopHold"
STOP_HOLD_LEAD_M = 15.0     # m, the hold only applies behind a lead closer than this
STOP_HOLD_CACHE_S = 1.0


def sanitize_stop_hold(value) -> float:
  """A hold time in 0..0.60 s snapped to 0.05 s. Missing or bad is the default (0.00 s, Off)."""
  try:
    v = float(value)
  except (TypeError, ValueError):
    return STOP_HOLD_DEFAULT_S
  if not math.isfinite(v):
    return STOP_HOLD_DEFAULT_S
  v = max(0.0, min(STOP_HOLD_MAX_S, v))
  return round(round(v / STOP_HOLD_STEP_S) * STOP_HOLD_STEP_S, 2)


class StopHoldSetting:
  """Live Stop Hold time (1 s cache). Any read problem is the default 0.00 s."""

  def __init__(self, cache_s: float = STOP_HOLD_CACHE_S, reader=None):
    self.cache_s = cache_s
    self.reader = reader
    self.value = STOP_HOLD_DEFAULT_S
    self.next_read = -1.0

  def get(self) -> float:
    now = time.monotonic()
    if now >= self.next_read:
      self.next_read = now + self.cache_s
      try:
        if self.reader is not None:
          raw = self.reader()
        else:
          from opendbc.car.tesla_ap1 import tesla_tuning
          raw = tesla_tuning.stored(STOP_HOLD_KEY)
        self.value = STOP_HOLD_DEFAULT_S if raw is None else sanitize_stop_hold(raw)
      except Exception:
        self.value = STOP_HOLD_DEFAULT_S
    return self.value


def close_lead(lead) -> bool:
  """lead present and closer than STOP_HOLD_LEAD_M."""
  try:
    return bool(lead.present) and math.isfinite(float(lead.dRel)) and float(lead.dRel) < STOP_HOLD_LEAD_M
  except (AttributeError, TypeError, ValueError):
    return False


class StopHold:
  def __init__(self, dt: float, hold_s: float = STOP_HOLD_S):
    self.dt = dt
    self.frames = int(round(hold_s / dt))   # 9 frames at 20 Hz for 0.45 s
    self.n = 0
    self.stopping = False

  def set_hold(self, hold_s: float) -> None:
    self.frames = int(round(sanitize_stop_hold(hold_s) / self.dt))

  def update(self, v_ego: float, should_stop: bool, hold_allowed: bool = True) -> bool:
    """should_stop is the stock decision. Returns it, held True while a stop that was in force is being released.
    hold_allowed False (no close lead) releases at once and clears the hold."""
    if should_stop:
      self.n = 0
      self.stopping = True
    elif self.stopping and hold_allowed and self.frames > 0 and v_ego < 0.3 and self.n < self.frames:
      self.n += 1
      return True
    else:
      self.stopping = False
      self.n = 0
    return should_stop
