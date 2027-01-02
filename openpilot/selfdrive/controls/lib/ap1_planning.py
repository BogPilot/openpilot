"""AP1 / AP2 planner bridge. No solver layout changes or weakened braking limits."""
import math
import numpy as np
from openpilot.selfdrive.controls.lib.curve_speed_planner import RegenAccelEstimator
from openpilot.selfdrive.controls.lib.radar_priority import is_marked as _is_rp_marked
from opendbc.car.tesla_ap1.regen_aware import (
  LEAD_STOPPED_SPEED, LeadRegenController, RegenPowerEstimator, regen_aware_enabled, regen_capacity, regen_car, model_stop_distance,
)

AP1 = "TESLA_AP1_MODELS"
AP1_X = "TESLA_AP1_MODELX"
AP2_S = "TESLA_AP2_MODELS"
AP2_X = "TESLA_AP2_MODELX"
PREAP = "TESLA_PREAP_MODELS"

# AP1 cruise (set-speed) reaction shaping, used by longitudinal_planner.get_cruise_accel for AP1/AP2 only.
AP1_CRUISE_GAIN = 0.30       # (m/s^2) per (m/s) of v_cruise - v_ego; 1.0 is the stock 0.11.2 law
AP1_CRUISE_J_SCALE = 0.40    # scale on stock J_CRUISE_VALS (1.6/1.2/0.8/0.6 m/s^3 over 0/10/25/40 m/s)


def lead_present(lead):
  # Schema name changed in 0.11; do not change either track's wire format.
  return bool(getattr(lead, "present", getattr(lead, "status", False)))


def _trim_profile(fingerprint):
  try:
    from opendbc.car.tesla_ap1.trims import profile_for
    return profile_for(fingerprint)
  except Exception:
    return None


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


def drive_inputs(bp):
  """(front torque Nm, front rpm, rear rpm per m/s, front rpm per m/s) from carState.bogpilot. The front values are None
  unless the car is a detected dual-motor car with a fresh 0x186 frame; the rpm per m/s are None when not positive."""
  dual = int(getattr(bp, "ap1DriveLayout", 0) or 0) == 2
  front_tq = _finite(getattr(bp, "ap1FrontMotorTorqueNm", None)) if dual else None
  front_rpm = _finite(getattr(bp, "ap1FrontMotorRpm", None)) if dual else None
  rear_k = _finite(getattr(bp, "ap1RearRpmPerMs", None))
  front_k = _finite(getattr(bp, "ap1FrontRpmPerMs", None)) if dual else None
  return (front_tq, front_rpm, rear_k if rear_k and rear_k > 0 else None, front_k if front_k and front_k > 0 else None)


