"""Radar priority (radar_priority.py): a steady, moving, in-lane radar track becomes leadOne when radard has no radar-matched lead.

The module rules (steady track, selection, planner helpers) and the real RadarD with a fake SubMaster. The planner side is in
test_radar_priority_planner.py."""
from types import SimpleNamespace as NS

from opendbc.car.structs import car
from openpilot.cereal import log
from openpilot.selfdrive.controls import radard
from openpilot.selfdrive.controls.lib import radar_priority as rp
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.selfdrive.controls.tests.test_preap_radar_filters_radard import DT, Stream

V = 20.0


def tr(d, y=0.0, vrel=-8.0, v_ego=V, ident=1):
  return NS(dRel=d, yRel=y, vRel=vrel, vLead=v_ego + vrel, identifier=ident)


def run(p, tracks_fn, n, v_ego=V):
  for k in range(n):
    p.update(v_ego, tracks_fn(k))
  return p.cand


def closing_track(k, d0=80.0, vrel=-8.0, **kw):
  return {1: tr(d0 + vrel * k * DT, vrel=vrel, **kw)}


# ---- steady track rule ----

def test_off_by_default_and_when_disabled():
  assert run(rp.RadarPriority(DT), closing_track, 40) is None
  assert RadarD().radar_priority is None and RadarD(radar_priority=True).radar_priority is not None


def test_moving_in_lane_closing_track_qualifies_after_0_6_s():
  p = rp.RadarPriority(DT, enabled=True)
  seen = []
  for k in range(20):
    p.update(V, closing_track(k))
    seen.append(p.cand is not None)
  assert seen.index(True) == int(round(rp.MIN_AGE_S / DT))      # 13th sample = 0.6 s of the same track
  assert all(seen[seen.index(True):])


def slow_lead(v_lead):
  return lambda k: {1: NS(dRel=80.0 - (V - v_lead) * k * DT, yRel=0.0, vRel=v_lead - V, vLead=v_lead, identifier=1)}


def test_stationary_and_slow_targets_never_qualify():
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, lambda k: {1: tr(80.0 - 20.0 * k * DT, vrel=-V)}, 25) is None            # overhead sign, lead speed 0
  assert run(rp.RadarPriority(DT, enabled=True), slow_lead(1.0), 25) is None             # lead speed 2.2 mph


def test_floor_is_4_mph():
  assert rp.MIN_LEAD_SPEED_MS == 4.0 * 0.44704
  assert run(rp.RadarPriority(DT, enabled=True), slow_lead(4.0 * 0.44704), 25) is not None   # 4 mph: taken
  assert run(rp.RadarPriority(DT, enabled=True), slow_lead(3.5 * 0.44704), 25) is None       # 3.5 mph: left to the camera
  assert run(rp.RadarPriority(DT, enabled=True), slow_lead(2.5), 25) is not None             # 5.6 mph: taken


def test_not_closing_out_of_range_or_out_of_lane_never_qualifies():
  for kw in (dict(vrel=-0.5), dict(d0=10.0, vrel=-1.5), dict(d0=300.0)):
    p = rp.RadarPriority(DT, enabled=True)
    assert run(p, lambda k, kw=kw: closing_track(k, **kw), 40) is None, kw
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, lambda k: closing_track(k, y=1.5), 40) is None
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, lambda k: closing_track(k, y=-1.5), 40) is None


def test_one_noisy_lateral_sample_does_not_break_the_median():
  p = rp.RadarPriority(DT, enabled=True)
  def trk(k):
    t = closing_track(k)
    t[1].yRel = 2.0 if k == 18 else 0.4
    return t
  assert run(p, trk, 20) is not None


def test_doppler_must_match_the_range_slope():
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, lambda k: {1: tr(80.0, vrel=-8.0)}, 40) is None     # range fixed while vRel says 8 m/s closing
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, lambda k: {1: tr(80.0 - 8.0 * k * DT, vrel=-4.0)}, 40) is None


