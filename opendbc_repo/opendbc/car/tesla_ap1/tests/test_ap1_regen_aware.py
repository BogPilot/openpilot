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
  # Close moving radar lead: demand >> regen limit; ramps gently at ONSET_JERK then holds at -a_limit
  a_first = c.update(15.0, 30.0, DT, lead=_lead(22.0, 5.0, radar=True), t_follow=1.45)
  assert a_first is not None
  assert abs(a_first - (-ra.ONSET_JERK * DT)) < 1e-6
  for _ in range(40):
    a_regen = c.update(15.0, 30.0, DT, lead=_lead(22.0, 5.0, radar=True), t_follow=1.45)
  assert a_regen is not None
  assert abs(a_regen - (-ra.profile_decel(15.0, 30.0))) < 1e-6
  # Stock MPC hard brake (-3.0) wins through min()
  assert min(-3.0, a_regen) == -3.0


def test_regen_cannot_step_into_hard_braking_in_one_tick():
  """a_regen can never step into hard braking in one tick (bounded by ONSET_JERK * dt).
  Moving-lead path stays bounded to -a_limit; stop path ramps smoothly up to planner -3.5."""
  for name, is_move, kw in (
    ("blip_stopped_lead", False, dict(lead=_lead(-1.5, 0.0))),
    ("close_stopped_lead", False, dict(lead=_lead(6.0, 0.0))),
    ("close_model_stop", False, dict(model_stop_dist=0.5)),
    ("close_moving_lead", True, dict(lead=_lead(10.0, 4.0, radar=True), t_follow=1.45)),
  ):
    c = ra.LeadRegenController()
    a1 = c.update(15.0, 30.0, DT, **kw)
    assert a1 is not None, name
    assert a1 >= -ra.ONSET_JERK * DT - 1e-6, (name, a1)
    prev = a1
    for _ in range(60):
      a_cur = c.update(15.0, 30.0, DT, **kw)
      assert a_cur is not None
      assert prev - a_cur <= ra.ONSET_JERK * DT + 1e-6, (name, prev, a_cur)
      assert a_cur >= -3.5 - 1e-6, (name, a_cur)
      if is_move:
        assert a_cur >= -ra.profile_decel(15.0, 30.0) - 1e-6, (name, a_cur)
      prev = a_cur


def test_zero_lingering_brake_when_lead_clears_or_gap_recovers():
  c = ra.LeadRegenController()
  # Moving radar lead -> ramps in, then clears or speeds up past ego -> immediate None (0 s linger)
  for _ in range(25):
    a2 = c.update(20.0, 30.0, DT, lead=_lead(60.0, 14.0, radar=True, tid=2), t_follow=1.45)
  assert a2 is not None and a2 < -0.5
  a_r1 = c.update(20.0, 30.0, DT, lead=None, t_follow=1.45)
  assert a_r1 is not None and abs(a_r1 - min(0.0, a2 + ra.RELEASE_JERK * DT)) < 1e-6
  for _ in range(15):
    a_r1 = c.update(20.0, 30.0, DT, lead=None, t_follow=1.45)
  assert a_r1 is None
  assert not c.active
  # Re-engage then lead speeds up past ego -> immediate None
  for _ in range(10):
    a3 = c.update(20.0, 30.0, DT, lead=_lead(60.0, 14.0, radar=True, tid=3), t_follow=1.45)
  assert a3 is not None and a3 < 0.0
  for _ in range(10):
    a_r4 = c.update(20.0, 30.0, DT, lead=_lead(60.0, 22.0, radar=True, tid=4), t_follow=1.45)
  assert a_r4 is None


