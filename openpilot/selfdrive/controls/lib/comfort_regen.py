"""Comfort regen braking v2 for Pre-AP Model S (iBooster included), setting RegenComfortBrake.

Only with openpilot longitudinal. On the AP1 Model X that is openpilot longitudinal on (Disable openpilot Longitudinal Control off); with stock cruise the X is unchanged.

The stock 0.11.2 lead MPC, its desired gap and its constraints stay unmodified. This layer runs after the planner has picked
its acceleration and can only ask for more braking: final = min(stock, comfort).

It acts only for a radar-confirmed lead that is closing. It works out the constant decel that would settle the car at the
stock steady-state following gap (t_follow * v_lead + STOP_DISTANCE) using all of the remaining distance:

  a_req = v_close^2 / (2 * max(d_rel - d_desired, EPS))

with the lead speed filtered over about 1 s, so a short brake tap is not treated as a full stop (stock still owns real stops).
While a_req is gentle (at most A_GENTLE_ON, about 2 mph/s) the layer asks for -a_req. When more is needed it releases and
stock owns the stop, so the layer never adds a hard stop. Only the comfort request's onset and release are jerk-limited; a
stronger stock request always wins at once through the min(), so cut-ins and hard lead braking keep the stock response.
Inactive while not engaged, in gas override and at standstill. Set-speed changes, cancel and the accelerator are untouched.
"""
import math

from opendbc.car.tesla_ap1 import tesla_tuning as _tt   # Settings > Vehicle > Tesla Tuning (shipped value unless saved)
from opendbc.car.tesla_ap1.regen_aware import braking_lead_decel

STOP_DISTANCE = 6.0      # m, must equal long_mpc.STOP_DISTANCE (checked in tests)
A_GENTLE_ON = _tt.get("ComfortRegenMaxDecel", 0.9)        # m/s^2: enter only when the settle decel is at most this (about 2.0 mph/s); also the request cap
A_GENTLE_OFF = 1.1 + (A_GENTLE_ON - 0.9)       # m/s^2: once active, release when more than this is needed (hysteresis against chatter)
A_MIN_ACTIVE = 0.05      # m/s^2: ignore negligible requests
MARGIN = 1.05            # small margin on a_req, still capped at A_GENTLE_ON
CLOSING_MIN = 0.5        # m/s (about 1.1 mph): below this the lead is not closing
EPS = 1.0                # m: distance floor for a_req
LEAD_V_TAU = 1.0         # s: lead speed filter time constant
JERK_ON = _tt.get("ComfortRegenOnsetJerk", 0.75)           # m/s^3: comfort onset
JERK_OFF = _tt.get("ComfortRegenReleaseJerk", 1.0)           # m/s^3: comfort release

# Pre-AP Bosch radar retrofit only: radar + camera corroborated braking-lead early regen (ported from the AP1/AP2
# LeadRegenController path). Uses radard's vLeadK / aLeadK directly, so the 1 s lead speed filter does not delay onset.
# Beta-tester tunables: raise the thresholds to make it less eager, lower them to start earlier.
PREAP_BRAKING_CAM_PROB = 0.80
PREAP_BRAKING_CAM_PROB_OFF = 0.65        # minimum camera lead prob to corroborate a radar-decelerating lead
PREAP_BRAKING_A_ON = -0.50           # m/s^2: radar aLeadK to enter
PREAP_BRAKING_A_OFF = -0.25          # m/s^2: radar aLeadK hysteresis release
PREAP_BRAKING_A_REQ_ON = 0.25        # m/s^2: minimum projected decel to start
PREAP_BRAKING_A_REQ_OFF = 0.10       # m/s^2: projected decel hysteresis release
PREAP_BRAKING_V_LEAD_MARGIN = 1.5    # m/s: ignore a much faster lead pulling away that taps its brakes
PREAP_BRAKING_JERK_BASE = 1.0        # m/s^3: onset jerk = clip(base + slope * |aLeadK|, min, max)
PREAP_BRAKING_JERK_SLOPE = 0.25
PREAP_BRAKING_JERK_MIN = 1.2         # m/s^3
PREAP_BRAKING_JERK_MAX = 1.5         # m/s^3
# The request is capped at A_GENTLE_ON (ComfortRegenMaxDecel, default 0.9 m/s^2), the existing Pre-AP comfort regen ceiling.


def settle_decel(v_ego, v_lead, d_rel, t_follow):
  """Constant decel (m/s^2, >= 0) that brings the closing speed to zero at the stock steady gap. inf when there is no room."""
  v_close = v_ego - v_lead
  if v_close <= 0.0:
    return 0.0
  space = d_rel - (t_follow * max(v_lead, 0.0) + STOP_DISTANCE)
  return v_close * v_close / (2.0 * max(space, EPS)) if space > 0.0 else math.inf


def comfort_regen_platform(CP):
  """Pre-AP only (iBooster included). AP1 and AP2 use the merged LeadRegenController candidate."""
  try:
    from opendbc.car.tesla_ap1.values import CAR
  except Exception:
    return False
  return (str(CP.carFingerprint) == str(CAR.TESLA_PREAP_MODELS)
          and bool(CP.openpilotLongitudinalControl))


def comfort_regen_enabled(CP):
  if not comfort_regen_platform(CP):
    return False
  try:
    from opendbc.car.tesla_ap1.regen_brake import regen_comfort_brake_enabled
    return bool(regen_comfort_brake_enabled(str(CP.carFingerprint)))
  except Exception:
    return False


