"""AP1 engage cancel hold. No CAN.

controlsd asks for a cruise cancel (CarControl.cruiseControl.cancel) on any frame where the car reports cruise on and
openpilot is not engaged yet. On the first engage of a drive the car can report cruise on a few ms before openpilot marks
itself engaged, so controlsd asks for a cancel for one or two frames (about 10 to 20 ms) and then stops. When one of those
frames is also a cancel frame (frame % 10 in build_actuator_plan), the stalk-forward cancel goes out and the car drops the
engage the driver just asked for.

Ap1CancelHold passes a cancel on only after it has been asked for AP1_CANCEL_HOLD_FRAMES frames in a row (30 ms at
100 Hz). It counts every frame, not only cancel frames, so a one or two frame request never reaches the bus whatever
the frame % 10 phase. A real refusal keeps asking until cruise drops, so it still goes out on the first cancel frame
once the hold is met: 20 to about 110 ms after controlsd first asks (30 to about 120 ms counting that first frame).

The hands-on fault cancel in build_actuator_plan is set after this filter, so it never waits for the hold. The Pre-AP
controller does not send this cancel at all (its stock cruise cancel is preap/stock_cc_spoofer.py), so nothing here
changes Pre-AP.
"""

AP1_CANCEL_HOLD_FRAMES = 3


class Ap1CancelHold:
  def __init__(self, hold_frames: int = AP1_CANCEL_HOLD_FRAMES):
    self.hold_frames = int(hold_frames)
    self.frames = 0   # consecutive frames with the cancel asked for, this one included

  def update(self, requested: bool) -> bool:
    """Call once per CarController frame. True once the cancel has been asked for hold_frames frames in a row."""
    self.frames = self.frames + 1 if requested else 0
    return self.frames >= self.hold_frames
