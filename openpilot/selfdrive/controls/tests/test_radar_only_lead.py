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