def preap_radar_retrofit_comfort(CP):
  """True only for the Pre-AP Model S with openpilot longitudinal and the Bosch radar retrofit on. Fails closed."""
  if CP is None or not comfort_regen_platform(CP):
    return False
  try:
    from openpilot.selfdrive.controls.lib.preap_radar_fusion import preap_radar_fusion_platform
    return bool(preap_radar_fusion_platform(CP.carFingerprint, bool(CP.openpilotLongitudinalControl), CP.radarUnavailable))
  except Exception:
    return False


class ComfortRegen:
  def __init__(self, CP=None, dt=0.05, enabled=None):
    self.dt = dt
    self.enabled = comfort_regen_enabled(CP) if enabled is None else bool(enabled)
    self.radar_retrofit = bool(self.enabled and preap_radar_retrofit_comfort(CP))
    self.reset()

  def reset(self):
    self.request = None       # current jerk-limited comfort accel (m/s^2), None when idle
    self.gentle = False       # hysteresis state of the gentle band
    self.v_lead_f = None
    self.track_id = None
    self.a_req = 0.0
    self.target = None
    self.braking_active = False   # corroborated braking-lead path (Pre-AP radar retrofit only)
    self.braking_drives = False   # that path is the strongest comfort request this tick
    self.braking_jerk = None

  def _lead_speed(self, lead):
    tid = int(getattr(lead, "radarTrackId", -1))
    if self.v_lead_f is None or tid != self.track_id:
      self.v_lead_f = float(lead.vLead)
      self.track_id = tid
    else:
      alpha = self.dt / (LEAD_V_TAU + self.dt)
      self.v_lead_f += alpha * (float(lead.vLead) - self.v_lead_f)
    return self.v_lead_f

  def _target(self, v_ego, lead, t_follow):
    """Comfort accel target (<= 0) or None when the layer wants nothing."""
    if lead is None or not bool(getattr(lead, "present", False)) or not bool(getattr(lead, "radar", False)):
      self.v_lead_f = None
      self.gentle = False
      self.braking_active = False
      self.braking_drives = False
      return None
    v_lead = self._lead_speed(lead)
    a_req = settle_decel(v_ego, v_lead, float(lead.dRel), t_follow)
    self.a_req = a_req
    if v_ego - v_lead < CLOSING_MIN:
      self.gentle = False
      if not self.radar_retrofit:
        return None
      # Retrofit: the lead may have just started braking before the filtered closing speed reaches CLOSING_MIN.
      return self._combine(None, v_ego, lead)
    limit = A_GENTLE_OFF if self.gentle else A_GENTLE_ON
    self.gentle = A_MIN_ACTIVE <= a_req <= limit
    base = -min(a_req * MARGIN, A_GENTLE_ON) if self.gentle else None
    return self._combine(base, v_ego, lead)

  def _combine(self, base, v_ego, lead):
    # Lowest of the existing gentle request and the corroborated braking-lead request (retrofit only).
    brk = self._braking_target(v_ego, lead) if self.radar_retrofit else None
    self.braking_drives = brk is not None and (base is None or brk < base)
    if self.braking_drives:
      return brk
    return base

  def _braking_target(self, v_ego, lead):
    """Corroborated braking-lead comfort accel (<= 0, capped at A_GENTLE_ON) or None."""
    v_lead_k = float(getattr(lead, "vLeadK", lead.vLead))
    a_lead = float(getattr(lead, "aLeadK", 0.0))
    cam_prob = float(getattr(lead, "modelProb", 0.0))
    a_thresh = PREAP_BRAKING_A_OFF if self.braking_active else PREAP_BRAKING_A_ON
    req_thresh = PREAP_BRAKING_A_REQ_OFF if self.braking_active else PREAP_BRAKING_A_REQ_ON
    cam_thresh = PREAP_BRAKING_CAM_PROB_OFF if self.braking_active else PREAP_BRAKING_CAM_PROB
    if not (math.isfinite(v_lead_k) and math.isfinite(a_lead) and math.isfinite(cam_prob)
            and cam_prob >= cam_thresh and a_lead <= a_thresh
            and v_lead_k <= v_ego + PREAP_BRAKING_V_LEAD_MARGIN):
      self.braking_active = False
      return None
    req = braking_lead_decel(v_ego, v_lead_k, a_lead, float(lead.dRel))
    self.braking_active = req >= req_thresh
    if not self.braking_active:
      return None
    self.braking_jerk = min(max(PREAP_BRAKING_JERK_BASE + PREAP_BRAKING_JERK_SLOPE * (-a_lead),
                                PREAP_BRAKING_JERK_MIN), PREAP_BRAKING_JERK_MAX)
    return -min(req * MARGIN, A_GENTLE_ON)

  def update(self, stock_accel, *, engaged, gas_pressed, standstill, v_ego, lead, t_follow, a_prev=None):
    """Returns the final accel: stock_accel, or something lower. Never higher than stock_accel."""
    stock_accel = float(stock_accel)
    if not self.enabled:
      return stock_accel
    if not engaged or gas_pressed or standstill or not math.isfinite(t_follow):
      self.reset()
      return stock_accel
    target = self._target(float(v_ego), lead, float(t_follow))
    self.target = target
    if self.request is None:
      if target is None or target >= stock_accel:
        return stock_accel
      seed = float(a_prev) if (a_prev is not None and math.isfinite(float(a_prev))) else stock_accel
      self.request = min(seed, stock_accel) if seed < stock_accel else seed  # start from actual prior accel
    goal = target if target is not None else math.inf
    jerk_on = self.braking_jerk if (self.braking_drives and self.braking_jerk is not None) else JERK_ON
    if goal < self.request:
      self.request = max(goal, self.request - jerk_on * self.dt)
    else:
      self.request = min(goal, self.request + JERK_OFF * self.dt)
    if self.request >= stock_accel and (target is None or target >= stock_accel):
      self.request = None              # released into stock: idle
      return stock_accel
    return min(stock_accel, self.request)
