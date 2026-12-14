"""Radar and camera lead-fusion rules on the Pre-AP Model S with the Bosch radar retrofit and openpilot longitudinal.

The rules (radar lead lock, stopped lead gate, steady-track radar priority with its braking and acceleration limits and its
urgent braking raise, the opt-in close radar-only lead, the close stopped ghost guard, the far lead hold) run on a Pre-AP car only
while the radar retrofit is on AND openpilot longitudinal (the Comma Pedal) is on. A camera-only Pre-AP car and a steering-only
Pre-AP car keep the stock lead selection. A radar that is not ready or drops out mid-drive sends no points, and every rule lets go
of its state on the first frame without its track. AP1 cars are covered by the existing tests, which pass unchanged."""
import math
from types import SimpleNamespace as NS

import pytest

from opendbc.car.structs import car
from openpilot.cereal import log
from openpilot.selfdrive.controls import radard
from openpilot.selfdrive.controls.lib import radar_lead_guards as guards
from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.controls.lib.preap_radar_fusion import fusion_rules_platform, preap_radar_fusion_platform
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.selfdrive.controls.tests.test_preap_radar_filters_radard import DT, Stream
from openpilot.selfdrive.controls.tests.test_stopped_lead_gate import PX, PY, V, stopping_car, stream

PREAP, S, X = "TESLA_PREAP_MODELS", "TESLA_AP1_MODELS", "TESLA_AP1_MODELX"
MARKS = (rp.RP_MODEL_PROB, slg.SLG_MODEL_PROB)


def preap_rd(**kw):
  """A Pre-AP RadarD built as radard.main builds it for the Bosch radar retrofit with the Comma Pedal."""
  args = dict(lead_threshold=.35, vision_only_gate=True, preap=True, radar_priority=True, lead_lock=True, stopped_lead_gate=True,
              radar_guards=True)
  args.update(kw)
  return RadarD(**args)


def plain_preap_rd(**kw):
  """A Pre-AP RadarD with none of the fusion rules (camera-only Pre-AP, or Pre-AP without the Comma Pedal)."""
  return RadarD(lead_threshold=.35, vision_only_gate=True, preap=True, **kw)


def drive(rd, seconds, scene, v_ego=V, start=0.0, k0=0):
  """scene(t) -> (tracks [(id, d, y, vrel)], vision (x_cam, v, prob)). Returns leadOne for each frame."""
  out = []
  for k in range(int(round(seconds / DT))):
    t = start + k * DT
    tracks, vision = scene(t)
    sm, rr = stream(v_ego, tracks, vision)
    sm.recv_frame["carState"] = k0 + k + 1
    sm.logMonoTime["modelV2"] = int((1.0 + t) * 1e9)
    rd.update(sm, rr)
    out.append(rd.radar_state.leadOne)
  return out


def marked(x):
  return bool(x.present and x.radar and any(abs(x.modelProb - m) < 1e-5 for m in MARKS))


def stopped_car(t):
  return [(7, 120.0 - V * t, 0.0, -V)], ((120.0 - V * t) * 0.92 + 1.52, 14.0, 0.5)


def moving_closing_car(t):
  """A steady in-lane car 90 m ahead at 12 m/s (we do 22 m/s) that the camera does not see at all."""
  return [(5, 90.0 - 10.0 * t, 0.2, -10.0)], (0.0, 0.0, 0.0)


# ---- who runs the rules ----

@pytest.mark.parametrize("fp,op_long,radar_unavailable,on", [
  (PREAP, True, False, True),         # Bosch radar retrofit + Comma Pedal: the only Pre-AP case
  (PREAP, True, True, False),         # camera-only Pre-AP (retrofit toggle off)
  (PREAP, False, False, False),       # steering-only Pre-AP (no Comma Pedal, stock cruise)
  (PREAP, False, True, False),
  (PREAP, True, None, False),         # unknown radar state fails closed
  (S, True, False, False), (X, True, False, False), ("TESLA_MODEL_3", True, False, False), ("", True, False, False)])
def test_platform_gate(fp, op_long, radar_unavailable, on):
  assert preap_radar_fusion_platform(fp, op_long, radar_unavailable) is on


