"""UI -> card button events (bogpilotUIEvent).

The on-screen driving-personality button used to write OnroadDistanceButtonPressed to Params (a file write with its
fsync, on the UI thread) and card polled the file: every 100 Hz step on an unknown car and the Model X, at 10 Hz in the
params thread on the Model S and Pre-AP. The press now travels as a message on a socket card already polls
(its SubMaster), so card does no file read for it and the UI does no flash write.

The message carries the level, not an edge: distanceButtonPressed = the finger is down on the button. The UI sends it
on press and on release, and again every HEARTBEAT_S while the finger stays down. card treats a press as released when
no message arrived for BUTTON_LEASE_S, so a UI that dies or restarts mid-press, or a lost message, can never leave
Traffic Mode's hold timer running (the old Params flag stayed set until the manager restarted).

The pressed state is transient and is not a user setting, so nothing is saved. The saved values stay as they were:
LongitudinalPersonality (written once per tap, off the hot path) and the Traffic Mode latch (carState).
"""

BUTTON_LEASE_S = 0.6     # three missed heartbeats


class DistanceButtonReader:
  """card side. update() returns whether the button counts as pressed on this step."""

  def __init__(self):
    self.pressed = False
    self.stamp = 0.0

  def update(self, sm, now):
    if sm.updated["bogpilotUIEvent"]:
      try:
        self.pressed = bool(sm["bogpilotUIEvent"].distanceButtonPressed)
      except Exception:
        self.pressed = False
      self.stamp = now
    return self.pressed and now - self.stamp <= BUTTON_LEASE_S
