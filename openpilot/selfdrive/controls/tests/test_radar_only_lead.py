"""Radar-only close lead (radar_only_lead.py): off by default, strict gates from the logged false-positive review."""
from types import SimpleNamespace as NS

from openpilot.selfdrive.controls.lib import radar_only_lead as rol
from openpilot.selfdrive.controls.radard import radar_only_lead_enabled

DT = 0.05
PX = [0.0, 20.0, 40.0, 60.0, 80.0, 100.0]
PY = [0.0] * 6


def tr(d, y=0.0, vrel=-3.0, v_ego=20.0):
  return NS(dRel=d, yRel=y, vRel=vrel, vLead=v_ego + vrel)


def run(gate, tracks_fn, n, v_ego=20.0, vision=(), cur=None, py=PY):
  out = None
  for k in range(n):
    out = gate.update(v_ego, tracks_fn(k), PX, py, vision, cur)
  return out


def test_off_by_default():
  g = rol.RadarOnlyLeadGate(DT)
  assert run(g, lambda k: {1: tr(40)}, 40) is None


def test_moving_in_lane_closing_car_after_persistence():
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  n = int(rol.PERSIST_S / DT)
  assert run(g, lambda k: {1: tr(40)}, n - 1) is None
  assert run(g, lambda k: {1: tr(40)}, 1).dRel == 40


def test_stationary_objects_never_qualify():
  # overhead sign / clutter: closing at ego speed, track speed ~0
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g, lambda k: {1: tr(50 - k * 1.0, vrel=-20.0)}, 30) is None


def test_track_once_stationary_stays_excluded():
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  run(g, lambda k: {1: tr(50, vrel=-19.5)}, 5)
  assert run(g, lambda k: {1: tr(40, vrel=-3.0)}, 40) is None


def test_adjacent_lane_and_far_and_slow_ego_rejected():
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g, lambda k: {1: tr(40, y=1.5)}, 40) is None
  assert run(g, lambda k: {1: tr(70)}, 40) is None
  assert run(g, lambda k: {1: tr(40, v_ego=4.0)}, 40, v_ego=4.0) is None
  assert run(g, lambda k: {1: tr(40, vrel=-0.5)}, 40) is None


def test_path_curvature_is_used():
  py = [0.0, 0.5, 1.6, 3.0, 4.0, 5.0]                     # path bends right (positive)
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  # a car 40 m ahead on the bending path sits at yRel ~ -1.6 (left-positive radar frame)
  assert run(g, lambda k: {1: tr(40, y=-1.6)}, 40, py=py) is not None
  g2 = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g2, lambda k: {1: tr(40, y=0.0)}, 40, py=py) is None


def test_camera_match_or_closer_lead_wins():
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g, lambda k: {1: tr(40)}, 40, vision=(43.0,)) is None
  g2 = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g2, lambda k: {1: tr(40)}, 40, cur=30.0) is None
  g3 = rol.RadarOnlyLeadGate(DT, enabled=True)
  assert run(g3, lambda k: {1: tr(40)}, 40, cur=55.0).dRel == 40


def test_persistence_resets_on_a_break():
  g = rol.RadarOnlyLeadGate(DT, enabled=True)
  n = int(rol.PERSIST_S / DT)
  run(g, lambda k: {1: tr(40)}, n - 2)
  run(g, lambda k: {1: tr(40, y=2.0)}, 1)
  assert run(g, lambda k: {1: tr(40)}, n - 2) is None


def test_enable_file(tmp_path):
  p = tmp_path / "RadarOnlyCloseLead"
  assert radar_only_lead_enabled("TESLA_AP1_MODELS", True, str(p)) is False
  p.write_text("1")
  assert radar_only_lead_enabled("TESLA_AP1_MODELS", True, str(p)) is True
  assert radar_only_lead_enabled("TESLA_AP1_MODELS", False, str(p)) is False
  assert radar_only_lead_enabled("TESLA_PREAP_MODELS", True, str(p)) is False


# --- RadarD integration: the gate wired into radard with real capnp messages (modelV2 and carState as radard gets them) ---
from opendbc.car.structs import car  # noqa: E402
from openpilot.cereal import log  # noqa: E402
from openpilot.selfdrive.controls import radard as radard_mod  # noqa: E402
from openpilot.selfdrive.controls.radard import RadarD  # noqa: E402

PATH_X = [float(x) for x in range(0, 105, 3)]


class Stream(dict):
  seen = {"modelV2": True}

  def __init__(self, **kw):
    super().__init__(**kw)
    self.recv_frame = {"carState": 0}
    self.logMonoTime = {"modelV2": 0}

  def all_checks(self, services=None):
    return True


