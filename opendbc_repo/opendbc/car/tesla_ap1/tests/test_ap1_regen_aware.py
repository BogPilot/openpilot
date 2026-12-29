"""regen_aware.py: capacity, estimator, and merged AP1/AP2 LeadRegenController."""
from types import SimpleNamespace as NS
import numpy as np

from opendbc.car.tesla_ap1 import regen_aware as ra
from opendbc.car.tesla_ap1 import regen_brake as rb
from opendbc.car.tesla_ap1.values import CAR

DT = 0.05


def _lead(d_rel, v_lead, radar=True, present=True, tid=1):
  return NS(present=present, radar=radar, dRel=d_rel, vLead=v_lead, radarTrackId=tid)


def test_toggle_and_legacy_regen_aware_stop_honored(tmp_path, monkeypatch):
  for fp in (CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX):
    assert ra.regen_aware_enabled(fp, stored="")
    assert not ra.regen_aware_enabled(fp, stored="0")
    # Retired RegenAwareStop=0 honored when RegenComfortBrake is unset or on
    assert not rb.regen_comfort_brake_enabled(fp, stored="", legacy_stored="0")
    assert not rb.regen_comfort_brake_enabled(fp, stored="1", legacy_stored="0")
  assert not ra.regen_aware_enabled("OTHER", stored="1")

  # Re-enabling via set_regen_comfort_brake(True) clears retired RegenAwareStop file
  rcb = tmp_path / "RegenComfortBrake"
  ras = tmp_path / "RegenAwareStop"
  ras.write_text("0")
  monkeypatch.setattr(rb, "_regen_comfort_path", rcb)
  monkeypatch.setattr(rb, "_legacy_regen_aware_path", ras)
  assert not rb.regen_comfort_brake_enabled(CAR.TESLA_AP1_MODELS)
  assert not rb.regen_comfort_brake_enabled(CAR.TESLA_AP2_MODELS)
  rb.set_regen_comfort_brake(True)
  assert not ras.exists()
  assert rb.regen_comfort_brake_enabled(CAR.TESLA_AP1_MODELS)
  assert rb.regen_comfort_brake_enabled(CAR.TESLA_AP2_MODELS)


def test_capacity_shape():
  assert ra.regen_capacity(0.5, 30) == 0.0
  assert abs(ra.regen_capacity(10.0, 30) - 30e3 * 0.9 / (2100 * 10)) < 1e-6
  assert ra.regen_capacity(5.0, 30) <= ra.A_CAP_MAX
  assert ra.regen_capacity(20.0, 18) < ra.regen_capacity(20.0, 30)


def test_cold_ceiling_and_recovery():
  e = ra.RegenPowerEstimator()
  e.update(10, 0.0, 0, 0, 2.0, DT)
  assert e.p_kw == ra.P_COLD_KW
  for _ in range(int(10 / DT)):
    e.update(10, 0.0, 0, 0, 20.0, DT)
  assert ra.P_COLD_KW < e.p_kw <= ra.P_COLD_KW + 0.5 * 10 + 1e-6


def test_limiting_detection():
  e = ra.RegenPowerEstimator()
  for _ in range(int(0.4 / DT)):
    e.update(12, -1.5, -50, 3200, 20, DT)
  assert e.p_kw == ra.P_NOMINAL_KW
  for _ in range(int(0.4 / DT)):
    e.update(12, -1.5, -50, 3200, 20, DT)
  assert e.limited and e.p_kw < ra.P_NOMINAL_KW
  e2 = ra.RegenPowerEstimator()
  for _ in range(40):
    e2.update(3.0, -1.5, -10, 800, 20, DT)
  assert e2.p_kw == ra.P_NOMINAL_KW


def test_controller_is_always_non_positive_and_never_reduces_braking():
  c = ra.LeadRegenController()
  rng = np.random.default_rng(0)
  v = 12.0
  for i in range(400):
    a_plan = float(rng.uniform(-3.5, 1.0))
    lead = None if i % 7 == 0 else _lead(float(rng.uniform(5, 120)), float(rng.uniform(0, 15)), radar=(i % 3 != 0))
    a_regen = c.update(v, 30.0, DT, lead=lead, t_follow=1.45)
    assert a_regen is None or a_regen < 0.0
    out = a_plan if a_regen is None else min(a_plan, a_regen)
    assert out <= a_plan + 1e-9


def test_hard_plan_passes_immediately_while_regen_holds_at_limit():
  c = ra.LeadRegenController()
  # Close moving radar lead: demand >> regen limit; controller holds at -a_limit (does not drop out)
  a_regen = c.update(15.0, 30.0, DT, lead=_lead(22.0, 5.0, radar=True), t_follow=1.45)
  assert a_regen is not None
  assert abs(a_regen - (-ra.profile_decel(15.0, 30.0))) < 1e-6
  # Stock MPC hard brake (-3.0) wins through min()
  assert min(-3.0, a_regen) == -3.0


