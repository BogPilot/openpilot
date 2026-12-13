"""AP1 stopped lead gate (stopped_lead_gate.py) and the radar lead lock (radard.lead_lock_track).

Both only ever add braking: the gate replaces leadOne only by a closer (or the same, camera-only) stopped radar car in our path
that the camera lines up with by distance, marked so the planner caps its braking at 1.5 m/s2 and adds no cruise
acceleration; the lock only keeps an already camera-matched radar lead that has slowed below 3 m/s. Pre-AP runs them only with the
Bosch radar retrofit and openpilot longitudinal (test_preap_radar_fusion.py).
The planner side is in test_stopped_lead_gate_planner.py."""
import math
from types import SimpleNamespace as NS

import pytest

from opendbc.car.structs import car
from openpilot.cereal import log
from openpilot.selfdrive.controls import radard
from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.selfdrive.controls.tests.test_preap_radar_filters_radard import DT, Stream

V = 22.0                                  # 49 mph
PX = [i * 6.0 for i in range(33)]         # straight planned path to 192 m
PY = [0.0] * 33


def tr(d, y=0.0, v_lead=0.0, v_ego=V, ident=1):
  return NS(dRel=d, yRel=y, vRel=v_lead - v_ego, vLead=v_lead, identifier=ident)


def stopped(t, d0=110.0, v_lead=0.0, y=0.0, ident=1):
  return {ident: tr(d0 - (V - v_lead) * t, y=y, v_lead=v_lead, ident=ident)}


def run_gate(g, seconds, tracks_fn, cam=lambda t, d: (0.5, d), lead=lambda t, d: (False, math.nan, math.nan, True),
             stock_req=0.0, v_ego=V, px=PX, py=PY):
  out = []
  for k in range(int(round(seconds / DT))):
    t = k * DT
    tracks = tracks_fn(t)
    d = min(x.dRel for x in tracks.values()) if tracks else math.nan
    cam_prob, cam_d = cam(t, d)
    present, ld, lv, lr = lead(t, d)
    out.append(g.update(v_ego, tracks, cam_prob, cam_d, px, py, present, ld, lv, stock_req, lead_radar=lr))
  return out


def first(out):
  return next((i for i, x in enumerate(out) if x is not None), None)


# ---- switch and platforms ----

@pytest.mark.parametrize("fp,op_long,on", [("TESLA_AP1_MODELS", True, True), ("TESLA_AP1_MODELX", True, True),
                                           ("TESLA_AP1_MODELS", False, False), ("TESLA_AP1_MODELX", False, False),
                                           ("TESLA_PREAP_MODELS", True, False), ("TESLA_MODEL_3", True, False), ("", True, False)])
def test_on_by_default_only_for_ap1_radar_cars_with_op_long(tmp_path, fp, op_long, on):
  assert slg.stopped_lead_gate_enabled(fp, op_long, path=tmp_path / "absent") is on
  assert radard.radar_lead_lock_enabled(fp, op_long, path=tmp_path / "absent") is on


def test_switch_file(tmp_path):
  p = tmp_path / slg.STOPPED_LEAD_GATE_KEY
  for text, on in (("0", False), ("false", False), ("off", False), ("1", True), ("", True)):
    p.write_text(text)
    assert slg.stopped_lead_gate_enabled("TESLA_AP1_MODELS", True, path=p) is on
  slg.set_stopped_lead_gate(False, path=p)
  assert p.read_text() == "0" and not slg.stopped_lead_gate_enabled("TESLA_AP1_MODELS", True, path=p)
  slg.set_stopped_lead_gate(True, path=p)
  assert p.read_text() == "1" and slg.stopped_lead_gate_enabled("TESLA_AP1_MODELS", True, path=p)
  lock = tmp_path / "RadarLeadLock"
  lock.write_text("0")
  assert not radard.radar_lead_lock_enabled("TESLA_AP1_MODELS", True, path=lock)


def test_off_unless_asked():
  rd = RadarD()
  assert rd.stopped_gate is None and rd.lead_lock is False
  rd = RadarD(lead_lock=True, stopped_lead_gate=True)
  assert rd.stopped_gate is not None and rd.lead_lock is True


# ---- path offset ----