@pytest.mark.parametrize("fp,op_long,preap_radar,on", [
  (S, True, False, True), (X, True, False, True), (S, False, False, False), (X, False, False, False),   # AP1 as before
  (PREAP, True, True, True), (PREAP, True, False, False), (PREAP, False, True, False),                   # Pre-AP needs both
  ("TESLA_MODEL_3", True, True, False), ("", True, True, False)])
def test_rule_switches_follow_the_platform(tmp_path, fp, op_long, preap_radar, on):
  assert fusion_rules_platform(fp, op_long, preap_radar) is on
  assert slg.stopped_lead_gate_enabled(fp, op_long, path=tmp_path / "absent", preap_radar=preap_radar) is on
  assert radard.radar_lead_lock_enabled(fp, op_long, path=tmp_path / "absent", preap_radar=preap_radar) is on
  assert rp.radar_priority_enabled(fp, op_long, path=str(tmp_path / "absent"), preap_radar=preap_radar) is on
  one = tmp_path / "one"
  one.write_text("1")
  assert radard.radar_only_lead_enabled(fp, op_long, path=str(one), preap_radar=preap_radar) is on
  assert radard.radar_only_lead_enabled(fp, op_long, path=str(tmp_path / "absent"), preap_radar=preap_radar) is False   # opt-in


def test_kill_switch_files_still_turn_the_rules_off_on_preap(tmp_path):
  off = tmp_path / "off"
  off.write_text("0")
  assert not slg.stopped_lead_gate_enabled(PREAP, True, path=off, preap_radar=True)
  assert not radard.radar_lead_lock_enabled(PREAP, True, path=off, preap_radar=True)
  assert not rp.radar_priority_enabled(PREAP, True, path=str(off), preap_radar=True)
  assert not radard.radar_only_lead_enabled(PREAP, True, path=str(off), preap_radar=True)


def test_default_arguments_keep_the_old_answers(tmp_path):
  # a caller that does not pass the new argument (every existing caller) still gets "never Pre-AP"
  assert not slg.stopped_lead_gate_enabled(PREAP, True, path=tmp_path / "x")
  assert not radard.radar_lead_lock_enabled(PREAP, True, path=tmp_path / "x")
  assert not rp.radar_priority_enabled(PREAP, True, path=str(tmp_path / "x"))


def test_radard_main_passes_the_retrofit_and_pedal_state():
  src = open(radard.__file__).read()
  assert "preap_radar_fusion_platform(CP.carFingerprint, op_long, bool(CP.radarUnavailable))" in src
  for call in ("radar_only_lead_enabled", "radar_priority_enabled", "radar_lead_lock_enabled", "stopped_lead_gate_enabled"):
    assert f"{call}(CP.carFingerprint, op_long, preap_radar=preap_radar)" in src
  assert "radar_guards=preap_radar" in src
  assert "ap1_lead_filter=ap1_lead_filter_platform(CP.carFingerprint, op_long)" in src       # the glitch filter stays AP1 only


def test_radard_object_wiring():
  rd = preap_rd()
  assert rd.stopped_gate is not None and rd.lead_lock and rd.radar_priority is not None
  assert rd.ghost_filter is not None and rd.far_hold is not None
  assert rd.ap1_lead_filters is None and rd.stuck_filter is not None and rd.low_speed_override is False   # 0.11.2 Pre-AP layers stay
  rd = plain_preap_rd()
  assert rd.stopped_gate is None and not rd.lead_lock and rd.radar_priority is None
  assert rd.ghost_filter is None and rd.far_hold is None and not rd.radar_only.enabled


# ---- every rule fires on the Pre-AP retrofit car ----

def test_stopped_lead_gate_marks_a_stopped_car_the_camera_reads_as_moving():
  base, gate = drive(plain_preap_rd(), 2.0, stopped_car), drive(preap_rd(), 2.0, stopped_car)
  assert not any(x.present and x.radar for x in base)
  got = [x for x in gate if x.present and x.radar]
  assert got and all(rp.is_stopped_gate_lead(x) for x in got) and all(x.aLeadK <= 0.0 for x in got)
  assert rp.cap_lead_decel(-3.0, got[-1]) == -rp.RP_DECEL_CAP and rp.inhibit_cruise_accel(0.4, got[-1]) == 0.0


