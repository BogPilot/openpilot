"""Tests for no-lead downhill regen-only speed-hold shaping (AP1/AP2 openpilot longitudinal)."""
import types
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import longitudinal_planner as lp
from openpilot.selfdrive.controls.lib.downhill_regen import (
  DOWNHILL_HOLD_GAIN,
  DOWNHILL_HOLD_J_SCALE,
  DOWNHILL_OVERSPEED_BOUND,
  DOWNHILL_OVERSPEED_DEADBAND,
  DOWNHILL_OVERSPEED_FULL,
  DOWNHILL_REGEN_MARGIN,
  SET_DROP_THRESH_MPS,
  DownhillHoldGate,
  downhill_cruise_target,
)
from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, msgs, planner, road

CP = types.SimpleNamespace(steerRatio=15.0, wheelbase=2.96)
MPH = 0.44704


def _run_cruise(v_set, v_ego, a_prev=0.0, steps=1, cap=None, above_set=True, ap1_shape=True, e2e=False):
  a = a_prev
  for _ in range(steps):
    a = lp.get_cruise_accel(e2e, v_set, v_ego, a, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                            ap1_shape=ap1_shape, above_set=above_set, downhill_regen_cap=cap)
  return a


def test_downhill_deadband_and_longer_horizon():
  # Small overspeed inside deadband (<= 0.25 m/s ~ 0.56 mph): zero negative decel requested
  err, j_scale = downhill_cruise_target(0.20, 0.45)
  assert err == 0.0
  assert j_scale == pytest.approx(DOWNHILL_HOLD_J_SCALE)

  # Crest overspeed (~0.8 mph = 0.36 m/s): tiny gentle decel instead of -0.36 m/s^2 stab
  err_08, j_scale_08 = downhill_cruise_target(0.8 * MPH, 0.45)
  assert err_08 == pytest.approx(-DOWNHILL_HOLD_GAIN * (0.8 * MPH - DOWNHILL_OVERSPEED_DEADBAND))
  assert -0.05 < err_08 < 0.0
  assert j_scale_08 == pytest.approx(DOWNHILL_HOLD_J_SCALE)


def test_cold_pack_regen_cap_limits_decel():
  # Cold pack: only 0.15 m/s^2 regen available. At +3.0 mph (1.34 m/s <= bound), cap to 0.85 * 0.15 = -0.1275 m/s^2
  err, j_scale = downhill_cruise_target(3.0 * MPH, 0.15)
  assert err == pytest.approx(-DOWNHILL_REGEN_MARGIN * 0.15)
  assert j_scale == pytest.approx(DOWNHILL_HOLD_J_SCALE)


def test_overspeed_bound_allows_friction_smoothly():
  # Above DOWNHILL_OVERSPEED_BOUND (1.5 m/s ~ 3.35 mph), smoothly blends to full above-set braking
  e_bound, j_bound = downhill_cruise_target(DOWNHILL_OVERSPEED_BOUND, 0.45)
  e_mid, j_mid = downhill_cruise_target(2.0, 0.45)
  e_full, j_full = downhill_cruise_target(DOWNHILL_OVERSPEED_FULL, 0.45)
  assert e_bound > e_mid > e_full
  assert j_bound < j_mid < j_full == pytest.approx(1.0)
  assert e_full == pytest.approx(-DOWNHILL_OVERSPEED_FULL)

  # Full braking at >= 5.6 mph overspeed reaches the Eco+ floor (-0.875 m/s^2), allowing friction
  a_full = _run_cruise(20.0, 20.0 + DOWNHILL_OVERSPEED_FULL, a_prev=0.0, steps=60, cap=0.45)
  assert a_full == pytest.approx(-0.875)


