"""AP2 / AP2.5 speed control: our own DAS_control counter on the powertrain bus.

On an AP2 or AP2.5 car the Autopilot computer sends the chassis copy of DAS_control (0x2B9) as all zeros (counter and checksum
included) and the real stock frame is 0x2BF on the Autopilot-side powertrain bus (host bus 6), where its counter rolls by one
(mod 8) on every frame. The AP1 code copied the chassis counter, which on AP2 is always 0, so every speed-control frame
would have carried counter 0.

With the second panda we send one DAS_control per 25 Hz stock period on the powertrain bus only, with a counter of our own
that goes up by one (mod 8) every frame. When a new run of frames starts (engage, or after a gap), it is seeded from the stock
bus 6 counter plus one while that stream is fresh, so the hand-over from the stock frame never repeats or skips a value; without
a fresh stock stream it starts at 0. The checksum seed is the old chassis id 0x2B9 (teslacan.py), checked against the stock frames
of an AP2 Model S log.
"""

COUNTER_MODULUS = 8              # DAS_controlCounter is 3 bits wide
SEND_EVERY_FRAMES = 4            # 100 Hz control loop -> 25 Hz, the stock rate
STOCK_FRESH_FRAMES = 25          # a stock bus 6 frame seen within the last 0.25 s counts as a live stream


def due(frame: int) -> bool:
  """True on the control steps where one DAS_control frame is due (25 Hz)."""
  return frame % SEND_EVERY_FRAMES == 0


class Ap2DasCounter:
  def __init__(self):
    self.next = None             # None: not running, the next frame is seeded

  def reset(self) -> None:
    self.next = None

  def take(self, stock_counter, stock_age_frames) -> int:
    """Counter for the frame being sent now. stock_counter: last stock bus 6 counter (None if never seen);
    stock_age_frames: control steps since that frame."""
    if self.next is None:
      fresh = stock_counter is not None and stock_age_frames is not None and stock_age_frames <= STOCK_FRESH_FRAMES
      self.next = (int(stock_counter) + 1) % COUNTER_MODULUS if fresh else 0
    counter = self.next
    self.next = (counter + 1) % COUNTER_MODULUS
    return counter