def test_path_offset_follows_a_curve_and_extends_past_the_end():
  px = [0.0, 50.0, 100.0]
  py = [0.0, 1.0, 3.0]                    # model y is right-positive, radar y left-positive
  assert slg.path_offset(50.0 - 1.52, -1.0, px, py) == pytest.approx(0.0)
  assert slg.path_offset(150.0 - 1.52, -4.5, px, py) == pytest.approx(0.0)    # 3 + 50 * (3 - 0) / 100
  assert math.isnan(slg.path_offset(50.0, 0.0, [], []))


# ---- the gate rule ----

def test_stopped_car_in_path_with_the_camera_at_the_same_distance_fires_after_half_a_second():
  out = run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped)
  assert first(out) == int(round(slg.PERSIST_S / DT))      # a full 0.5 s window
  assert all(x is not None for x in out[first(out):])


def test_disabled_never_fires():
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=False), 2.0, stopped)) is None


@pytest.mark.parametrize("kw", [dict(y=1.5), dict(y=-1.5), dict(v_lead=6.0), dict(v_lead=-3.0), dict(d0=200.0)])
def test_off_path_moving_oncoming_or_too_far_never_fires(kw):
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, lambda t: stopped(t, **kw))) is None


def test_needs_the_camera_at_about_the_same_distance():
  g = slg.StoppedLeadGate(DT, enabled=True)
  assert first(run_gate(g, 2.0, stopped, cam=lambda t, d: (0.05, d))) is None          # camera sees nothing
  g = slg.StoppedLeadGate(DT, enabled=True)
  assert first(run_gate(g, 2.0, stopped, cam=lambda t, d: (0.5, d * 1.4))) is None     # camera thing much farther


def test_a_moving_radar_car_at_the_camera_distance_explains_the_camera():
  # an overhead sign closing in on a car we follow at 85 m: the camera sees the car, the moving radar track explains it
  both = lambda t: {**stopped(t), 2: tr(85.0, y=0.5, v_lead=V, ident=2)}
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, both, cam=lambda t, d: (0.9, 85.0))) is None
  # without the moving car the same camera distance corroborates the stopped track
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, cam=lambda t, d: (0.9, 85.0))) is not None


def test_a_return_that_appears_too_close_to_stop_gently_is_not_taken():
  # 49 mph, a stopped return first seen 30 m (98 ft) ahead: it would need about 10 m/s2; real cars are seen much farther out
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 1.0, lambda t: stopped(t, d0=45.0))) is None
  # the same speed from 110 m (361 ft) needs about 2.6 m/s2: taken
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 1.0, stopped)) is not None
  # 70 mph toward a stopped queue 140 m (459 ft) out needs about 3.7 m/s2, but it is far: taken
  fast = lambda t: {1: tr(140.0 - 31.3 * t, v_lead=0.0, v_ego=31.3)}
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 1.0, fast, v_ego=31.3)) is not None


def test_below_11_mph_never_fires():
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, v_ego=4.0)) is None


def test_only_adds_braking_against_the_current_lead():
  # a lead that already asks for more than 1 m/s2 is left to the stock planner
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, stock_req=slg.STOCK_REQ_MAX + 0.1)) is None
  # a closer radar-backed car stays the lead
  closer = lambda t, d: (True, d - 30.0, 15.0, True)
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, lead=closer)) is None
  # a slow lead the planner already has at about this distance: nothing to add
  same_slow = lambda t, d: (True, d + 2.0, 1.0, True)
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, lead=same_slow)) is None
  # the camera's own lead at about the same distance but read as moving (the stopped-car miss): replaced
  cam_moving = lambda t, d: (True, d * 0.9, 15.0, False)
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, lead=cam_moving)) is not None
  # a farther lead: replaced
  farther = lambda t, d: (True, d + 40.0, 20.0, True)
  assert first(run_gate(slg.StoppedLeadGate(DT, enabled=True), 2.0, stopped, lead=farther)) is not None


def test_holds_while_the_camera_lost_it_for_under_a_second_then_releases():
  g = slg.StoppedLeadGate(DT, enabled=True)
  cam = lambda t, d: (0.5, d) if t < 1.0 else (0.0, math.nan)
  out = run_gate(g, 3.0, stopped, cam=cam)
  k1 = int(round(1.0 / DT))
  assert all(x is not None for x in out[first(out):k1 + int(slg.HOLD_CORR_S / DT) - 1])
  assert all(x is None for x in out[k1 + int(slg.HOLD_CORR_S / DT) + 2:])


