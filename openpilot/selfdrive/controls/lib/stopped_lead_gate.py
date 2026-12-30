"""Stopped lead gate: brake for a stopped car in our lane that the radar sees and the camera confirms by distance only
(AP1 Model S, the AP1 Model X with openpilot longitudinal, and the Pre-AP Model S with openpilot longitudinal and the Bosch radar
retrofit on). On by default; the AP1StoppedLeadGate setting turns it off.

Why: the camera often sees a stopped car far ahead but reads it as moving at 30+ mph. Stock radard then throws away the
radar's correct "stopped" reading (the speed sanity check in match_vision_to_track) and the planner follows a "moving"
car until the driver brakes. Radar Priority (radar_priority.py) only takes moving cars (4 mph and up) on purpose.

The gate (replay study X1, minus the radar height filter, which radarTracks does not carry):
  - ego at least MIN_EGO_MS (11 mph)
  - a radar track RANGE_MIN_M to RANGE_MAX_M ahead (49 to 492 ft), ground speed MIN_V_MS to MAX_V_MS (stopped or
    crawling, never oncoming), closing at least MIN_CLOSING_MS, with its range change matching the radar's own speed
  - within PATH_M (about 3 ft) of the model's planned path at the track's distance (not the car's straight-ahead axis)
  - all of the above for PERSIST_S on the same track id, and in at least CORR_FRAC of those frames a camera lead
    (stopped or slow: at most CAM_MAX_V_MS, or below CAM_MOVING_FRAC of our speed; prob at least CAM_PROB) within
    CAM_MATCH_FRAC of the track's range that no moving radar car in our path explains (so a car driving under a bridge does
    not "confirm" the bridge, and a camera car moving at about our speed near a stationary roadside return does not either)
  - only when the planner has no closer lead and no slow lead at about that range already, and the leads it already has
    ask for no more than STOCK_REQ_MAX of braking (so the 1.5 m/s2 cap can never brake less than the stock leads would)
Once it fires it keeps the track while the geometry holds and the camera still lines up at least once per HOLD_CORR_S.

What it does: the track becomes leadOne with the SLG_MODEL_PROB mark. The planner then (radar_priority.py) caps the
lead-derived braking at 1.5 m/s2 and holds cruise acceleration at zero while the mark is present. When the camera agrees
(its lead matches the track and the stock match takes it), the mark disappears and the stock planner takes over.
It can only add braking: it never replaces a closer lead, and leadOne becomes a closer, slower lead or appears where
there was none. Nothing here touches the set speed, the tap latch or any cruise target.
"""
import math
from collections import deque

from openpilot.selfdrive.controls.lib.preap_radar_fusion import fusion_rules_platform

MIN_EGO_MS = 11 * 0.44704      # 11 mph
RANGE_MIN_M = 15.0             # 49 ft
RANGE_MAX_M = 150.0            # 492 ft
MIN_V_MS = -1.5                # not oncoming
MAX_V_MS = 4.0                 # stopped or crawling (Radar Priority takes moving cars from here up)
MIN_CLOSING_MS = 1.0
DOPPLER_TOL_MS = 2.5
PATH_M = 1.0                   # about 3 ft from the planned path
PRE_PATH_M = 2.5               # tracks farther off keep no history
PERSIST_S = 0.5
CORR_FRAC = 0.6
CAM_PROB = 0.15
CAM_MATCH_FRAC = 0.2
CAM_MAX_V_MS = 8.0             # 18 mph: a camera lead this slow always counts as stopped or slow
CAM_MOVING_FRAC = 0.8          # faster than that and at 80% of our speed or more: a moving car the camera tracks, not a
                               # confirmation of a stationary radar object (the camera reads a real stopped car well below it)
MOVING_MS = 4.0                # a radar car this fast in our path near the camera range explains the camera lead
MOVING_PATH_M = 2.0
MOVING_MATCH_M = 8.0
SLOW_LEAD_MS = 4.0             # the planner already has a slow lead at about this range: nothing to add
HOLD_CORR_S = 1.0
STOCK_REQ_MAX = 1.0            # m/s2: leads that already ask for more braking than this are left to the stock planner
RADAR_TO_CAMERA = 1.52
SLG_MODEL_PROB = 0.002         # mark on leadOne.modelProb: stopped lead gate, not camera confirmed
START_REQ_MAX = 3.0            # m/s2 and START_REQ_RANGE_M: a new track that first qualifies closer than 100 m (328 ft) and would
START_REQ_RANGE_M = 100.0      # already need more than 3 m/s2 to stop behind is not taken. In replay every real stopped car the
                               # gate caught first needed 2.1 m/s2 or less; returns that only line up this late and this close
                               # were overhead signs, bridges and roadside objects. Farther out (a highway queue) there is no limit.