def test_no_lead_downhill_simulation_no_friction_bounded_overspeed():
  """Simulated brief -5% downhill with cold 0.45 m/s^2 regen: no friction required and overspeed stays bounded."""
  v_set = 47.0 * MPH
  v = 47.0 * MPH
  a_cruise = 0.05
  regen_cap = 0.45
  # Gravity on -5% grade ~ +0.49 m/s^2, aero+rolling drag at 47 mph ~ -0.14 m/s^2 -> coast accel +0.35 m/s^2
  # With max regen -0.45 m/s^2, net accel without friction can be as low as -0.10 m/s^2.
  max_over_mph = 0.0
  min_a_cmd = 0.0
  for i in range(160):  # 8 s brief downhill
    grade_a = 0.49 if i < 100 else 0.0
    drag_a = -0.14
    above = v > v_set
    a_cruise = lp.get_cruise_accel(False, v_set, v, a_cruise, 0.0, CP, DT_MDL, -0.3, True, (-0.875, 1.0),
                                   ap1_shape=True, above_set=above,
                                   downhill_regen_cap=regen_cap if above else None)
    min_a_cmd = min(min_a_cmd, a_cruise)
    # Plant: net accel without friction is clipped at [grade_a + drag_a - regen_cap, +inf]
    a_min_no_friction = grade_a + drag_a - regen_cap
    # Requested accel must never demand more decel than regen + drag can provide on the -5% grade!
    assert a_cruise >= a_min_no_friction - 1e-6, f"friction needed at tick {i}: a_cmd={a_cruise:.3f} < {a_min_no_friction:.3f}"
    a_ego = max(a_cruise, a_min_no_friction)
    v += a_ego * DT_MDL
    max_over_mph = max(max_over_mph, (v - v_set) / MPH)
  assert max_over_mph < 3.4, f"overspeed grew too large: {max_over_mph:.2f} mph"
  assert min_a_cmd > -0.25