# ---- the real RadarD ----

def stream(v_ego, tracks, vision):
  model = log.ModelDataV2.new_message()
  model.velocity.x = [v_ego]
  model.position.x = PX
  model.position.y = PY
  for i, lead_ in enumerate(model.init("leadsV3", 2)):
    x, v, prob = vision if i == 0 else (0.0, 0.0, 0.0)
    lead_.prob = prob
    for field, value in (("x", x), ("y", 0.0), ("v", v), ("a", 0.0), ("xStd", 1.0), ("yStd", 1.0), ("vStd", 1.0), ("aStd", 1.0)):
      setattr(lead_, field, [value])
  cs = car.CarState.new_message()
  cs.vEgo = v_ego
  radar = car.RadarData.new_message()
  pts = radar.init("points", len(tracks))
  for p, (ident, d, y, vrel) in zip(pts, tracks, strict=True):
    p.trackId, p.dRel, p.yRel, p.vRel = ident, d, y, vrel
  return Stream(modelV2=model, carState=cs), radar


def drive(rd, seconds, scene, v_ego=V):
  """scene(t) -> (tracks [(id, d, y, vrel)], vision (x_cam, v, prob))."""
  out = []
  for k in range(int(round(seconds / DT))):
    tracks, vision = scene(k * DT)
    sm, rr = stream(v_ego, tracks, vision)
    sm.recv_frame["carState"] = k + 1
    sm.logMonoTime["modelV2"] = int((1.0 + k * DT) * 1e9)
    rd.update(sm, rr)
    out.append(rd.radar_state.leadOne)
  return out


def ap1(**kw):
  return RadarD(lead_threshold=.35, vision_only_gate=True, ap1_lead_filter=True, radar_priority=True, **kw)


def stopping_car(t):
  """A car 100 m ahead at 9 m/s brakes to a stop from t = 1 s; the camera keeps reading it as a 15 m/s car slightly closer."""
  tau = min(max(t - 1.0, 0.0), 2.25)
  v_lead = 9.0 - 4.0 * tau
  x_lead = 100.0 + 9.0 * min(t, 1.0) + 9.0 * tau - 2.0 * tau ** 2
  d = x_lead - V * t
  return [(7, d, 0.0, v_lead - V)], (d * 0.92 + 1.52, 15.0, 0.7)


def test_lock_keeps_the_stopping_radar_lead_that_stock_drops():
  base, lock = drive(ap1(), 3.0, stopping_car), drive(ap1(lead_lock=True), 3.0, stopping_car)
  late = int(round(2.6 / DT))
  assert base[late].present and not base[late].radar                     # stock: the "moving" camera lead
  assert lock[late].present and lock[late].radar and lock[late].vLead < 3.0
  assert lock[late].dRel >= base[late].dRel - 30.0
  for b, a in zip(base, lock, strict=True):                              # never a faster or farther lead than stock
    if b.present and a.present and a.radar and a.vLead < 3.0:
      assert a.vLead <= b.vLead + 1e-6


def test_lock_lets_go_when_the_car_leaves_our_path():
  def scene(t):
    tracks, vision = stopping_car(t)
    if t > 2.2:
      tracks = [(7, tracks[0][1], 2.0, tracks[0][3])]                      # 6.5 ft to the side
    return tracks, vision
  lock = drive(ap1(lead_lock=True), 3.0, scene)
  assert not lock[-1].radar


def test_lock_never_takes_a_stationary_object_that_was_never_a_moving_lead():
  sign = lambda t: ([(7, 110.0 - V * t, 0.0, -V)], (110.0 - V * t + 1.52, 15.0, 0.7))
  out = drive(ap1(lead_lock=True), 2.5, sign)
  assert not any(x.present and x.radar and x.vLead < 3.0 and x.modelProb > 0.35 for x in out)


