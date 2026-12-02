"""Speaker amplifier setup failure: deviceState flags -> selfdrived events.

hardwared's PowerSaveWorker sets deviceState.audioAmpFault (amplifier setup not done for 120 s) and
deviceState.audioAmpFaultEscalated (300 s), and clears both as soon as the setup succeeds. A failed setup leaves the
amplifier in global shutdown, so alert sounds are silent and nothing else tells the driver.

- audioAmpFault: a silent permanent warning for as long as the flag is set. Never NO_ENTRY: it does not block engaging.
- audioAmpFaultEscalated: the same message again as a short burst, once per escalation. The alert carries the steerRequired
  visual and a prompt sound, which on an AP1 car engaged with the IC integration on is the existing cluster path
  (cluster.hands_on_state: steer required + audible = DAS_autopilotHandsOnState 5, the Tesla chime and hold-wheel prompt).
  It is a lower priority than every real warning, so a real hands-on nag or any other alert always wins and the burst is
  simply skipped. The burst is never repeated: it starts only on the flag's rising edge as seen by this process (the first
  deviceState after selfdrived starts is the baseline, so a restart or a late onroad does not chime again), and it ends
  after AUDIO_AMP_ESCALATED_S or as soon as the flag clears.
"""
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived.events import EventName

AUDIO_AMP_ESCALATED_S = 5.0   # the escalated message / IC chime burst


class AudioAmpAlert:
  def __init__(self):
    self.escalated_prev: bool | None = None   # None until the first deviceState
    self.burst_until_frame = -1

  def update(self, frame: int, device_state_updated: bool, fault: bool, escalated: bool) -> list:
    """Events to add this frame."""
    if device_state_updated:
      if self.escalated_prev is not None and escalated and not self.escalated_prev:
        self.burst_until_frame = frame + int(AUDIO_AMP_ESCALATED_S / DT_CTRL)
      if not escalated:
        self.burst_until_frame = -1
      self.escalated_prev = escalated
    events = []
    if fault:
      events.append(EventName.audioAmpFault)
    if frame < self.burst_until_frame:
      events.append(EventName.audioAmpFaultEscalated)
    return events
