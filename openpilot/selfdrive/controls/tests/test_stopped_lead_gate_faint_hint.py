"""Stopped lead gate Option A: faint camera hint + tight lateral radar agreement for stopped cars around slight bends.

Covers:
  - faint camera hint (>= 0.05) + tightly lateral-matched stopped radar track (with persistence and track age) gives a lead
  - ambiguous multiple stationary radar tracks near the camera hint gives no lead
  - faint camera hint with no matching radar track gives no lead
  - lateral mismatch, moving camera speed, young track, or closer radar lead prevents firing
  - radard passes cam_y into StoppedLeadGate.update
"""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.controls.lib.stopped_lead_gate import StoppedLeadGate

DT = 0.05
MPH = 0.44704
FT = 0.3048
PX = [float(x) for x in range(0, 200, 4)]
PY = [0.0] * len(PX)


def track(d, v_ego, y=0.0, tid=7, v=0.1, cnt=20):
  return NS(dRel=d, yRel=y, vLead=v, vRel=v - v_ego, identifier=tid, cnt=cnt)


def test_faint_hint_plus_matched_stopped_track_gives_lead():
  """Around a slight bend where model path under-curves (path_offset ~2.5 m > PATH_M), a faint camera hint
  (prob=0.07, stopped cam_v) tightly matching the stopped radar track laterally fires after persistence."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0  # ~148 ft
  y_radar = 2.5  # 2.5 m left (outside normal PATH_M=1.0 m since PY=0)
  cam_y = -2.35  # right-positive: |2.5 + (-2.35)| = 0.15 m <= FAINT_LAT_M
  fired = None
  for _ in range(15):
    t = track(d, v_ego, y=y_radar, tid=42, v=0.1, cnt=25)
    r = g.update(v_ego, {42: t}, 0.07, d * 1.15, PX, PY, False, float("nan"), float("nan"), 0.0,
                 cam_v=0.8, cam_y=cam_y)
    if r is not None:
      fired = r
      break
    d -= v_ego * DT
  assert fired is not None
  assert fired.identifier == 42


def test_ambiguous_multiple_stationary_tracks_gives_no_lead():
  """When a second stationary radar track also sits near the faint camera hint, ambiguity reject blocks firing."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0
  y_radar = 2.5
  cam_y = -2.4
  for _ in range(25):
    t1 = track(d, v_ego, y=y_radar, tid=42, v=0.1, cnt=25)
    # Second stationary track within FAINT_AMBIG_LAT_M (2.0 m) laterally and within range window
    t2 = track(d + 5.0, v_ego, y=y_radar + 1.2, tid=43, v=0.0, cnt=25)
    r = g.update(v_ego, {42: t1, 43: t2}, 0.08, d * 1.10, PX, PY, False, float("nan"), float("nan"), 0.0,
                 cam_v=0.5, cam_y=cam_y)
    assert r is None
    d -= v_ego * DT


def test_faint_hint_with_no_track_gives_no_lead():
  """A faint camera hint with no radar track never fires."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0
  for _ in range(25):
    r = g.update(v_ego, {}, 0.08, d, PX, PY, False, float("nan"), float("nan"), 0.0,
                 cam_v=0.5, cam_y=-2.4)
    assert r is None
    d -= v_ego * DT


def test_faint_hint_rejects_lateral_mismatch_moving_camera_and_young_track():
  """Faint path requires tight lateral match, stopped camera speed, and steady track age."""
  v_ego = 25.0 * MPH
  # 1. Lateral mismatch (> FAINT_LAT_M = 0.50 m)
  g1 = StoppedLeadGate(DT, enabled=True)
  d = 45.0
  for _ in range(25):
    t = track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=25)
    assert g1.update(v_ego, {42: t}, 0.08, d, PX, PY, False, float("nan"), float("nan"), 0.0,
                     cam_v=0.5, cam_y=-1.6) is None  # |2.5 - 1.6| = 0.9 m > 0.5 m
    d -= v_ego * DT

  # 2. Moving camera speed (> FAINT_CAM_MAX_V_MS = 4.0 m/s)
  g2 = StoppedLeadGate(DT, enabled=True)
  d = 45.0
  for _ in range(25):
    t = track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=25)
    assert g2.update(v_ego, {42: t}, 0.08, d, PX, PY, False, float("nan"), float("nan"), 0.0,
                     cam_v=6.0, cam_y=-2.4) is None
    d -= v_ego * DT

  # 3. Young track (cnt < FAINT_MIN_TRACK_CNT)
  g3 = StoppedLeadGate(DT, enabled=True)
  d = 45.0
  for _ in range(25):
    t = track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=3)
    assert g3.update(v_ego, {42: t}, 0.08, d, PX, PY, False, float("nan"), float("nan"), 0.0,
                     cam_v=0.5, cam_y=-2.4) is None
    d -= v_ego * DT


def test_faint_hint_respects_lowest_wins_arbitration():
  """Never replaces a closer radar-backed lead."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 25.0 * MPH
  d = 45.0
  for _ in range(25):
    t = track(d, v_ego, y=2.5, tid=42, v=0.1, cnt=25)
    r = g.update(v_ego, {42: t}, 0.08, d, PX, PY, True, d - 10.0, 10.0, 0.2, lead_radar=True,
                 cam_v=0.5, cam_y=-2.4)
    assert r is None
    d -= v_ego * DT


def test_radard_passes_cam_y_to_stopped_lead_gate():
  src = (Path(__file__).resolve().parents[4] / "openpilot/selfdrive/controls/radard.py").read_text()
  assert "cam_y=float(cam.y[0]) if len(cam.y) else math.nan" in src
