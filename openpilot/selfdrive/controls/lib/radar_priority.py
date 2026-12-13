"""Radar priority for a steady, moving, in-lane track (AP1 family with openpilot longitudinal; the Pre-AP Model S with the Bosch
radar retrofit and openpilot longitudinal).

The camera lead can be missing or far wrong while a car ahead in our lane slows down: no camera lead, a camera lead whose range
is off by more than the 25% / 5 m radar association gate, or a camera-only lead dropped by the vision-only gate. A steady radar
track that is clearly a moving car in our lane is then the better source for the lead.

Three small pieces, all of which can only add braking or remove acceleration (nothing here can raise a plan above the set speed
or above what stock would command):

1. RadarPriority.select(): the closest steady moving in-lane track becomes leadOne when radard has no radar-matched lead
   (or the radar-matched lead is more than 25% farther). It is marked with a tiny modelProb (RP_MODEL_PROB) so the planner
   knows it is not camera confirmed. It never replaces a lead that is already closer, and it never replaces one that already
   asks for more braking than the track does. Its acceleration estimate is clamped (lead_dict) so it never predicts a lead
   that speeds up.
2. cap_lead_decel(): while leadOne carries the mark, the lead-derived plan may not brake harder than RP_DECEL_CAP. Once the
   camera confirms (the mark disappears), the stock lead behaviour takes over.
3. inhibit_cruise_accel(): while the marked lead is closing faster than INHIBIT_CLOSING_MS inside INHIBIT_RANGE_M, the cruise
   candidate may not ask for positive acceleration.

Stationary tracks are excluded (overhead signs, parked cars; they need the camera). Stopped cars the camera lines up with by
distance are the stopped lead gate's job (stopped_lead_gate.py): its leads carry their own mark (SLG_MODEL_PROB) and get the same
braking cap here, plus no cruise acceleration at all while the mark is present, plus StoppedGateSettle: the stock lead plan
brakes for a far stopped car only late, so while the mark is present an extra min() candidate asks at once for the constant
decel that stops GAP_M behind it (at most RP_DECEL_CAP, jerk limited). Pure Python, one short loop over the
radar tracks per radard frame, and a 21 sample history only for tracks that are in front of us.
"""
import math
from collections import deque

from openpilot.selfdrive.controls.lib.preap_radar_fusion import fusion_rules_platform
from openpilot.selfdrive.controls.lib.stopped_lead_gate import SLG_MODEL_PROB

LANE_Y_M = 1.3            # median |yRel| of the last 5 samples
PRE_Y_M = 2.6             # tracks farther off than this keep no history
MIN_AGE_S = 0.6           # same track id, in lane and in range, at least this long
WINDOW_S = 1.0
RANGE_MIN_M = 12.0
RANGE_MAX_M = 150.0
MIN_CLOSING_MS = 1.0
MIN_LEAD_SPEED_MS = 4.0 * 0.44704   # 4 mph: slower than this is a stationary or crawling object, left to the camera
DOPPLER_TOL_MS = 2.5      # range slope over the window vs the radar relative speed
GAP_M = 6.0               # standstill gap in the required-decel estimate
REPLACE_FRAC = 1.25       # a radar-matched lead farther than this times the track range is replaced
STOCK_REQ_MAX = 1.0       # m/s^2: a stock lead that already asks for more braking than this is left alone

RP_MODEL_PROB = 0.001     # mark on leadOne.modelProb: radar priority lead, not camera confirmed
RP_DECEL_CAP = 1.5        # m/s^2: strongest braking the lead-derived plan may ask for while the mark is present
# A close marked lead may use the planner's full braking (bend event 2026-12-10); on by default. When the braking needed to stop
# GAP_M behind the marked lead exceeds RP_URGENT_REQ, or its time to collision is under RP_URGENT_TTC_S, the cap rises from
# RP_DECEL_CAP to RP_URGENT_CAP at RP_URGENT_RAMP (1.5 -> 3.5 m/s^2 in 0.25 s), and falls back at RP_URGENT_RELEASE once the lead is
# no longer urgent or no longer marked. Only ever allows more braking; never adds acceleration.
RP_URGENT_ENABLED = True
RP_URGENT_REQ = 1.2           # m/s^2
RP_URGENT_TTC_S = 3.0
RP_URGENT_CAP = 3.5           # m/s^2: stock ACCEL_MIN (panda active floor -3.52)
RP_URGENT_RAMP = 8.0          # m/s^3
RP_URGENT_RELEASE = 2.0       # m/s^3
# Pre-AP (regen only): the pedal is clipped at the Pedal Regen Limit (1.5 m/s^2 at most), so this raise changes the plan, not the car:
# the pedal still asks for its regen floor, and a plan past 1.2 m/s^2 shows the existing "Brake if needed" regen-limit alert.
INHIBIT_CLOSING_MS = 5.0
INHIBIT_RANGE_M = 100.0