def test_new_track_id_or_a_gap_restarts_the_age():
  p = rp.RadarPriority(DT, enabled=True)
  assert run(p, closing_track, 30) is not None
  assert run(p, lambda k: {}, 1) is None
  assert run(p, lambda k: closing_track(k + 30), 5) is None          # same id, history was dropped with the gap
  assert run(p, lambda k: closing_track(k + 35, ident=2), 5) is None


def test_closest_steady_track_wins_and_stationary_in_lane_tracks_are_listed_for_corroboration():
  p = rp.RadarPriority(DT, enabled=True)
  def tracks(k):
    return {1: tr(90.0 - 8.0 * k * DT, vrel=-8.0, ident=1), 2: tr(60.0 - 8.0 * k * DT, vrel=-8.0, ident=2),
            3: tr(70.0 - V * k * DT, vrel=-V, ident=3)}
  c = run(p, tracks, 20)
  assert c.identifier == 2 and len(p.steady_d) == 3


# ---- selection ----

def cand_for(d=70.0, vrel=-8.0):
  p = rp.RadarPriority(DT, enabled=True)
  run(p, lambda k: closing_track(k, d0=d + 8 * 20 * DT, vrel=vrel), 21)
  assert p.cand is not None
  return p


def test_no_stock_lead_takes_the_track():
  p = cand_for()
  assert p.select(V, False, 0.0, 0.0, False, -1) is p.cand


def test_stock_lead_rules():
  p = cand_for(70.0)
  d = p.cand.dRel
  assert p.select(V, True, d - 5, 10.0, False, -1) is None                  # a nearer lead stays
  assert p.select(V, True, d + 20, 18.0, False, -1) is p.cand               # a camera-only lead farther away is replaced
  assert p.select(V, True, d * 1.2, 5.0, True, 99) is None                  # radar-matched within 25%: stock
  assert p.select(V, True, d * 1.3, 18.0, True, 99) is p.cand               # radar-matched more than 25% farther: replaced
  assert p.select(V, True, d * 1.3, 18.0, True, p.cand.identifier) is None  # it is the same track
  assert p.select(V, True, d + 20, 2.0, False, -1) is None                  # stock lead already asks for more than 1.0 m/s^2
  assert p.select(V, True, d + 20, 5.0, False, -1) is None                  # and the track would ask for less than the stock lead


def test_replacement_never_asks_for_less_braking_than_stock():
  p = cand_for(70.0)
  req_c = rp.required_decel(V, p.cand.vLead, p.cand.dRel)
  for d in range(int(p.cand.dRel) + 1, 160, 7):
    for vl in (0.0, 3.0, 6.0, 9.0, 12.0, 16.0, 19.0, 25.0):
      for radar in (False, True):
        if p.select(V, True, float(d), vl, radar, 99) is not None:
          assert req_c >= rp.required_decel(V, vl, float(d)) - 1e-9


def test_lead_dict_never_predicts_a_lead_that_speeds_up_or_less_braking_than_stock():
  t = tr(70.0)
  t.get_RadarState = lambda prob: {"dRel": 70.0, "aLeadK": 2.0, "modelProb": prob, "present": True, "radar": True}
  assert rp.lead_dict(t, False, 0.0)["aLeadK"] == 0.0
  assert rp.lead_dict(t, True, 0.5)["aLeadK"] == 0.0 and rp.lead_dict(t, True, -0.4)["aLeadK"] == -0.4
  t.get_RadarState = lambda prob: {"dRel": 70.0, "aLeadK": -1.0, "modelProb": prob, "present": True, "radar": True}
  assert rp.lead_dict(t, False, 0.0)["aLeadK"] == -1.0 and rp.lead_dict(t, True, -0.4)["aLeadK"] == -1.0
  assert abs(rp.lead_dict(t, False, 0.0)["modelProb"] - rp.RP_MODEL_PROB) < 1e-9


# ---- planner helpers ----

def lead(prob=rp.RP_MODEL_PROB, radar=True, present=True, vrel=-8.0, d=70.0):
  return NS(present=present, radar=radar, modelProb=prob, vRel=vrel, dRel=d)


