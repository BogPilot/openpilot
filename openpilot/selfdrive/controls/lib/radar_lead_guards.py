"""AP1 radar lead guards (AP1 Model S, and the AP1 Model X with openpilot longitudinal; the cars the AP1 lead glitch filter
runs on). Every other car keeps the stock leads.

StoppedGhostFilter: a radar object that first appears while the car is stopped, very close in front, with the camera not
seeing a car, is a reflection, not a car. Its track is left out of the lead pick (get_lead), so it neither holds the stop
nor draws the lead box. It applies only while ALL of these hold:
  1. the track was created while the car was stopped (under GHOST_STOPPED_MS, about 0.7 mph). A car that was already being
     tracked when the car came to a stop keeps its track and is never left out
  2. the car is below the stock low-speed lead speed (V_EGO_STATIONARY, 4 m/s, about 9 mph)
  3. the object is closer than GHOST_MAX_D_M (4.6 m, 15 ft)
  4. the camera's lead confidence (the filtered one radard already keeps) is below the Lead Detection Confidence threshold
Once the camera sees a car (rule 4 fails) or the object is farther than 15 ft, the track counts as normal again.
Nothing is polled; it uses values radard already has each frame.
"""

GHOST_STOPPED_MS = 0.3
GHOST_MAX_D_M = 4.6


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

