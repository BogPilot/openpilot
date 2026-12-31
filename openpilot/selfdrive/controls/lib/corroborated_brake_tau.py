"""Corroborated braking-lead fast aLeadTau path into stock MPC.

When radar and camera agree on the same lead (radar=True, modelProb >= CAM_PROB) and the Kalman-filtered radar
deceleration stays at or below A_LEAD_ON (-0.5 m/s^2) for PERSIST_S (0.15 s, 3 ticks at 20 Hz) on the same track id,
tighten leadOne.aLeadTau to FAST_TAU (0.30 s) instead of waiting ~0.8 s on the FirstOrderFilter in radard.Track.
Release uses hysteresis (CAM_PROB_OFF, A_LEAD_OFF) to prevent 0 -> x -> 0 chatter.
When not corroborated, stock aLeadTau is unchanged.
"""
import math

CAM_PROB = 0.80
CAM_PROB_OFF = 0.65
A_LEAD_ON = -0.50
A_LEAD_OFF = -0.25
PERSIST_S = 0.15
FAST_TAU = 0.30


class CorroboratedBrakeTau:
  def __init__(self, dt: float = 0.05):
    self.dt = float(dt)
    self._needed = max(1, int(round(PERSIST_S / self.dt)))
    self._track_id = -1
    self._count = 0
    self._active = False

  def reset(self):
    self._track_id = -1
    self._count = 0
    self._active = False

  def update(self, lead) -> float | None:
    """Return FAST_TAU when corroborated sustained braking is confirmed, else None (keep stock aLeadTau)."""
    if lead is None or not bool(getattr(lead, "present", False)) or not bool(getattr(lead, "radar", False)):
      self.reset()
      return None
    prob = float(getattr(lead, "modelProb", 0.0))
    a_lead = float(getattr(lead, "aLeadK", 0.0))
    tid = int(getattr(lead, "radarTrackId", -1))
    if not (math.isfinite(prob) and math.isfinite(a_lead)):
      self.reset()
      return None
    if tid != self._track_id:
      self.reset()
      self._track_id = tid
    if self._active:
      if prob >= CAM_PROB_OFF and a_lead <= A_LEAD_OFF:
        return FAST_TAU
      self.reset()
      return None
    if prob < CAM_PROB or a_lead > A_LEAD_ON:
      self.reset()
      return None
    self._count += 1
    if self._count >= self._needed:
      self._active = True
      return FAST_TAU
    return None
