"""Radar lead guards (AP1 Model S, and the AP1 Model X with openpilot longitudinal; the cars the AP1 lead glitch filter
runs on; and the Pre-AP Model S with the Bosch radar retrofit and openpilot longitudinal). Every other car keeps the stock leads.
On Pre-AP the stock low-speed radar lead rule is already off, so the ghost guard only matters for a second-lead match there.

StoppedGhostFilter: a radar object that first appears while the car is stopped, very close in front, with the camera not
seeing a car, is a reflection, not a car. Its track is left out of the lead pick (get_lead), so it neither holds the stop
nor draws the lead box. It applies only while ALL of these hold:
  1. the track was created while the car was stopped (under GHOST_STOPPED_MS, about 0.7 mph). A car that was already being
     tracked when the car came to a stop keeps its track and is never left out
  2. the car is below the stock low-speed lead speed (V_EGO_STATIONARY, 4 m/s, about 9 mph)
  3. the object is closer than GHOST_MAX_D_M (4.6 m, 15 ft)
  4. the camera's lead confidence (the filtered one radard already keeps) is below the Lead Detection Confidence threshold
Once the camera sees a car (rule 4 fails) or the object is farther than 15 ft, the track counts as normal again.

FarLeadHold: a far, low-confidence lead that the car is not closing on quickly has to stay for FAR_HOLD_S before it counts
as the lead; a far car that blinks on and off then no longer appears and vanishes. The hold applies only to a NEW lead when
there was none, and only while ALL of these hold:
  1. it is at least FAR_MIN_D_M away (61 m, 200 ft)
  2. the camera's confidence for it is below 0.5 (camera-confirmed leads are never held)
  3. at the current closing speed it is more than FAR_MIN_TTC_S away (8 s)
A lead that is already counted is never held, and the radar urgent braking layer (radar_priority) runs after this hold and
still sees every track. Nothing is polled; both use values radard already has each frame.
"""

GHOST_STOPPED_MS = 0.3
GHOST_MAX_D_M = 4.6
FAR_HOLD_S = 0.5
FAR_MIN_D_M = 61.0
FAR_MAX_PROB = 0.5
FAR_MIN_TTC_S = 8.0


class StoppedGhostFilter:
  def __init__(self):
    self.born_stopped: dict[int, bool] = {}

  def track_created(self, track_id: int, v_ego: float) -> None:
    self.born_stopped[track_id] = v_ego < GHOST_STOPPED_MS

  def prune(self, live_ids) -> None:
    for tid in [t for t in self.born_stopped if t not in live_ids]:
      del self.born_stopped[tid]

  def ghost_ids(self, v_ego: float, tracks: dict, camera_prob: float, lead_threshold: float, v_stationary: float) -> set:
    if v_ego >= v_stationary or camera_prob >= lead_threshold:
      return set()
    return {tid for tid, tr in tracks.items() if self.born_stopped.get(tid, False) and tr.dRel < GHOST_MAX_D_M}


class FarLeadHold:
  def __init__(self, dt: float):
    self.dt = dt
    self.counted = False
    self.held_s = 0.0

  def update(self, v_ego: float, present: bool, d_rel: float, v_lead: float, model_prob: float) -> bool:
    """True when this frame's lead counts; False to hold it back (a new far, low-confidence, slowly closing lead)."""
    if not present:
      self.counted, self.held_s = False, 0.0
      return True
    if self.counted:
      return True
    closing = v_ego - v_lead
    far_slow = d_rel >= FAR_MIN_D_M and model_prob < FAR_MAX_PROB and (closing <= 0.0 or d_rel / closing > FAR_MIN_TTC_S)
    if not far_slow:
      self.counted, self.held_s = True, 0.0
      return True
    self.held_s += self.dt
    if self.held_s >= FAR_HOLD_S - 1e-9:
      self.counted = True
      return True
    return False