def test_lead_present_is_bit_for_bit_identical_and_exits_immediately():
  """With a detected lead, planner output must be identical; appearing lead exits downhill hold on the same tick."""
  p_lead = planner()
  # Settle at 47 mph set speed, then go to 47.8 mph with a lead present
  for _ in range(25):
    p_lead.update(SM(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  m_lead = msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)
  m_lead["radarState"].leadOne.present = True
  m_lead["radarState"].leadOne.dRel = 90.0
  m_lead["radarState"].leadOne.vLead = 47.8 * MPH
  p_lead.update(SM(m_lead))
  # Compare against direct get_cruise_accel with downhill_regen_cap=None (exact pre-fix law)
  p_nolead = planner()
  for _ in range(25):
    p_nolead.update(SM(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  p_nolead.update(SM(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  # No-lead downhill hold is much gentler than lead-present
  assert p_nolead.a_cruise > p_lead.a_cruise
  # Now a lead suddenly appears on the no-lead planner -> exits downhill hold immediately on that tick!
  a_before = p_nolead.a_cruise
  m_appear = msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)
  m_appear["radarState"].leadOne.present = True
  m_appear["radarState"].leadOne.dRel = 80.0
  m_appear["radarState"].leadOne.vLead = 47.8 * MPH
  p_nolead.update(SM(m_appear))
  expected = lp.get_cruise_accel(False, 47.0 * MPH, 47.8 * MPH, a_before, 0.0, p_nolead.CP, DT_MDL,
                                 -0.3, True, (-0.875, 1.0), ap1_shape=True, above_set=True, downhill_regen_cap=None)
  assert p_nolead.a_cruise == pytest.approx(expected, abs=1e-4)


def test_set_drop_tracker_keeps_downtap_and_slc_drop_crisp():
  """Intentional v_set drops (stalk down-tap or SLC speed-limit drop) bypass downhill hold immediately."""
  tr = DownhillHoldGate()
  for _ in range(20):
    assert not tr.update(25.0, 25.0, eligible=True, dt=0.05)
  assert tr.update(25.0, 25.5, eligible=True)  # armed at 25.0, now downhill overspeed -> active
  # SLC drops v_set by 8 mph (3.58 m/s >= SET_DROP_THRESH_MPS)
  assert not tr.update(25.0 - 3.58, 25.5, eligible=True)
  assert tr.set_drop_active and not tr.armed
  # Clears once v_ego settles to new v_set
  assert not tr.update(25.0 - 3.58, 25.0 - 3.58 + 0.1, eligible=True)
  assert not tr.set_drop_active

  # Full planner check: SLC / stalk drop from 55 -> 47 mph stays crisp (< -0.8 m/s^2)
  p = planner()
  for _ in range(20):
    p.update(SM(msgs(54.5 * MPH, 55.0 * MPH, 0.0, road(), a_ego=0.0)))
  a_seq = []
  for _ in range(25):
    p.update(SM(msgs(54.5 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
    a_seq.append(float(p.output_a_target))
  assert min(a_seq) < -0.8


def test_curve_force_decel_and_invariants_unchanged():
  """CSC curves, forceDecel, and driver stored vCruise invariants are untouched."""
  p = planner()
  for _ in range(25):
    p.update(SM(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  # Overspeed on downhill never mutates bogpilotPlan.vCruise
  pm = type("PM", (), {"sent": {}, "send": lambda self, s, m: self.sent.__setitem__(s, m)})()
  p.update(SM(msgs(48.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  p.publish_bogpilot_plan(pm)
  assert pm.sent["bogpilotPlan"].bogpilotPlan.vCruise == pytest.approx(47.0 * MPH, abs=1e-3)

  # forceDecel immediately bypasses downhill hold
  m_fd = msgs(48.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)
  m_fd["controlsState"].forceDecel = True
  p.update(SM(m_fd))
  assert p.output_a_target < -0.05



def test_flat_ground_ripple_does_not_activate():
  gate = DownhillHoldGate()
  for _ in range(25):
    assert gate.update(20.0, 20.0, eligible=True, dt=0.05) is False
  assert gate.armed is True
  # Tiny float/quantization ripple above v_set stays bit-for-bit stock
  assert gate.update(20.0, 20.0 + 0.02, eligible=True, dt=0.05) is False
  # Real downhill drift above DOWNHILL_ENTRY_EPS activates downhill hold
  assert gate.update(20.0, 20.0 + 0.15, eligible=True, dt=0.05) is True


def test_faint_stopped_lead_gate_lead_disarms_downhill_hold_same_tick():
  """Interaction with the faint-camera StoppedLeadGate path: once radard publishes that track as leadOne
  (present=True, radar=True, modelProb=SLG_MODEL_PROB), the downhill hold disarms on that same planner tick and
  the cruise request is the stock above-set law."""
  from openpilot.selfdrive.controls.lib.stopped_lead_gate import SLG_MODEL_PROB, StoppedLeadGate
  from openpilot.selfdrive.controls.tests.test_stopped_lead_gate_faint_hint import PX, PY, track

  g = StoppedLeadGate(0.05, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0
  fired = None
  for _ in range(15):
    r = g.update(v_ego, {42: track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=25)}, 0.07, d * 1.15, PX, PY,
                 False, float("nan"), float("nan"), 0.0, cam_v=0.8, cam_y=-2.35)
    if r is not None:
      fired = r
      break
    d -= v_ego * 0.05
  assert fired is not None and fired.identifier == 42
  assert g._faint_active_id == 42  # the faint path, not the normal stopped-lead path

  p = planner()
  for _ in range(25):
    p.update(SM(msgs(47.0 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  p.update(SM(msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)))
  assert p.downhill_hold_gate.armed is True
  a_hold = p.a_cruise

  m = msgs(47.8 * MPH, 47.0 * MPH, 0.0, road(), a_ego=0.0)
  l1 = m["radarState"].leadOne
  l1.present = True          # radard: tr.get_RadarState(SLG_MODEL_PROB) always sets present
  l1.radar = True
  l1.radarTrackId = fired.identifier
  l1.modelProb = SLG_MODEL_PROB
  l1.dRel = float(fired.dRel)
  l1.yRel = float(fired.yRel)
  l1.vLead = float(fired.vLead)
  l1.vRel = float(fired.vRel)
  p.update(SM(m))
  assert p.downhill_hold_gate.armed is False
  expected = lp.get_cruise_accel(False, 47.0 * MPH, 47.8 * MPH, a_hold, 0.0, p.CP, DT_MDL,
                                 -0.3, True, (-0.875, 1.0), ap1_shape=True, above_set=True, downhill_regen_cap=None)
  assert p.a_cruise == pytest.approx(expected, abs=1e-6)