def test_gate_in_radard_marks_the_stopped_car_and_is_capped():
  stopped_car = lambda t: ([(7, 120.0 - V * t, 0.0, -V)], ((120.0 - V * t) * 0.92 + 1.52, 14.0, 0.5))
  base, gate = drive(ap1(), 2.0, stopped_car), drive(ap1(stopped_lead_gate=True), 2.0, stopped_car)
  assert not any(x.present and x.radar for x in base)
  got = [x for x in gate if x.present and x.radar]
  assert got and all(rp.is_marked(x) and rp.is_stopped_gate_lead(x) for x in got)
  assert all(x.aLeadK <= 0.0 for x in got)
  assert rp.cap_lead_decel(-3.0, got[-1]) == -rp.RP_DECEL_CAP
  assert rp.inhibit_cruise_accel(0.4, got[-1]) == 0.0 and rp.inhibit_cruise_accel(-0.4, got[-1]) == -0.4


def test_everything_else_is_identical_to_stock():
  mover = lambda t: ([(7, 60.0 - 2.0 * t, 0.3, -2.0)], (60.0 - 2.0 * t + 1.52, V - 2.0, 0.9))
  a = drive(ap1(), 2.0, mover)
  b = drive(ap1(lead_lock=True, stopped_lead_gate=True), 2.0, mover)
  assert [x.to_dict() for x in a] == [x.to_dict() for x in b]


def test_gate_failure_falls_back_to_stock(monkeypatch):
  rd = ap1(stopped_lead_gate=True)
  monkeypatch.setattr(rd.stopped_gate, "update", lambda *a, **k: 1 / 0)
  drive(rd, 0.2, lambda t: ([(7, 80.0, 0.0, -V)], (81.5, 14.0, 0.5)))
  assert rd.stopped_gate is None


# ---- planner settle request (radar_priority.StoppedGateSettle) ----

def slg_lead(d, v=0.0, prob=slg.SLG_MODEL_PROB, radar=True):
  return NS(present=True, radar=radar, modelProb=prob, dRel=d, vLead=v)


def test_settle_asks_gently_and_at_once_for_a_marked_stopped_car():
  s = rp.StoppedGateSettle(0.05)
  out = [s.update(18.0, slg_lead(127.0)) for _ in range(30)]
  want = -min(rp.required_decel(18.0, 0.0, 127.0) * rp.SETTLE_MARGIN, rp.RP_DECEL_CAP)
  assert out[0] == pytest.approx(-0.1)                      # jerk limited onset, 2 m/s3
  assert out[-1] == pytest.approx(want) and -rp.RP_DECEL_CAP <= want < -1.0
  assert all(-rp.RP_DECEL_CAP <= a <= 0.0 for a in out)


def test_settle_never_more_than_the_cap_and_releases_gently():
  s = rp.StoppedGateSettle(0.05)
  out = [s.update(25.0, slg_lead(60.0)) for _ in range(40)]
  assert min(out) == pytest.approx(-rp.RP_DECEL_CAP)
  rel = [s.update(25.0, slg_lead(60.0, prob=0.9)) for _ in range(20)]  # camera agrees: the stock plan owns it
  assert rel[0] == pytest.approx(-rp.RP_DECEL_CAP + 0.1) and rel[-1] == 0.0
  assert all(b >= a for a, b in zip(rel, rel[1:], strict=False))


@pytest.mark.parametrize("lead", [slg_lead(80.0, prob=rp.RP_MODEL_PROB), slg_lead(80.0, prob=0.6), slg_lead(80.0, radar=False),
                                  NS(present=False, radar=True, modelProb=slg.SLG_MODEL_PROB, dRel=80.0, vLead=0.0), None])
def test_settle_is_zero_for_any_other_lead(lead):
  s = rp.StoppedGateSettle(0.05)
  assert all(s.update(20.0, lead) == 0.0 for _ in range(20))


def test_settle_is_never_positive():
  s = rp.StoppedGateSettle(0.05)
  assert all(s.update(v, slg_lead(d, v=lv)) <= 0.0 for v in (0.0, 5.0, 30.0) for d in (1.0, 20.0, 150.0) for lv in (-1.5, 0.0, 4.0))


def test_settle_zero_when_not_engaged_or_not_closing():
  s = rp.StoppedGateSettle(0.05)
  for _ in range(10):
    s.update(20.0, slg_lead(80.0))
  assert s.update(20.0, slg_lead(80.0), reset=True) == 0.0
  assert all(s.update(3.0, slg_lead(80.0, v=4.0)) == 0.0 for _ in range(5))