GAP_M = 6.0                    # same standstill gap as radar_priority.required_decel

STOPPED_LEAD_GATE_KEY = "AP1StoppedLeadGate"
STOPPED_LEAD_GATE_PATH = "/data/params_bogpilot/" + STOPPED_LEAD_GATE_KEY


def path_offset(d_rel: float, y_rel: float, path_x, path_y) -> float:
  """Sideways gap (m) between a radar track and the model's planned path at the track's distance. radar yRel is
  left-positive and model y is right-positive, so the gap is yRel + path y. Past the end of the path: linear extension
  of its last part. nan without a usable path."""
  n = len(path_x)
  if n < 2 or len(path_y) != n:
    return math.nan
  x = d_rel + RADAR_TO_CAMERA
  if x <= path_x[-1]:
    # np.interp without numpy (path_x is increasing)
    lo, hi = 0, n - 1
    if x <= path_x[0]:
      return y_rel + path_y[0]
    while hi - lo > 1:
      mid = (lo + hi) // 2
      if path_x[mid] <= x:
        lo = mid
      else:
        hi = mid
    dx = path_x[hi] - path_x[lo]
    py = path_y[lo] if dx <= 0 else path_y[lo] + (path_y[hi] - path_y[lo]) * (x - path_x[lo]) / dx
    return y_rel + py
  k = max(0, n - 4)
  dx = path_x[-1] - path_x[k]
  s = (path_y[-1] - path_y[k]) / dx if dx > 1.0 else 0.0
  return y_rel + path_y[-1] + s * (x - path_x[-1])


def stopped_lead_gate_enabled(fingerprint, op_long: bool, path: str = STOPPED_LEAD_GATE_PATH, preap_radar: bool = False) -> bool:
  """AP1 Model S, and the AP1 Model X with openpilot longitudinal; the Pre-AP Model S only with openpilot longitudinal and the
  Bosch radar retrofit on (preap_radar, from preap_radar_fusion.preap_radar_fusion_platform). On unless the file holds "0"
  (or "false"/"off"). Read once when radard starts (the next car start)."""
  if not fusion_rules_platform(fingerprint, op_long, preap_radar):
    return False
  try:
    with open(path) as f:
      return f.read().strip().lower() not in ("0", "false", "off")
  except OSError:
    return True


def set_stopped_lead_gate(enabled: bool, path: str = STOPPED_LEAD_GATE_PATH) -> None:
  import os
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, "w") as f:
    f.write("1" if enabled else "0")