def test_brief_stop_dropout_holds_without_chatter_then_releases_cleanly():
  c = ra.LeadRegenController()
  for _ in range(30):
    a_steady = c.update(15.0, 30.0, DT, model_stop_dist=40.0)
  assert a_steady is not None and a_steady < -0.5
  # 2-tick dropout (0.10 s <= STOP_LOST_HOLD_S 0.15 s): holds smoothly without restarting onset ramp
  a_drop1 = c.update(15.0, 30.0, DT, model_stop_dist=None)
  a_drop2 = c.update(15.0, 30.0, DT, model_stop_dist=None)
  assert abs(a_drop1 - a_steady) < 1e-9
  assert abs(a_drop2 - a_steady) < 1e-9
  # Target returns on tick 3: resumes at full level without re-ramping from 0
  a_back = c.update(15.0, 30.0, DT, model_stop_dist=38.0)
  assert a_steady - ra.ONSET_JERK * DT - 1e-9 <= a_back <= a_steady + 1e-9
  # Permanent disappearance: holds <= STOP_LOST_HOLD_S (3 ticks) then ramps out at RELEASE_JERK to None
  for _ in range(3):
    assert c.update(15.0, 30.0, DT, model_stop_dist=None) is not None
  a_r = c.update(15.0, 30.0, DT, model_stop_dist=None)
  assert a_r is not None and a_r > a_steady
  for _ in range(15):
    a_r = c.update(15.0, 30.0, DT, model_stop_dist=None)
  assert a_r is None
  assert not c.active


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
  # Moving radar lead: cold 18 kW caps at lower -a_limit than warm 30 kW
  for _ in range(40):
    a_warm = c_warm.update(15.0, 30.0, DT, lead=_lead(35.0, 5.0, radar=True), t_follow=1.45)
    a_cold = c_cold.update(15.0, 18.0, DT, lead=_lead(35.0, 5.0, radar=True), t_follow=1.45)
  assert a_warm is not None and a_cold is not None
  assert abs(a_cold) < abs(a_warm) - 0.1  # cold weather pulls less
  # Low-speed fade: on stop profile at ratio=1.0, inside fade band (< 4.7 m/s) decel eases toward A_TAIL (0.5)
  d_mid = ra.profile_distance(6.0, 30.0) + ra.STOP_DISTANCE
  d_low = ra.profile_distance(1.5, 30.0) + ra.STOP_DISTANCE
  c_fade = ra.LeadRegenController()
  for _ in range(40):
    a_mid = c_fade.update(6.0, 30.0, DT, lead=_lead(d_mid, 0.0))
  for _ in range(40):
    a_low = c_fade.update(1.5, 30.0, DT, lead=_lead(d_low, 0.0))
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
  # Vision-only stopped lead (radar=False) keeps cautious ONSET_FRAC onset: at 250 m warm does not engage
  c_warm = ra.LeadRegenController()
  c_cold = ra.LeadRegenController()
  assert c_warm.update(15.0, 30.0, DT, lead=_lead(250.0, 0.0, radar=False)) is None
  # At 210 m: cold 18 kW (longer profile_distance) engages earlier than warm 30 kW on vision-only stop
  assert c_warm.update(15.0, 30.0, DT, lead=_lead(210.0, 0.0, radar=False)) is None
  a_cold = c_cold.update(15.0, 18.0, DT, lead=_lead(210.0, 0.0, radar=False))
  assert a_cold is not None and a_cold < 0.0
  # Distant radar-confirmed stopped lead waits RADAR_STOP_CONFIRM_S (0.20 s) then engages with full-space steady decel
  c_radar = ra.LeadRegenController()
  for _ in range(3):
    assert c_radar.update(15.0, 30.0, DT, lead=_lead(250.0, 0.0, radar=True)) is None
  a_rad = c_radar.update(15.0, 30.0, DT, lead=_lead(250.0, 0.0, radar=True))
  assert a_rad is not None and a_rad < 0.0
  assert c_radar.source == "stopped_lead"
  # Moving radar lead uses "closing_lead" label (no privacy-tripping substring) and holds at regen limit
  c_move = ra.LeadRegenController()
  for _ in range(40):
    a_hold = c_move.update(25.0, 30.0, DT, lead=_lead(40.0, 10.0, radar=True), t_follow=1.45)
  assert a_hold is not None
  assert c_move.source == "closing_lead"
  assert "vin" not in c_move.source
  assert abs(a_hold - (-ra.profile_decel(25.0, 30.0, ra.MODEL_S))) < 1e-6


def test_regen_brake_preserves_preap_exact_text_parsing():
  assert rb._as_text(None) == ""
  assert rb._as_text(b" 0 \n") == "0"
  # Preserves exact case matching (no lowercasing) as before step 3
  assert rb.regen_comfort_brake_enabled(CAR.TESLA_PREAP_MODELS, stored="OFF") is True
  assert rb.regen_comfort_brake_enabled(CAR.TESLA_PREAP_MODELS, stored="0") is False