def _model(v_ego, leads):
  """leads: list of (distance in camera frame, prob) for leadsV3[0..1]. Path straight ahead."""
  model = log.ModelDataV2.new_message()
  model.velocity.x = [v_ego]
  model.position.x = PATH_X
  model.position.y = [0.0] * len(PATH_X)
  for lead, (x, prob) in zip(model.init("leadsV3", 2), leads, strict=True):
    lead.prob = prob
    for field, value in (("x", x), ("y", 0.0), ("v", v_ego), ("a", 0.0), ("xStd", 1.0), ("yStd", 1.0), ("vStd", 1.0), ("aStd", 1.0)):
      setattr(lead, field, [value])
  return model


def drive_radard(rd, seconds=3.0, v_ego=20.0, tracks=((7, 40.0, 0.0, -3.0),), leads=((0.0, 0.0), (0.0, 0.0)), as_reader=False):
  """tracks: (id, dRel, yRel, vRel), fixed in place (a steady closing speed would need a moving range; the gate needs only
  dRel, yRel, vRel). Returns the last radar_state."""
  for k in range(int(round(seconds / DT))):
    model = _model(v_ego, list(leads))
    cs = car.CarState.new_message()
    cs.vEgo = v_ego
    radar = car.RadarData.new_message()
    pts = radar.init("points", len(tracks))
    for pt, (tid, d, y, vr) in zip(pts, tracks, strict=True):
      pt.trackId, pt.dRel, pt.yRel, pt.vRel = tid, d, y, vr
    sm = Stream(modelV2=model, carState=cs)
    sm.recv_frame["carState"] = k + 1
    sm.logMonoTime["modelV2"] = int((1.0 + k * DT) * 1e9)
    if as_reader:   # radard reads modelV2 from the message reader, not from a builder
      ev = log.Event.new_message()
      ev.modelV2 = model
      with log.Event.from_bytes(ev.to_bytes()) as evr:
        sm["modelV2"] = evr.modelV2
        rd.update(sm, radar.as_reader())
    else:
      rd.update(sm, radar.as_reader())
  return rd.radar_state


def test_radard_uses_a_radar_only_lead_when_on():
  rs = drive_radard(RadarD(radar_only_lead=True))
  assert rs.leadOne.present and rs.leadOne.radar and rs.leadOne.radarTrackId == 7
  assert rs.leadOne.modelProb == 0.0 and abs(rs.leadOne.dRel - 40.0) < 1e-6
  assert not rs.leadTwo.present


def test_radard_radar_only_lead_with_message_reader():
  rs = drive_radard(RadarD(radar_only_lead=True), as_reader=True)
  assert rs.leadOne.present and rs.leadOne.radarTrackId == 7


def test_radard_radar_only_lead_with_ap1_filter_as_on_the_car():
  rs = drive_radard(RadarD(ap1_lead_filter=True, vision_only_gate=True, radar_only_lead=True), as_reader=True)
  assert rs.leadOne.present and rs.leadOne.radarTrackId == 7 and rs.leadOne.modelProb == 0.0


def test_radard_no_radar_only_lead_when_off():
  for rd in (RadarD(), RadarD(radar_only_lead=False)):
    assert not drive_radard(rd).leadOne.present


def test_radard_closer_radar_only_track_replaces_a_far_camera_lead():
  far = ((80.0 + 1.52, 0.9), (0.0, 0.0))
  on = drive_radard(RadarD(radar_only_lead=True), leads=far)
  assert on.leadOne.radarTrackId == 7 and on.leadOne.dRel < 41
  off = drive_radard(RadarD(), leads=far)
  assert off.leadOne.present and abs(off.leadOne.dRel - 80.0) < 1e-6 and not off.leadOne.radar


def test_radard_camera_confirmed_lead_is_kept():
  near = ((40.0 + 1.52, 0.9), (0.0, 0.0))                         # camera lead on the same car
  on = drive_radard(RadarD(radar_only_lead=True), leads=near)
  off = drive_radard(RadarD(), leads=near)
  assert on.leadOne.to_dict() == off.leadOne.to_dict() and on.leadOne.modelProb > 0.5


def test_radard_stationary_track_is_not_a_lead():
  rs = drive_radard(RadarD(radar_only_lead=True), tracks=((9, 40.0, 0.0, -20.0),))   # track speed 0 = overhead sign
  assert not rs.leadOne.present


def test_radard_radar_only_failure_logs_once_and_stays_stock(monkeypatch):
  calls = []
  monkeypatch.setattr(radard_mod.cloudlog, "exception", lambda *a, **k: calls.append(a))
  rd = RadarD(radar_only_lead=True)

  def boom(*a, **k):
    raise RuntimeError("test")
  monkeypatch.setattr(rd.radar_only, "update", boom)
  rs = drive_radard(rd, seconds=3.0)
  assert len(calls) == 1 and not rd.radar_only.enabled
  assert not rs.leadOne.present                                    # stock selection: no camera lead, no override