CORROBORATE_FRAC = 0.4    # a steady in-lane track within this fraction (or CORROBORATE_MIN_M) of a camera lead corroborates it
CORROBORATE_MIN_M = 10.0

RADAR_PRIORITY_PATH = "/data/params_bogpilot/RadarPriorityLead"


def required_decel(v_ego: float, v_lead: float, d_rel: float) -> float:
  """Constant deceleration needed to match the lead speed with GAP_M left."""
  closing = v_ego - v_lead
  if closing <= 0.0:
    return 0.0
  return closing * closing / (2.0 * max(d_rel - GAP_M, 1.0))


def lead_dict(track, stock_present: bool, stock_a_lead: float) -> dict:
  """leadOne for the track, with the mark. A radar track's acceleration estimate is noisy: it may not predict a lead that speeds up,
  and it never predicts less braking than the lead it replaces."""
  d = track.get_RadarState(RP_MODEL_PROB)
  a = min(d["aLeadK"], 0.0)
  d["aLeadK"] = min(a, stock_a_lead) if stock_present else a
  return d


def is_marked(lead) -> bool:
  """True for a radar priority or stopped lead gate leadOne (radarState message or dict): radar, not camera confirmed."""
  try:
    p = float(lead.modelProb)
    return bool(lead.present) and bool(lead.radar) and (abs(p - RP_MODEL_PROB) < 1e-5 or abs(p - SLG_MODEL_PROB) < 1e-5)
  except Exception:
    return False


def is_stopped_gate_lead(lead) -> bool:
  """True for a stopped lead gate leadOne (stopped_lead_gate.py)."""
  try:
    return bool(lead.present) and bool(lead.radar) and abs(float(lead.modelProb) - SLG_MODEL_PROB) < 1e-5
  except Exception:
    return False


def cap_lead_decel(a_lead: float, lead, cap: float = RP_DECEL_CAP) -> float:
  """The lead-derived plan acceleration, never below -cap (RP_DECEL_CAP unless UrgentDecelCap raised it) while leadOne is marked.
  Only ever raises a_lead."""
  if is_marked(lead):
    return max(a_lead, -max(RP_DECEL_CAP, float(cap)))
  return a_lead


def lead_is_urgent(v_ego: float, lead) -> bool:
  """A marked lead that needs more than RP_URGENT_REQ to stop GAP_M behind, or is closer than RP_URGENT_TTC_S."""
  try:
    if not is_marked(lead):
      return False
    d = float(lead.dRel)
    v_lead = float(lead.vLead)
    closing = v_ego - v_lead
    if not (math.isfinite(d) and math.isfinite(closing)):
      return False
    if required_decel(v_ego, v_lead, d) > RP_URGENT_REQ:
      return True
    return closing > 0.5 and d / closing < RP_URGENT_TTC_S
  except Exception:
    return False


class UrgentDecelCap:
  """The braking cap for marked leads (m/s^2, positive). RP_DECEL_CAP normally; ramps to RP_URGENT_CAP for an urgent lead.
  Any error or RP_URGENT_ENABLED False returns RP_DECEL_CAP (the shipped behaviour)."""
  def __init__(self, dt: float, enabled: bool | None = None):
    self.dt = dt
    self.enabled = RP_URGENT_ENABLED if enabled is None else bool(enabled)
    self.cap = RP_DECEL_CAP

  def update(self, v_ego: float, lead, reset: bool = False) -> float:
    if not self.enabled or reset:
      self.cap = RP_DECEL_CAP
      return self.cap
    try:
      if lead_is_urgent(v_ego, lead):
        self.cap = min(RP_URGENT_CAP, self.cap + RP_URGENT_RAMP * self.dt)
      else:
        self.cap = max(RP_DECEL_CAP, self.cap - RP_URGENT_RELEASE * self.dt)
    except Exception:
      self.cap = RP_DECEL_CAP
    return self.cap


def inhibit_cruise_accel(a_cruise: float, lead) -> float:
  """The cruise candidate, never positive while the marked lead closes fast inside 100 m, or at all while a stopped lead
  gate lead is present (until the camera agrees). Only ever lowers a_cruise."""
  if a_cruise > 0.0 and is_stopped_gate_lead(lead):
    return 0.0
  if a_cruise > 0.0 and is_marked(lead):
    closing = -float(lead.vRel)
    if closing > INHIBIT_CLOSING_MS and float(lead.dRel) < INHIBIT_RANGE_M:
      return 0.0
  return a_cruise