def test_radar_stopped_lead_immediate_full_space_pull_away_and_low_speed_taper():
  # 22 mph (10 m/s) at 150 m: engages immediately and settles near v^2/(2*(150-6)) * MARGIN ~ -0.365 m/s^2
  c = ra.LeadRegenController()
  a = None
  for _ in range(30):
    a = c.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True))
  assert a is not None and abs(a - (-10.0**2 / (2.0 * 144.0) * ra.MARGIN)) < 0.02
  # Stopped car pulls away faster than ego -> ramps out at RELEASE_JERK to None
  a_r = c.update(10.0, 30.0, DT, lead=_lead(150.0, 12.0, radar=True))
  assert a_r is not None and a_r > a
  for _ in range(10):
    a_r = c.update(10.0, 30.0, DT, lead=_lead(150.0, 12.0, radar=True))
  assert a_r is None
  assert not c.active
  # Re-engage after 0.20 s confirmation, then stopped car disappears -> holds <= STOP_LOST_HOLD_S (0.15 s) then releases
  for _ in range(3):
    assert c.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True)) is None
  for _ in range(10):
    assert c.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True)) is not None
  for _ in range(3):
    assert c.update(10.0, 30.0, DT, lead=None) is not None
  for _ in range(10):
    a_r2 = c.update(10.0, 30.0, DT, lead=None)
  assert a_r2 is None
  assert not c.active
  # Low-speed taper to MIN_SPEED (1.0 m/s): eases smoothly toward 0 so there is no release notch
  c2 = ra.LeadRegenController()
  for _ in range(40):
    a_above = c2.update(2.2, 30.0, DT, lead=_lead(12.0, 0.0, radar=True))
  for _ in range(40):
    a_near_min = c2.update(1.05, 30.0, DT, lead=_lead(7.0, 0.0, radar=True))
  assert a_above is not None and a_near_min is not None
  assert abs(a_near_min) < 0.15 and abs(a_near_min) < abs(a_above) * 0.25


def test_cold_radar_stop_continues_evenly_past_regen_edge():
  # Cold 34 mph (15 m/s) at 140 m: steady decel ~0.88 m/s^2 exceeds cold regen cap (~0.51 m/s^2)
  # and is applied evenly from the start instead of holding back early and surging late.
  c = ra.LeadRegenController()
  a = None
  for _ in range(40):
    a = c.update(15.0, 18.0, DT, lead=_lead(140.0, 0.0, radar=True))
  expected = -(15.0**2 / (2.0 * (140.0 - ra.STOP_DISTANCE)) * ra.MARGIN)
  assert a is not None and abs(a - expected) < 0.02