def test_radar_lead_lock_keeps_the_stopping_radar_lead_that_stock_drops():
  base = drive(preap_rd(lead_lock=False, stopped_lead_gate=False, radar_priority=False), 3.0, stopping_car)
  lock = drive(preap_rd(stopped_lead_gate=False, radar_priority=False), 3.0, stopping_car)
  late = int(round(2.6 / DT))
  assert base[late].present and not base[late].radar
  assert lock[late].present and lock[late].radar and lock[late].vLead < 3.0


def test_radar_priority_takes_a_steady_moving_car_the_camera_does_not_see():
  base, fused = drive(plain_preap_rd(), 2.5, moving_closing_car), drive(preap_rd(), 2.5, moving_closing_car)
  assert not any(x.present for x in base)                       # camera only: nothing until the camera sees the car
  got = [x for x in fused if x.present]
  assert got and all(x.radar and abs(x.modelProb - rp.RP_MODEL_PROB) < 1e-5 for x in got)
  assert min(x.dRel for x in got) < 80.0 and all(x.aLeadK <= 0.0 for x in got)


def test_far_camera_only_lead_is_kept_when_a_steady_radar_track_corroborates_it():
  far_unsure = lambda t: ([(3, 75.0, 0.0, 0.0)], (111.52, V, 0.45))      # camera 110 m, prob 0.45; a radar car 75 m in lane, same speed (outside the 25% match gate)
  base, fused = drive(plain_preap_rd(), 2.0, far_unsure), drive(preap_rd(), 2.0, far_unsure)
  assert not base[-1].present                                            # the 0.11.2 far camera-only check drops it
  assert fused[-1].present and not fused[-1].radar                       # kept: the radar corroborates the camera


def test_opt_in_close_radar_only_lead():
  scene = lambda t: ([(9, 55.0 - 10.0 * t, 0.0, -10.0)], (0.0, 0.0, 0.0))
  off = drive(plain_preap_rd(radar_only_lead=False), 2.0, scene)
  on = drive(plain_preap_rd(radar_only_lead=True), 2.0, scene)
  assert not any(x.present for x in off)
  assert on[-1].present and on[-1].radar and on[-1].dRel < 45.0


def test_stationary_track_is_never_a_radar_only_lead():
  sign = lambda t: ([(9, 110.0 - V * t, 0.0, -V)], (0.0, 0.0, 0.0))
  assert not any(x.present for x in drive(plain_preap_rd(radar_only_lead=True), 2.0, sign))


def test_close_stopped_ghost_is_left_out_while_stopped():
  rd = preap_rd()
  ghost = lambda t: ([(4, 3.0, 0.0, 0.0)], (0.0, 0.0, 0.0))
  out = drive(rd, 2.0, ghost, v_ego=0.0)
  assert not any(x.present for x in out)
  assert rd.ghost_filter.born_stopped.get(4) is True
  assert rd.ghost_filter.ghost_ids(0.0, rd.tracks, rd.lead_prob_filters[0].x, rd.lead_threshold, radard.V_EGO_STATIONARY) == {4}
  # a car the camera does see is never left out
  assert rd.ghost_filter.ghost_ids(0.0, rd.tracks, 0.9, rd.lead_threshold, radard.V_EGO_STATIONARY) == set()


def test_far_lead_hold_waits_half_a_second_for_a_new_far_unsure_lead():
  scene = lambda t: ([(6, 100.0, 0.0, -1.0)], (101.52 + 0.0, V - 1.0, 0.45))
  held = drive(preap_rd(lead_lock=False, stopped_lead_gate=False, radar_priority=False), 1.0, scene, v_ego=V)
  stock = drive(plain_preap_rd(), 1.0, scene, v_ego=V)
  assert stock[0].present                                                  # stock: at once
  first = next(i for i, x in enumerate(held) if x.present)
  assert first * DT == pytest.approx(guards.FAR_HOLD_S, abs=2 * DT) and first >= 1


# ---- braking limits and the regen-only pedal ----