class Ap1Planning:
  def __init__(self, CP, dt):
    # Set-speed reaction shaping: AP1 and AP2 Model S/X, only with openpilot longitudinal.
    self.active = CP.carFingerprint in (AP1, AP1_X, AP2_S, AP2_X) and CP.openpilotLongitudinalControl
    # Pre-AP uses the same follow-distance seconds when an AP1 stalk is parsed; merged lead regen is AP1/AP2-only.
    # No-lead downhill regen hold: Pre-AP with openpilot longitudinal too, capped by the pedal's own regen limit.
    self.downhill_hold_platform = self.active or (CP.carFingerprint == PREAP and CP.openpilotLongitudinalControl)
    self.stalk_follow_active = CP.carFingerprint in (AP1, AP1_X, AP2_S, AP2_X, PREAP) and CP.openpilotLongitudinalControl
    # Merged lead regen candidate: AP1 and AP2 Model S/X with openpilot longitudinal, controlled by RegenComfortBrake.
    regen_platform = CP.carFingerprint in (AP1, AP1_X, AP2_S, AP2_X) and CP.openpilotLongitudinalControl
    self.regen_enabled = bool(regen_platform) and regen_aware_enabled(CP.carFingerprint)
    self.dt = dt
    # Trim profile (opendbc tesla_ap1/trims.py), read once here at planner start: the picked trim's mass (Auto keeps the
    # base mass), the rpm per m/s seeds and, on a dual-motor car, the front + rear regen. Never fails the planner.
    car = regen_car(CP.carFingerprint, _trim_profile(CP.carFingerprint) if regen_platform else None)
    self.power = RegenPowerEstimator(car=car)
    self.regen_accel = RegenAccelEstimator(car=car)
    self.lead_regen = LeadRegenController(car=car)
    self.last_p_kw: float = self.power.p_kw
    self.last_a_regen: float | None = None

  def t_follow(self, CS, enabled):
    if not self.stalk_follow_active or not enabled:
      return None
    seconds = float(CS.bogpilot.ap1StalkFollowS)
    if not math.isfinite(seconds) or not 1.0 <= seconds <= 1.75:
      return None
    # Detent 1 is the existing traffic profile (0.5 s stopped -> 1 s cruising).
    return float(np.interp(CS.vEgo, [0.0, 5.0], [0.5, 1.0])) if abs(seconds - 1.0) < 1e-3 else seconds

  def update_regen_accel(self, CS, v_ego, a_prev):
    """Update the single shared RegenAccelEstimator once per tick when canValid is True."""
    if not getattr(CS, 'canValid', True):
      return self.regen_accel.a_regen
    bp = CS.bogpilot
    front_tq, _front_rpm, rear_k, front_k = drive_inputs(bp)
    return self.regen_accel.update(
      v_ego, getattr(CS, 'aEgo', a_prev), self.dt,
      brake_pressed=bool(getattr(CS, 'brakePressed', False)),
      motor_torque_nm=bp.ap1MotorTorqueNm, front_torque_nm=front_tq,
      rpm_per_ms=rear_k, front_rpm_per_ms=front_k,
    )

  def downhill_regen_cap(self, CS, v_ego):
    """Positive regen-only decel capability (m/s^2) for no-lead downhill speed hold."""
    if not self.active or not getattr(CS, 'canValid', True):
      return None
    bp = CS.bogpilot
    ambient_c = _finite(getattr(bp, 'ap1AmbientTempC', None))
    p_kw = min(self.power.p_kw, self.power.ceiling(ambient_c))
    return float(regen_capacity(max(float(v_ego), 0.0), p_kw, self.power.car))

  def preap_downhill_regen_cap(self):
    """Pre-AP: positive regen-only decel capability (m/s^2) = the pedal's own regen limit (Pedal Regen Limit setting,
    the clip the pedal path applies to every accel request). Not the AP1/AP2 RegenPowerEstimator, which is not
    validated for Pre-AP. None when the limit is unknown or not negative (hold stays off)."""
    if not self.downhill_hold_platform or self.active:
      return None
    try:
      from opendbc.car.tesla_ap1.preap.vdas_constants import REGEN_MAX
      lim = float(REGEN_MAX)
    except Exception:
      return None
    if not math.isfinite(lim) or lim >= 0.0:
      return None
    return -lim

  def regen_request(self, sm, v_ego, t_follow, a_prev, enabled):
    """Return a_regen (float <= 0) or None to compete in the planner's lowest-wins min()."""
    CS = sm['carState']
    if not self.regen_enabled or not enabled or CS.gasPressed or CS.brakePressed or CS.standstill or not CS.canValid:
      self.lead_regen.reset()
      self.last_a_regen = None
      return None
    bp = CS.bogpilot
    front_tq, front_rpm, rear_k, front_k = drive_inputs(bp)
    p_kw = self.power.update(v_ego, a_prev, bp.ap1MotorTorqueNm, bp.ap1MotorRpm, bp.ap1AmbientTempC, self.dt,
                             front_torque_nm=front_tq, front_rpm=front_rpm, rpm_per_ms=rear_k, front_rpm_per_ms=front_k)
    self.last_p_kw = p_kw
    model_dist = None
    if sm['selfdriveState'].experimentalMode:
      model = sm['modelV2']
      model_dist = model_stop_distance(model.position.x, model.velocity.x)
    lead = sm['radarState'].leadOne
    if _is_rp_marked(lead) and float(lead.vLead) <= LEAD_STOPPED_SPEED:
      lead = None
    a_regen_cap = abs(self.regen_accel.a_regen)
    a_regen = self.lead_regen.update(v_ego, p_kw, self.dt, lead=lead,
                                     t_follow=t_follow, model_stop_dist=model_dist,
                                     a_regen_cap=a_regen_cap, a_prev=a_prev)
    self.last_a_regen = a_regen
    return a_regen