def test_radar_stopped_lead_dropout_hold_and_vision_bridge():
  # Engage on radar-confirmed stopped lead (27 mph / 12 m/s, 77 m)
  c = ra.LeadRegenController()
  a_prev = None
  for _ in range(25):
    a_prev = c.update(12.0, 30.0, DT, lead=_lead(77.0, 0.0, radar=True))
  assert a_prev is not None and a_prev < -0.5

  # 1) Brief 0.15 s status dropout (3 ticks at 20 Hz): holds steady without dropping to 0
  for _ in range(3):
    a_hold = c.update(12.0, 30.0, DT, lead=None)
    assert a_hold is not None and abs(a_hold - a_prev) < 1e-6
  # Lead returns -> continues smoothly without restarting onset ramp
  a_back = c.update(12.0, 30.0, DT, lead=_lead(75.0, 0.0, radar=True))
  assert a_back is not None and a_back <= a_prev + 0.05

  # Permanent disappearance: holds <= STOP_LOST_HOLD_S (3 ticks) then ramps out at RELEASE_JERK to None
  for _ in range(3):
    assert c.update(12.0, 30.0, DT, lead=None) is not None
  a_r = c.update(12.0, 30.0, DT, lead=None)
  assert a_r is not None and a_r > a_prev
  for _ in range(15):
    a_r = c.update(12.0, 30.0, DT, lead=None)
  assert a_r is None
  assert not c.active

  # 2) Radar flag flicker (radar=False, vision still tracks closing lead with noisy vLead)
  c2 = ra.LeadRegenController()
  a_rad = None
  for _ in range(25):
    a_rad = c2.update(13.5, 30.0, DT, lead=_lead(77.5, 0.3, radar=True))
  assert a_rad is not None and a_rad < -0.4
  # 0.65 s (13 ticks <= RADAR_BRIDGE_HOLD_S 0.75 s) vision-only flicker with noisy vLead=10.5 < v_ego
  for _ in range(13):
    a_br = c2.update(13.5, 30.0, DT, lead=_lead(65.0, 10.5, radar=False))
    assert a_br is not None and abs(a_br - a_rad) < 1e-6
  # Radar returns -> continues smoothly
  a_res = c2.update(13.5, 30.0, DT, lead=_lead(68.0, 0.4, radar=True))
  assert a_res is not None and a_res <= a_rad + 0.05

  # Vision bridge is bounded (expires past RADAR_BRIDGE_HOLD_S = 0.75 s = 15 ticks)
  for _ in range(15):
    assert c2.update(13.5, 30.0, DT, lead=_lead(68.0, 10.5, radar=False)) is not None
  for _ in range(15):
    a_r3 = c2.update(13.5, 30.0, DT, lead=_lead(68.0, 10.5, radar=False))
  assert a_r3 is None

  # Vision bridge releases immediately if vision sees lead receding (vLead >= v_ego) or far away
  c3 = ra.LeadRegenController()
  for _ in range(25):
    c3.update(10.0, 30.0, DT, lead=_lead(30.0, 0.0, radar=True))
  assert c3.active
  for _ in range(15):
    a_r5 = c3.update(10.0, 30.0, DT, lead=_lead(32.0, 11.0, radar=False))
  assert a_r5 is None
  assert not c3.active


def test_stopped_to_moving_hysteresis_and_smooth_handoff():
  # Cold/close stopped lead where steady decel (-1.36 m/s^2) exceeds -a_limit (~ -0.51 m/s^2)
  c = ra.LeadRegenController()
  a_stop = None
  for _ in range(50):
    a_stop = c.update(8.0, 18.0, DT, lead=_lead(26.0, 0.0, radar=True))
  assert a_stop is not None and a_stop < -1.2
  assert c.source == "stopped_lead"

  # vLead hovering at 1.77 m/s (between LEAD_STOPPED_SPEED 1.5 and LEAD_MOVING_SPEED 2.0): stays stopped_lead
  a_hyst = c.update(8.0, 18.0, DT, lead=_lead(25.7, 1.77, radar=True))
  assert a_hyst is not None and c.source == "stopped_lead"
  assert abs(a_hyst - a_stop) < 0.25

  # vLead crosses >= LEAD_MOVING_SPEED (2.0 m/s): switches to closing_lead and eases at RELEASE_JERK (no 1-tick snap)
  a_prev = a_hyst
  a_next = c.update(8.0, 18.0, DT, lead=_lead(25.5, 2.1, radar=True))
  assert a_next is not None and c.source == "closing_lead"
  assert 0.0 < (a_next - a_prev) <= ra.RELEASE_JERK * DT + 1e-6


def test_distant_stopped_lead_confirm_debounce_and_urgent_immediate():
  # Distant stopped lead (10 m/s at 150 m, ratio < ONSET_FRAC): ignores brief 0.15 s (3-tick) glitch
  c_far = ra.LeadRegenController()
  for _ in range(3):
    assert c_far.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True)) is None
  # Glitch clears -> stays silent
  assert c_far.update(10.0, 30.0, DT, lead=None) is None
  assert not c_far.active
  # Real distant stopped lead persisting >= 0.20 s (4 ticks) engages on tick 4
  for _ in range(3):
    assert c_far.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True)) is None
  a_far = c_far.update(10.0, 30.0, DT, lead=_lead(150.0, 0.0, radar=True))
  assert a_far is not None and a_far < 0.0

  # Close/urgent stopped lead (15 m/s at 50 m, ratio >= ONSET_FRAC): engages immediately on tick 1 (0 s delay)
  c_close = ra.LeadRegenController()
  a_close = c_close.update(15.0, 30.0, DT, lead=_lead(50.0, 0.0, radar=True))
  assert a_close is not None and a_close < 0.0


