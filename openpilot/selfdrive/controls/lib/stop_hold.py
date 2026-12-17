"""Stop hold: stopped behind a car, the plan has to ask for a launch continuously for 0.35 s before the stop is released.

While stopped, the lead speed noise of a close lead moves the planned acceleration around the 0.1 m/s^2 release threshold. Each
touch released the stop for a moment, the brake let go, and the car re-applied it a moment later (brake hunting). Requiring the
launch request to hold for STOP_HOLD_S before the release removes those false releases and delays a real launch by the same
time. It only ever keeps an existing stop for a little longer: it cannot start a stop, cannot raise any acceleration, and has no
effect once the car is moving.
"""
STOP_HOLD_S = 0.35


class StopHold:
  def __init__(self, dt: float, hold_s: float = STOP_HOLD_S):
    self.frames = int(round(hold_s / dt))   # 7 frames at 20 Hz
    self.n = 0
    self.stopping = False

  def reset(self) -> None:
    """The toggle turned off: forget any stop in force."""
    self.n = 0
    self.stopping = False

  def update(self, v_ego: float, should_stop: bool) -> bool:
    """should_stop is the stock decision. Returns it, held True while a stop that was in force is being released."""
    if should_stop:
      self.n = 0
      self.stopping = True
    elif self.stopping and v_ego < 0.3 and self.n < self.frames:
      self.n += 1
      return True
    else:
      self.stopping = False
      self.n = 0
    return should_stop