def test_braking_cap_and_acceleration_limit_apply_to_a_pre_ap_marked_lead():
  lead = NS(present=True, radar=True, modelProb=rp.RP_MODEL_PROB, dRel=60.0, vLead=10.0, vRel=-12.0)
  assert rp.cap_lead_decel(-3.0, lead) == -rp.RP_DECEL_CAP                # 1.5 m/s^2, about 0.15 g
  assert rp.inhibit_cruise_accel(0.5, lead) == 0.0
  assert rp.cap_lead_decel(-3.0, NS(**{**lead.__dict__, "modelProb": 0.9})) == -3.0          # camera confirmed: stock


def test_urgent_raise_to_3_5_ramps_in_a_quarter_second_and_releases():
  cap = rp.UrgentDecelCap(DT)
  close = NS(present=True, radar=True, modelProb=rp.SLG_MODEL_PROB, dRel=20.0, vLead=0.0, vRel=-20.0)
  steps = [cap.update(20.0, close) for _ in range(6)]
  assert steps[0] > rp.RP_DECEL_CAP and steps[-1] == pytest.approx(rp.RP_URGENT_CAP)
  assert next(i for i, c in enumerate(steps) if c >= rp.RP_URGENT_CAP - 1e-9) * DT <= 0.25 + 1e-9
  far = NS(**{**close.__dict__, "dRel": 150.0, "vLead": 15.0, "vRel": -5.0})
  assert cap.update(20.0, far) < rp.RP_URGENT_CAP


def test_pre_ap_regen_floor_never_exceeds_the_braking_cap_and_the_regen_alert_covers_both_plans():
  from opendbc.car.tesla_ap1.preap.vdas_constants import REGEN_MAX
  from openpilot.selfdrive.selfdrived.preap_regen import ALERT_DECEL, HOLD_FRAMES, PreapRegenWatch
  assert abs(REGEN_MAX) <= rp.RP_DECEL_CAP < rp.RP_URGENT_CAP              # the pedal asks for at most the 1.5 m/s^2 cap, never 3.5
  assert ALERT_DECEL < rp.RP_DECEL_CAP
  for plan in (-rp.RP_DECEL_CAP, -rp.RP_URGENT_CAP):                       # the capped plan and the escalated plan both tell the driver
    w = PreapRegenWatch(NS(carFingerprint=PREAP, openpilotLongitudinalControl=True))
    shown = [w.update(True, plan) for _ in range(HOLD_FRAMES + 5)]
    assert shown[-1] is True
  w = PreapRegenWatch(NS(carFingerprint=PREAP, openpilotLongitudinalControl=False))                # steering only: no watch
  assert not any(w.update(True, -rp.RP_URGENT_CAP) for _ in range(HOLD_FRAMES + 5))


# ---- not ready / mid-drive radar dropout ----

def test_radar_dropout_clears_the_gate_lock_priority_and_radar_only_state():
  rd = preap_rd(radar_only_lead=True)
  drive(rd, 2.0, stopped_car)
  assert rd.stopped_gate.active_id == 7 and marked(rd.radar_state.leadOne)
  # the retrofit radar is not ready: radar_interface sends an empty point list
  gone = lambda t: ([], stopped_car(t)[1])
  out = drive(rd, DT, gone, start=2.0, k0=100)
  assert rd.tracks == {}
  assert rd.stopped_gate.active_id == -1 and not rd.stopped_gate._hist
  assert rd.lead_lock_id == -1 and not rd.radar_priority._hist and rd.radar_priority.cand is None
  assert not rd.radar_only._held and not rd.radar_only._was_stationary
  assert not marked(out[-1]) and not (out[-1].present and out[-1].radar)


def test_stopping_car_lock_is_released_when_the_radar_drops_out_and_needs_the_track_again():
  rd = preap_rd(stopped_lead_gate=False, radar_priority=False)
  drive(rd, 2.6, stopping_car)
  assert rd.lead_lock_id == 7
  drive(rd, DT, lambda t: ([], stopping_car(t)[1]), start=2.6, k0=100)
  assert rd.lead_lock_id == -1
  out = drive(rd, DT * 4, lambda t: (stopping_car(t)[0], stopping_car(t)[1]), start=2.7, k0=200)
  assert not any(x.present and x.radar and x.vLead < 3.0 and rp.is_marked(x) for x in out)    # no stale lock after the gap