def test_mark_is_exact():
  assert rp.is_marked(lead())
  assert not rp.is_marked(lead(prob=0.0)) and not rp.is_marked(lead(prob=0.5)) and not rp.is_marked(lead(prob=1.0))
  assert not rp.is_marked(lead(radar=False)) and not rp.is_marked(lead(present=False))
  assert not rp.is_marked(None)


def test_decel_cap_only_raises_and_only_when_marked():
  assert rp.cap_lead_decel(-3.0, lead()) == -rp.RP_DECEL_CAP
  assert rp.cap_lead_decel(-1.0, lead()) == -1.0 and rp.cap_lead_decel(0.4, lead()) == 0.4
  assert rp.cap_lead_decel(-3.0, lead(prob=0.9)) == -3.0 and rp.cap_lead_decel(-3.0, lead(present=False)) == -3.0


def test_cruise_inhibit_only_lowers_and_only_for_a_fast_closing_marked_lead():
  assert rp.inhibit_cruise_accel(0.5, lead(vrel=-6.0, d=90.0)) == 0.0
  assert rp.inhibit_cruise_accel(-0.5, lead(vrel=-6.0, d=90.0)) == -0.5
  assert rp.inhibit_cruise_accel(0.0, lead(vrel=-6.0, d=90.0)) == 0.0
  assert rp.inhibit_cruise_accel(0.5, lead(vrel=-4.0, d=90.0)) == 0.5          # not closing fast
  assert rp.inhibit_cruise_accel(0.5, lead(vrel=-6.0, d=110.0)) == 0.5         # not inside 100 m
  assert rp.inhibit_cruise_accel(0.5, lead(prob=1.0, vrel=-6.0, d=90.0)) == 0.5  # not marked


def test_never_returns_more_than_it_was_given():
  for a in (-4.0, -1.6, -1.0, 0.0, 0.7, 1.6):
    for ld in (lead(), lead(prob=1.0), lead(present=False)):
      assert rp.cap_lead_decel(a, ld) >= a and rp.inhibit_cruise_accel(a, ld) <= a


def test_enable_switch(tmp_path):
  f = tmp_path / "RadarPriorityLead"
  assert rp.radar_priority_enabled("TESLA_AP1_MODELS", True, str(f)) is True            # absent: on
  f.write_text("0")
  assert rp.radar_priority_enabled("TESLA_AP1_MODELS", True, str(f)) is False
  f.write_text("1")
  assert rp.radar_priority_enabled("TESLA_AP1_MODELS", True, str(f)) is True
  assert rp.radar_priority_enabled("TESLA_AP1_MODELS", False, str(tmp_path / "none")) is False   # stock cruise
  assert rp.radar_priority_enabled("HONDA_CIVIC", True, str(tmp_path / "none")) is False


# ---- real RadarD ----

def stream(v_ego, tracks, vision=None):
  """tracks: [(id, d, y, vrel)]; vision: (x_cam, v, prob) for the first camera lead."""
  model = log.ModelDataV2.new_message()
  model.velocity.x = [v_ego]
  for i, lead_ in enumerate(model.init("leadsV3", 2)):
    x, v, prob = vision if (vision is not None and i == 0) else (0.0, 0.0, 0.0)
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


def drive(rd, seconds, tracks_fn, vision=None, v_ego=V):
  out = []
  for k in range(int(round(seconds / DT))):
    sm, rr = stream(v_ego, tracks_fn(k * DT), vision)
    sm.recv_frame["carState"] = k + 1
    sm.logMonoTime["modelV2"] = int((1.0 + k * DT) * 1e9)
    rd.update(sm, rr)
    out.append(rd.radar_state.leadOne)
  return out


def gated(radar_priority):
  return RadarD(lead_threshold=.35, vision_only_gate=True, ap1_lead_filter=True, radar_priority=radar_priority)