def test_zero_lingering_brake_when_lead_clears_or_gap_recovers():
  c = ra.LeadRegenController()
  # Holding at regen limit behind a close stopped lead
  a1 = c.update(15.0, 30.0, DT, lead=_lead(20.0, 0.0), t_follow=1.45)
  assert a1 is not None and a1 < -0.5
  # Lead clears on next tick -> immediate None (zero lingering brake)
  assert c.update(15.0, 30.0, DT, lead=None, t_follow=1.45) is None
  assert not c.active
  # Re-engage on moving radar lead, then lead speeds up past ego -> immediate None
  a2 = c.update(20.0, 30.0, DT, lead=_lead(60.0, 14.0, radar=True, tid=2), t_follow=1.45)
  assert a2 is not None and a2 < 0.0
  # New track faster than ego
  assert c.update(20.0, 30.0, DT, lead=_lead(60.0, 22.0, radar=True, tid=3), t_follow=1.45) is None


def test_moving_lead_requires_radar_confirmation():
  c = ra.LeadRegenController()
  # Camera-only moving lead (radar=False) must NOT trigger moving-lead regen
  assert c.update(20.0, 30.0, DT, lead=_lead(60.0, 14.0, radar=False), t_follow=1.45) is None
  # Same lead with radar=True triggers regen
  a = c.update(20.0, 30.0, DT, lead=_lead(60.0, 14.0, radar=True), t_follow=1.45)
  assert a is not None and a < 0.0


def test_cold_regen_reduces_pull_and_low_speed_fade_eases_off():
  c_warm = ra.LeadRegenController()
  c_cold = ra.LeadRegenController()
  a_warm = c_warm.update(15.0, 30.0, DT, lead=_lead(35.0, 0.0))
  a_cold = c_cold.update(15.0, 18.0, DT, lead=_lead(35.0, 0.0))
  assert a_warm is not None and a_cold is not None
  assert abs(a_cold) < abs(a_warm) - 0.1  # cold weather pulls less
  # Low-speed fade: inside fade band (< 4.7 m/s) limit eases toward A_TAIL (0.5)
  a_mid = c_warm.update(6.0, 30.0, DT, lead=_lead(12.0, 0.0))
  a_low = c_warm.update(1.5, 30.0, DT, lead=_lead(7.0, 0.0))
  assert a_mid is not None and a_low is not None
  assert abs(a_low) < abs(a_mid) - 0.2
  # Below MIN_SPEED returns None
  assert c_warm.update(0.8, 30.0, DT, lead=_lead(6.5, 0.0)) is None


def test_early_gentle_onset_and_stop_point():
  c = ra.LeadRegenController()
  v, x, stop = 9.8, 0.0, 90.0
  peak = 0.0
  started = None
  t = 0.0
  while v > ra.MIN_SPEED and t < 60:
    a_regen = c.update(v, 30.0, DT, lead=_lead(stop - x + ra.STOP_DISTANCE, 0.0))
    a = -0.1 if a_regen is None else min(-0.1, a_regen)
    if a_regen is not None and started is None:
      started = x
    peak = min(peak, a)
    v = max(0.0, v + a * DT)
    x += v * DT
    t += DT
  assert started is not None and started < 50
  assert -1.05 <= peak < -0.4
  assert abs((stop - x) - v * v / 2) < 4.0


def test_lead_and_model_stop_distance():
  assert ra.lead_stop_distance(True, 40.0, 0.2, 6.0) == 34.0
  assert ra.lead_stop_distance(True, 40.0, 8.0, 6.0) is None
  assert ra.lead_stop_distance(False, 40.0, 0.0, 6.0) is None
  assert ra.model_stop_distance([0, 10, 20, 30], [9, 5, 0.3, 0]) == 20.0
  assert ra.model_stop_distance([0, 10], [9, 9]) is None


def test_stop_onset_uses_measured_regen_capacity_and_closing_lead_label():
  # Far stopped lead at 15 m/s (d_prof ~ 142 m): at 250 m (ratio ~ 0.58 < 0.85) warm does not engage
  c_warm = ra.LeadRegenController()
  c_cold = ra.LeadRegenController()
  assert c_warm.update(15.0, 30.0, DT, lead=_lead(250.0, 0.0)) is None
  # At 210 m: cold 18 kW (longer profile_distance) engages earlier than warm 30 kW
  assert c_warm.update(15.0, 30.0, DT, lead=_lead(210.0, 0.0)) is None
  a_cold = c_cold.update(15.0, 18.0, DT, lead=_lead(210.0, 0.0))
  assert a_cold is not None and a_cold < 0.0
  # Moving radar lead uses "closing_lead" label (no privacy-tripping substring) and holds at regen limit
  c_move = ra.LeadRegenController()
  a_hold = c_move.update(25.0, 30.0, DT, lead=_lead(40.0, 10.0, radar=True), t_follow=1.45)
  assert a_hold is not None
  assert c_move.source == "closing_lead"
  assert "vin" not in c_move.source
  assert abs(a_hold - (-ra.profile_decel(25.0, 30.0, ra.MODEL_S))) < 1e-6