def test_gate_restarts_from_scratch_when_the_radar_comes_back():
  rd = preap_rd()
  drive(rd, 2.0, stopped_car)
  drive(rd, 0.5, lambda t: ([], stopped_car(t)[1]), start=2.0, k0=100)
  # the radar returns with a stopped car still far ahead: a full 0.5 s window again, not an instant re-arm
  back = drive(rd, 1.5, lambda t: stopped_car(t - 2.5), start=2.5, k0=300)
  first = next((i for i, x in enumerate(back) if marked(x)), None)
  assert first is not None and first * DT >= slg.PERSIST_S - 2 * DT


def test_a_track_that_returns_too_close_to_stop_gently_is_not_taken():
  rd = preap_rd()
  drive(rd, 2.0, stopped_car)
  drive(rd, 0.5, lambda t: ([], stopped_car(t)[1]), start=2.0, k0=100)
  back = drive(rd, 1.0, stopped_car, start=2.5, k0=300)            # 65 m ahead at 49 mph: needs more than 3 m/s^2
  assert not any(marked(x) for x in back)


def test_dropout_with_the_camera_lead_still_there_uses_the_camera_lead():
  cam_only = lambda t: ([], (100.0 - 5.0 * t + 1.52, V - 5.0, 0.8))
  out = drive(preap_rd(), 1.0, cam_only)
  assert all(x.present and not x.radar for x in out)


# ---- a fixed (stuck) retrofit track never becomes a fusion lead ----

@pytest.mark.parametrize("cam", [(0.0, 0.0, 0.0), (18.77, 14.0, 0.9)])
def test_fixed_range_track_while_speeding_up_is_never_promoted(cam):
  fixed = lambda t: ([(1, 17.25, 0.0, 0.0), (2, 40.0, 0.5, 0.0), (3, 53.4, -0.3, 0.0)], cam)
  rd = preap_rd(radar_only_lead=True)
  out = []
  for k in range(int(round(10.0 / DT))):
    t = k * DT
    tracks, vision = fixed(t)
    sm, rr = stream(5.0 + 1.0 * t, tracks, vision)
    sm.recv_frame["carState"] = k + 1
    sm.logMonoTime["modelV2"] = int((1.0 + t) * 1e9)
    rd.update(sm, rr)
    out.append(rd.radar_state.leadOne)
  assert not any(marked(x) for x in out)
  assert not any(x.present and x.radar and x.modelProb == 0.0 for x in out)     # not a radar-only lead either


# ---- cars that must not change ----

@pytest.mark.parametrize("scene,secs", [(stopped_car, 2.0), (moving_closing_car, 2.5), (stopping_car, 3.0)])
def test_pre_ap_without_the_rules_never_marks_a_lead(scene, secs):
  # camera-only Pre-AP and steering-only Pre-AP are built as plain_preap_rd: no mark, same as before this change
  assert not any(marked(x) for x in drive(plain_preap_rd(), secs, scene))


def test_plain_pre_ap_is_identical_to_the_0_11_2_pre_ap_build():
  old = RadarD(lead_threshold=.35, vision_only_gate=True, preap=True)
  new = plain_preap_rd(radar_guards=False)
  for scene, secs in ((stopped_car, 2.0), (moving_closing_car, 2.0), (stopping_car, 3.0)):
    assert [x.to_dict() for x in drive(old, secs, scene)] == [x.to_dict() for x in drive(new, secs, scene)]


def test_ap1_radard_object_is_unchanged_by_the_new_argument():
  a = RadarD(lead_threshold=.35, vision_only_gate=True, ap1_lead_filter=True, radar_priority=True, lead_lock=True, stopped_lead_gate=True)
  b = RadarD(lead_threshold=.35, vision_only_gate=True, ap1_lead_filter=True, radar_priority=True, lead_lock=True, stopped_lead_gate=True,
             radar_guards=False)
  assert a.ghost_filter is not None and a.far_hold is not None and b.ghost_filter is not None and b.far_hold is not None
  for scene, secs in ((stopped_car, 2.0), (moving_closing_car, 2.0), (stopping_car, 3.0)):
    assert [x.to_dict() for x in drive(a, secs, scene)] == [x.to_dict() for x in drive(b, secs, scene)]
