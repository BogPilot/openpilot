"""Corroborated braking-lead fast aLeadTau path into stock MPC.

When radar and camera agree on the same lead (radar=True, modelProb >= CAM_PROB) and the Kalman-filtered radar
deceleration stays at or below A_LEAD_ON (-0.5 m/s^2) for PERSIST_S (0.15 s, 3 ticks at 20 Hz) on the same track id,
drive leadOne.aLeadTau to 0.0 immediately instead of waiting ~0.8 s on the FirstOrderFilter in radard.Track.
When not corroborated, stock aLeadTau is unchanged.
"""
import math

CAM_PROB = 0.80
A_LEAD_ON = -0.50
PERSIST_S = 0.15


class CorroboratedBrakeTau:
  def __init__(self, dt: float = 0.05):
    self.dt = float(dt)
    self._needed = max(1, int(round(PERSIST_S / self.dt)))
    self._track_id = -1
    self._count = 0

  def reset(self):
    self._track_id = -1
    self._count = 0

  def update(self, lead) -> float | None:
    """Return 0.0 when corroborated sustained braking is confirmed, else None (keep stock aLeadTau)."""
    if lead is None or not bool(getattr(lead, "present", False)) or not bool(getattr(lead, "radar", False)):
      self.reset()
      return None
    prob = float(getattr(lead, "modelProb", 0.0))
    a_lead = float(getattr(lead, "aLeadK", 0.0))
    tid = int(getattr(lead, "radarTrackId", -1))
    if not (math.isfinite(prob) and math.isfinite(a_lead)) or prob < CAM_PROB or a_lead > A_LEAD_ON:
      self.reset()
      return None
    if tid != self._track_id:
      self._track_id = tid
      self._count = 1
    else:
      self._count += 1
    return 0.0 if self._count >= self._needed else None