class StoppedLeadGate:
  def __init__(self, dt: float, enabled: bool = False):
    self.dt = dt
    self.enabled = bool(enabled)
    self._n = int(round(PERSIST_S / dt)) + 1
    self._hist: dict[int, deque] = {}    # track id -> (d, corroborated) for consecutive in-gate frames
    self.active_id = -1                  # the track the gate is braking for
    self._last_corr = 0.0                # seconds since the active track was last camera-confirmed
    self._rp_handed_ids: set[int] = set()  # track ids recently followed by RadarPriority (still alive in tracks)

  def reset(self):
    self._hist.clear()
    self.active_id = -1
    self._last_corr = 0.0
    self._rp_handed_ids.clear()

  def _geometry_ok(self, t, path_x, path_y) -> bool:
    d = t.dRel
    if not (RANGE_MIN_M <= d <= RANGE_MAX_M):
      return False
    if not (MIN_V_MS <= t.vLead <= MAX_V_MS) or -t.vRel < MIN_CLOSING_MS:
      return False
    off = path_offset(d, t.yRel, path_x, path_y)
    return math.isfinite(off) and abs(off) <= PATH_M

  @staticmethod
  def _camera_corroborates(d, cam_prob, cam_d, moving_d, cam_v=None, v_ego=0.0, skip_cam_speed: bool = False) -> bool:
    if cam_prob < CAM_PROB or not math.isfinite(cam_d) or abs(cam_d - d) > CAM_MATCH_FRAC * d:
      return False
    if not skip_cam_speed and cam_v is not None and not (math.isfinite(cam_v) and cam_v <= max(CAM_MAX_V_MS, CAM_MOVING_FRAC * float(v_ego))):
      return False   # the camera sees a moving car there (or no speed): that does not confirm a stopped radar object
    tol = max(MOVING_MATCH_M, CAM_MATCH_FRAC * cam_d)
    return not any(abs(m - cam_d) <= tol for m in moving_d)

  def update(self, v_ego: float, tracks: dict, cam_prob: float, cam_d: float, path_x, path_y,
             lead_present: bool, lead_d: float, lead_v: float, stock_req: float = 0.0, lead_radar: bool = True,
             cam_v: float | None = None, rp_track_id: int = -1):
    """The track to publish as leadOne (with the SLG mark), or None to keep leadOne as it is. stock_req: the braking
    (m/s2, positive) the current leadOne / leadTwo already ask for (radar_priority.required_decel). cam_v: the camera
    lead's speed (m/s); radard always passes it, None skips the speed check."""
    if not self.enabled or not math.isfinite(v_ego) or v_ego < MIN_EGO_MS:
      self.reset()
      return None
    if rp_track_id >= 0:
      self._rp_handed_ids.add(int(rp_track_id))
    if self._rp_handed_ids:
      self._rp_handed_ids.intersection_update(tracks)
    moving_d = []
    for t in tracks.values():
      if t.vLead >= MOVING_MS:
        off = path_offset(t.dRel, t.yRel, path_x, path_y)
        if math.isfinite(off) and abs(off) <= MOVING_PATH_M:
          moving_d.append(t.dRel)
    hist = self._hist
    seen = set()
    best = None
    for tid, t in tracks.items():
      if not self._geometry_ok(t, path_x, path_y):
        continue
      seen.add(tid)
      h = hist.get(tid)
      if h is None:
        h = hist[tid] = deque(maxlen=self._n)
      corr = self._camera_corroborates(t.dRel, cam_prob, cam_d, moving_d, cam_v, v_ego, skip_cam_speed=(tid in self._rp_handed_ids))
      h.append((t.dRel, corr))
      if tid == self.active_id:
        self._last_corr = 0.0 if corr else self._last_corr + self.dt
        if self._last_corr <= HOLD_CORR_S and (best is None or t.dRel < best.dRel):
          best = t
        continue
      if len(h) < self._n:
        continue
      closing = v_ego - t.vLead
      if (t.dRel < START_REQ_RANGE_M and closing > 0.0 and
          closing * closing / (2.0 * max(t.dRel - GAP_M, 1.0)) > START_REQ_MAX):
        continue
      if sum(1 for s in h if s[1]) < CORR_FRAC * len(h):
        continue
      slope = (h[-1][0] - h[0][0]) / ((len(h) - 1) * self.dt)
      if abs(slope - t.vRel) > DOPPLER_TOL_MS:
        continue
      if best is None or t.dRel < best.dRel:
        best = t
    for k in [k for k in hist if k not in seen]:
      del hist[k]
    if best is None:
      self.active_id = -1
      return None
    # Only add braking: never replace a closer lead, leave a slow lead the planner already has at about this range, and
    # leave leads that already brake harder than STOCK_REQ_MAX to the stock planner.
    if not (stock_req <= STOCK_REQ_MAX):
      self.active_id = -1
      return None
    if lead_present and math.isfinite(lead_d):
      # A closer lead stays, except a camera-only lead that lines up with this track by distance: that is the camera's
      # view of the same stopped car (it often reads a stopping car as still moving and a little closer than it is), so
      # the radar's stopped reading replaces it. A closer radar-backed lead (a real car between us) always stays.
      same_object = (not lead_radar) and abs(lead_d - best.dRel) <= CAM_MATCH_FRAC * best.dRel
      if lead_d <= best.dRel and not same_object:
        self.active_id = -1
        return None
      if lead_v < SLOW_LEAD_MS and abs(lead_d - best.dRel) <= max(0.25 * best.dRel, 5.0):
        self.active_id = -1
        return None
    if best.identifier != self.active_id:
      self._last_corr = 0.0
    self.active_id = best.identifier
    return best