def test_no_camera_lead_slow_car_ahead_becomes_a_marked_radar_lead():
  mover = lambda t: [(7, 80.0 - 8.0 * t, 0.2, -8.0)]
  stock = drive(gated(False), 2.0, mover)
  assert not any(x.present for x in stock)
  new = drive(gated(True), 2.0, mover)
  assert not new[10].present and new[16].present
  x = new[-1]
  assert x.radar and x.radarTrackId == 7 and abs(x.modelProb - rp.RP_MODEL_PROB) < 1e-5 and rp.is_marked(x)
  assert abs(x.dRel - (80.0 - 8.0 * 1.95)) < 0.5


def test_stationary_track_is_not_taken():
  stat = lambda t: [(7, 80.0 - V * t, 0.2, -V)]
  assert not any(x.present for x in drive(gated(True), 2.0, stat))


def test_camera_confirmed_radar_lead_is_unchanged():
  # camera and radar agree on a car 40 m ahead: stock leadOne, no mark
  same = lambda t: [(7, 40.0, 0.0, -2.0)]
  vision = (41.52, V - 2.0, 0.9)
  a = drive(gated(False), 2.0, same, vision)
  b = drive(gated(True), 2.0, same, vision)
  assert [x.to_dict() for x in a] == [x.to_dict() for x in b]
  assert b[-1].present and abs(b[-1].modelProb - 0.9) < 1e-3 and not rp.is_marked(b[-1])


def test_camera_lead_far_off_is_replaced_by_the_nearer_steady_track():
  mover = lambda t: [(7, 70.0 - 8.0 * t, 0.2, -8.0)]
  vision = (121.52, V - 2.0, 0.9)               # 120 m, 40% beyond the radar range: outside the association gate
  a = drive(gated(False), 2.0, mover, vision)[-1]
  b = drive(gated(True), 2.0, mover, vision)[-1]
  assert a.present and not a.radar and abs(a.dRel - 120.0) < 1.0
  assert b.present and b.radar and rp.is_marked(b) and b.dRel < 60.0


def test_vision_only_gate_keeps_the_only_lead_while_a_steady_track_corroborates_it():
  # a steady in-lane track 70 m ahead that is not closing (never a radar-priority lead), camera lead at 100 m, prob 0.5, closing
  # 3 m/s: no radar match (30 m off), so the gate blocks the camera lead
  still = lambda t: [(7, 70.0, 0.2, 0.0)]
  vision = (101.52, V - 3.0, 0.5)
  stock = drive(gated(False), 2.0, still, vision)
  assert not any(x.present for x in stock)
  new = drive(gated(True), 2.0, still, vision)
  assert not new[5].present                      # not steady yet
  x = new[-1]
  assert x.present and not x.radar and not rp.is_marked(x) and abs(x.modelProb - 0.5) < 1e-3


def test_vision_only_gate_still_blocks_without_a_track():
  vision = (101.52, V - 3.0, 0.5)
  assert not any(x.present for x in drive(gated(True), 2.0, lambda t: [], vision))
  far = lambda t: [(7, 140.0 - V * t * 0.0, 0.2, 0.0)]        # a track nowhere near the camera range
  assert not any(x.present for x in drive(gated(True), 2.0, far, vision))


def test_everything_else_is_identical_to_stock():
  # a stopped lead ahead, a car cutting out, adjacent lane traffic: no radar priority condition, outputs equal
  scen = lambda t: [(1, 30.0 - V * t * 0.0, 0.1, -V * 0.0), (2, 60.0, 3.5, -3.0), (3, 45.0, -2.8, -5.0)]
  vision = (31.52, 0.0, 0.9)
  a = drive(gated(False), 3.0, scen, vision, v_ego=0.0)
  b = drive(gated(True), 3.0, scen, vision, v_ego=0.0)
  assert [x.to_dict() for x in a] == [x.to_dict() for x in b]


def test_radard_failure_falls_back_to_stock(monkeypatch):
  rd = gated(True)
  monkeypatch.setattr(rd.radar_priority, "update", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
  out = drive(rd, 0.2, lambda t: [(7, 80.0 - 8.0 * t, 0.2, -8.0)])
  assert rd.radar_priority is None and not any(x.present for x in out)
  assert radard.RadarD.radar_priority is None