def test_corroborated_braking_lead_starts_regen_without_closing_lag():
  """Radar+camera corroborated braking lead engages regen immediately using vLeadK/aLeadK even before v_ego - v_lead_f
  crosses CLOSING_ON, and ramps up smoothly up to the measured regen ceiling."""
  c = ra.LeadRegenController()
  lead = NS(present=True, radar=True, dRel=29.0, vLead=10.5, vLeadK=10.5, aLeadK=-1.5, modelProb=0.98, radarTrackId=42)
  # Even on the first tick (where v_lead_f == 10.5 and v_ego - v_lead_f would be small if ego=11.8), braking_lead fires
  a1 = c.update(11.8, 30.0, DT, lead=lead, t_follow=2.0, a_regen_cap=1.85)
  assert a1 is not None and a1 < 0.0
  assert c.source == "braking_lead"
  # Continues ramping smoothly at 1.2..1.5 m/s^3 (faster than 0.6 m/s^3) and stays within -1.85 m/s^2
  outs = [a1]
  for _ in range(30):
    outs.append(c.update(11.8, 30.0, DT, lead=lead, t_follow=2.0, a_regen_cap=1.85))
  assert min(outs) <= -1.0
  assert min(outs) >= -ra.BRAKING_REGEN_MAX - 1e-6


def test_braking_lead_requires_camera_corroboration_and_decel_threshold():
  """Unconfirmed radar track (low modelProb) or gentle/non-braking lead does not trigger braking_lead."""
  c = ra.LeadRegenController()
  # Low camera prob -> must NOT trigger braking_lead
  low_prob = NS(present=True, radar=True, dRel=25.0, vLead=11.5, vLeadK=11.5, aLeadK=-2.0, modelProb=0.40, radarTrackId=5)
  assert c.update(11.8, 30.0, DT, lead=low_prob, t_follow=2.0, a_regen_cap=1.85) is None
  # High prob, but lead is barely decelerating (-0.3 > -0.5) -> must NOT trigger braking_lead
  mild = NS(present=True, radar=True, dRel=25.0, vLead=11.5, vLeadK=11.5, aLeadK=-0.30, modelProb=0.99, radarTrackId=5)
  assert c.update(11.8, 30.0, DT, lead=mild, t_follow=2.0, a_regen_cap=1.85) is None
  # High prob, lead braking hard, but pulling away much faster than ego -> must NOT trigger
  faster = NS(present=True, radar=True, dRel=30.0, vLead=18.0, vLeadK=18.0, aLeadK=-1.5, modelProb=0.99, radarTrackId=6)
  assert c.update(11.8, 30.0, DT, lead=faster, t_follow=2.0, a_regen_cap=1.85) is None


def test_braking_lead_respects_cold_battery_regen_cap():
  """When battery power is cold-limited, braking_lead caps to regen_capacity instead of requesting friction."""
  c = ra.LeadRegenController()
  lead = NS(present=True, radar=True, dRel=22.0, vLead=10.0, vLeadK=10.0, aLeadK=-2.5, modelProb=0.99, radarTrackId=9)
  cap_cold = ra.regen_capacity(14.0, ra.P_COLD_KW, c.car)
  out = None
  for _ in range(40):
    out = c.update(14.0, ra.P_COLD_KW, DT, lead=lead, t_follow=2.0, a_regen_cap=1.85)
  assert out is not None and abs(out) <= cap_cold + 1e-6


def test_cold_ambient_warm_battery_learns_measured_regen_power():
  """In cold ambient air (<= 5 C), RegenPowerEstimator starts at P_COLD_KW when unobserved,
  but once a warm battery delivers higher real regen torque, p_kw learns upward toward
  p_nominal_kw instead of staying permanently starved at 18 kW."""
  e = ra.RegenPowerEstimator()
  e.update(18.0, 0.0, 0.0, 0.0, 4.0, DT)
  assert e.p_kw == ra.P_COLD_KW

  rpm = 18.6 * 265.5
  for _ in range(10):
    e.update(18.6, -0.8, -55.0, rpm, 4.0, DT)
  assert not e.limited
  assert e.p_kw > ra.P_COLD_KW + 8.0
  assert e.p_kw <= ra.P_NOMINAL_KW + 1e-6

  p_learned = e.p_kw
  e.update(18.0, 0.0, 0.0, 0.0, 4.0, DT)
  assert e.p_kw == p_learned

  for _ in range(int(0.8 / DT)):
    e.update(12.0, -1.5, -40.0, 3186.0, 4.0, DT)
  assert e.limited and e.p_kw < ra.P_COLD_KW