SETTLE_MARGIN = 1.1       # on the constant decel to stop GAP_M behind a stopped lead gate lead
SETTLE_JERK = 2.0         # m/s^3: onset and release rate of the settle request
SETTLE_MIN = 0.05         # m/s^2: smaller requests are ignored


class StoppedGateSettle:
  """Planner side of the stopped lead gate. While leadOne carries the stopped lead gate mark, asks for the constant decel that
  stops GAP_M behind it (times SETTLE_MARGIN, never more than RP_DECEL_CAP), ramped at SETTLE_JERK. Otherwise ramps back to 0.
  The result is only ever used in a min() with the plan, so it can only add braking (it is always <= 0)."""
  def __init__(self, dt: float):
    self.dt = dt
    self.a = 0.0

  def reset(self):
    self.a = 0.0

  def update(self, v_ego: float, lead, reset: bool = False) -> float:
    if reset or not math.isfinite(v_ego):
      self.a = 0.0
      return 0.0
    target = 0.0
    if is_stopped_gate_lead(lead):
      req = required_decel(v_ego, max(float(lead.vLead), 0.0), float(lead.dRel))
      if req >= SETTLE_MIN:
        target = -min(req * SETTLE_MARGIN, RP_DECEL_CAP)
    step = SETTLE_JERK * self.dt
    self.a = min(0.0, self.a + step, max(target, self.a - step))
    return self.a


def vision_corroborated(lead_msg, steady_d) -> bool:
  """A steady in-lane radar track is near the camera lead's range (looser than the association gate)."""
  if not steady_d or len(lead_msg.x) == 0:
    return False
  x = float(lead_msg.x[0]) - 1.52
  tol = max(CORROBORATE_FRAC * x, CORROBORATE_MIN_M)
  return any(abs(d - x) <= tol for d in steady_d)


class RadarPriority:
  def __init__(self, dt: float, enabled: bool = False):
    self.dt = dt
    self.enabled = bool(enabled)
    self._n = int(round(WINDOW_S / dt)) + 1
    self._min = int(round(MIN_AGE_S / dt)) + 1
    self._hist: dict[int, deque] = {}
    self.steady_d: tuple = ()   # range of every steady in-lane track (any speed), for the camera corroboration check
    self.cand = None            # closest steady moving closing track

  def reset(self):
    self._hist.clear()
    self.steady_d = ()
    self.cand = None

  def update(self, v_ego: float, tracks: dict) -> None:
    self.cand = None
    if not self.enabled or not math.isfinite(v_ego):
      self.steady_d = ()
      return
    hist = self._hist
    seen = set()
    steady = []
    best = None
    for tid, t in tracks.items():
      d = t.dRel
      y = t.yRel
      if d < 5.0 or d > RANGE_MAX_M or abs(y) > PRE_Y_M:
        continue
      seen.add(tid)
      h = hist.get(tid)
      if h is None:
        h = hist[tid] = deque(maxlen=self._n)
      h.append((d, y))
      if len(h) < self._min:
        continue
      ys = sorted(abs(s[1]) for s in list(h)[-5:])
      if ys[len(ys) // 2] > LANE_Y_M:
        continue
      slope = (d - h[0][0]) / ((len(h) - 1) * self.dt)
      if abs(slope - t.vRel) > DOPPLER_TOL_MS:
        continue
      steady.append(d)
      if (d >= RANGE_MIN_M and -t.vRel >= MIN_CLOSING_MS and t.vLead >= MIN_LEAD_SPEED_MS and
              (best is None or d < best.dRel)):
        best = t
    if len(hist) > len(seen):
      for k in [k for k in hist if k not in seen]:
        del hist[k]
    self.steady_d = tuple(steady)
    self.cand = best

  def select(self, v_ego: float, present: bool, d_rel: float, v_lead: float, radar: bool, track_id: int):
    """The track to publish as leadOne instead of the stock lead, or None to keep the stock lead."""
    c = self.cand
    if c is None:
      return None
    if not present:
      return c
    if track_id == c.identifier or c.dRel >= d_rel:
      return None
    if radar and c.dRel * REPLACE_FRAC >= d_rel:
      return None
    stock_req = required_decel(v_ego, v_lead, d_rel)
    if stock_req > STOCK_REQ_MAX or required_decel(v_ego, c.vLead, c.dRel) < stock_req:
      return None
    return c


def radar_priority_enabled(fingerprint, op_long: bool, path: str = RADAR_PRIORITY_PATH, preap_radar: bool = False) -> bool:
  """AP1 family with openpilot longitudinal; the Pre-AP Model S only with openpilot longitudinal and the Bosch radar retrofit on
  (preap_radar). On unless the file holds "0". Read once at start."""
  if not fusion_rules_platform(fingerprint, op_long, preap_radar):
    return False
  try:
    with open(path) as f:
      return f.read().strip() != "0"
  except OSError:
    return True
