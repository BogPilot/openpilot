"""Opt-in and off by default: a radar-only lead for a close, closing, MOVING car in our lane that the camera has not
confirmed yet (for example an unlit car at night). Stock radard only promotes a radar track to a lead when the vision model's
lead matches it, so such a car is ignored until the camera sees it.

Runs on the AP1 Model S / X with openpilot longitudinal and on the Pre-AP Model S with the Bosch radar retrofit and openpilot
longitudinal, only when the file switch is on.

Gating comes from a false-positive review of logged AP1 drives (private notes, radar_only_lead_fp_20261122). Without the
moving-target gate about 85% of radar-only in-lane candidates were overhead signs/bridges or stationary roadside clutter;
with it the rate fell to about 7 per hour of driving with about 1 in 5 still adjacent-lane cars, so the defaults stay strict:
  - ego at least MIN_EGO_MS (about 11 mph)
  - track 2 m to MAX_DREL_M (about 200 ft) ahead
  - lateral offset from the model's planned path at that distance at most MAX_LAT_M
  - closing at least MIN_CLOSING_MS
  - the track itself moving at least MIN_TARGET_MS, and never seen below STATIONARY_MS (stationary objects are excluded
    outright: overhead structures and clutter look like stopped cars to this radar)
  - all of the above held for PERSIST_S without a break
  - no vision lead within VISION_MATCH_M of the track (the camera has not confirmed it) and no existing lead closer
Not handled here (follow-ups before any build): a decel cap while the lead is radar-only, a UI toggle, and an alert.
"""
import math

import numpy as np

MIN_EGO_MS = 5.0          # 11 mph
MAX_DREL_M = 60.0         # about 200 ft
MAX_LAT_M = 0.9
MIN_CLOSING_MS = 1.0      # 2 mph
MIN_TARGET_MS = 3.0       # 7 mph
STATIONARY_MS = 1.5
PERSIST_S = 1.0
VISION_MATCH_M = 8.0
RADAR_TO_CAMERA = 1.52


def path_lateral_offset(d_rel: float, y_rel: float, path_x, path_y) -> float | None:
  """Radar yRel is left-positive, model path y is right-positive: the offset from the path is yRel + path_y(x)."""
  if path_x is None or path_y is None or len(path_x) < 2 or len(path_x) != len(path_y):
    return None
  x = d_rel + RADAR_TO_CAMERA
  if x > path_x[-1]:
    return None
  return float(y_rel + np.interp(x, path_x, path_y))


class RadarOnlyLeadGate:
  def __init__(self, dt: float, enabled: bool = False):
    self.dt = dt
    self.enabled = bool(enabled)
    self._held: dict[int, float] = {}
    self._was_stationary: set[int] = set()

  def reset(self):
    self._held.clear()
    self._was_stationary.clear()

  def update(self, v_ego: float, tracks: dict, path_x, path_y, vision_leads_x=(), current_lead_d: float | None = None):
    """-> the chosen Track or None. tracks: radard Track objects (dRel, yRel, vRel, vLead). vision_leads_x: model lead
    distances (prob above the lead threshold) in radar frame. current_lead_d: dRel of the lead radard already picked."""
    for tid in list(self._held):
      if tid not in tracks:
        self._held.pop(tid, None)
    self._was_stationary &= set(tracks)
    if not self.enabled or not math.isfinite(v_ego) or v_ego < MIN_EGO_MS:
      self._held.clear()
      return None
    best = None
    for tid, tr in tracks.items():
      v_abs = float(tr.vLead)
      if v_abs < STATIONARY_MS:
        self._was_stationary.add(tid)
      lat = path_lateral_offset(tr.dRel, tr.yRel, path_x, path_y)
      ok = (lat is not None and 2.0 < tr.dRel <= MAX_DREL_M and abs(lat) <= MAX_LAT_M and -tr.vRel >= MIN_CLOSING_MS
            and v_abs >= MIN_TARGET_MS and tid not in self._was_stationary
            and not any(abs(x - tr.dRel) < VISION_MATCH_M for x in vision_leads_x))
      if not ok:
        self._held.pop(tid, None)
        continue
      self._held[tid] = self._held.get(tid, 0.0) + self.dt
      if self._held[tid] + 1e-9 >= PERSIST_S and (best is None or tr.dRel < best.dRel):
        best = tr
    if best is not None and current_lead_d is not None and current_lead_d <= best.dRel:
      return None
    return best