def test_lead_regen_onset_seeded_from_a_prev_bounded_jerk():
  from types import SimpleNamespace
  from opendbc.car.tesla_ap1.regen_aware import BRAKING_JERK_MAX, LeadRegenController
  lead = SimpleNamespace(present=True, radar=True, vLead=20.0, vLeadK=20.0, aLeadK=-1.5, dRel=35.0, modelProb=0.85, radarTrackId=7)
  # Positive a_prev clamps seed to 0.0 so stop/lead braking starts immediately on tick 1 without delay.
  c_pos = LeadRegenController()
  out_pos = c_pos.update(22.0, 60.0, 0.05, lead=lead, t_follow=1.45, a_prev=1.0)
  assert out_pos is not None and -BRAKING_JERK_MAX * 0.05 - 1e-6 <= out_pos < 0.0
  # Negative a_prev within [-a_limit, 0.0] seeds smoothly from a_prev with bounded jerk.
  c_neg = LeadRegenController()
  out_neg = c_neg.update(22.0, 60.0, 0.05, lead=lead, t_follow=1.45, a_prev=-0.3)
  assert out_neg is not None and -0.3 - BRAKING_JERK_MAX * 0.05 - 1e-6 <= out_neg < -0.3
  # Deep friction a_prev (-3.5) is clamped to -a_limit so regen never latches MPC friction braking into standstill.
  c_deep = LeadRegenController()
  lead_stop = SimpleNamespace(present=True, radar=True, vLead=0.0, vLeadK=0.0, aLeadK=0.0, dRel=15.0, modelProb=0.95, radarTrackId=8)
  out_deep = c_deep.update(6.6, 60.0, 0.05, lead=lead_stop, t_follow=1.45, a_prev=-3.5)
  assert out_deep is not None and out_deep >= -c_deep.a_limit - 0.1


def test_lead_regen_cam_prob_hysteresis_stays_active_at_077():
  from types import SimpleNamespace
  from opendbc.car.tesla_ap1.regen_aware import LeadRegenController
  c = LeadRegenController()
  lead_on = SimpleNamespace(present=True, radar=True, vLead=18.0, vLeadK=18.0, aLeadK=-1.3, dRel=35.0, modelProb=0.83, radarTrackId=9)
  out1 = c.update(22.0, 60.0, 0.05, lead=lead_on, t_follow=1.45, a_prev=0.0)
  assert out1 is not None and c.braking_active
  lead_dip = SimpleNamespace(present=True, radar=True, vLead=18.0, vLeadK=18.0, aLeadK=-1.34, dRel=35.0, modelProb=0.77, radarTrackId=9)
  out2 = c.update(22.0, 60.0, 0.05, lead=lead_dip, t_follow=1.45, a_prev=out1)
  assert out2 is not None and c.braking_active and out2 <= out1


def test_lead_regen_dropout_ramps_out_at_release_jerk():
  from types import SimpleNamespace
  from opendbc.car.tesla_ap1.regen_aware import RELEASE_JERK, LeadRegenController
  c = LeadRegenController()
  lead_on = SimpleNamespace(present=True, radar=True, vLead=15.0, vLeadK=15.0, aLeadK=-2.0, dRel=30.0, modelProb=0.90, radarTrackId=11)
  out = 0.0
  for _ in range(15):
    out = c.update(22.0, 60.0, 0.05, lead=lead_on, t_follow=1.45, a_prev=out)
  assert out is not None and out <= -0.6
  prev = out
  # Dropout (lead disappears): ramps toward 0 at <= RELEASE_JERK * dt per tick before returning None
  seen_ramp = False
  for _ in range(25):
    cur = c.update(22.0, 60.0, 0.05, lead=None, t_follow=1.45, a_prev=prev)
    if cur is None:
      assert abs(0.0 - prev) <= RELEASE_JERK * 0.05 + 1e-3
      break
    seen_ramp = True
    assert 0.0 < cur - prev <= RELEASE_JERK * 0.05 + 1e-6
    prev = cur
  assert seen_ramp and cur is None
