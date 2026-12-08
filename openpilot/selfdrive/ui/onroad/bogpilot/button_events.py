"""UI side of the personality-button message (see selfdrive/car/ui_events.py for the card side and the design)."""
import time

HEARTBEAT_S = 0.2     # a held press is sent again this often; card's lease is three times longer


class DistanceButtonEvents:
  def __init__(self, pm=None, clock=time.monotonic):
    self._pm = pm
    self.clock = clock
    self.pressed = False
    self._sent_at = 0.0

  def _publisher(self):
    if self._pm is None:
      import openpilot.cereal.messaging as messaging
      self._pm = messaging.PubMaster(["bogpilotUIEvent"])     # opened on the first press, not at UI start
    return self._pm

  def send(self, pressed, now=None):
    import openpilot.cereal.messaging as messaging
    msg = messaging.new_message("bogpilotUIEvent")
    msg.bogpilotUIEvent.distanceButtonPressed = bool(pressed)
    self._publisher().send("bogpilotUIEvent", msg)
    self.pressed = bool(pressed)
    self._sent_at = self.clock() if now is None else now

  def heartbeat(self, now):
    """Call once per UI frame: repeats a held press so card's lease does not run out."""
    if self.pressed and now - self._sent_at >= HEARTBEAT_S:
      self.send(True, now)
