"""Stopped lead gate: a camera lead only confirms a stationary radar object when the camera sees it stopped or slow
(18 mph or less, or clearly slower than us: under 80% of our speed). A camera car moving at about our speed does not.

Conditions checked (all no stopped lead): ego 41.9 mph with a stationary radar return at 284 ft and a camera car at 39-41 mph;
ego 41.5 mph, 265 ft, camera car 37-40 mph; ego 24.5 mph, 340 -> 229 ft, camera car 26-30 mph. A real stopped
car the camera sees stopped or slow is still caught as before.
"""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
from openpilot.selfdrive.controls.lib.stopped_lead_gate import StoppedLeadGate

DT = 0.05
MPH = 0.44704
FT = 0.3048
PX = [float(x) for x in range(0, 200, 4)]
PY = [0.0] * len(PX)


def track(d, v_ego, tid=7, v=0.2):
  return NS(dRel=d, yRel=0.0, vLead=v, vRel=v - v_ego, identifier=tid)


def drive(v_ego_mph, d_ft, cam_v_mph, frames=30, cam_v_pass=True):
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = v_ego_mph * MPH
  d = d_ft * FT
  fired = []
  for _ in range(frames):
    t = track(d, v_ego)
    cam_d = d + 3.0   # the camera lead lines up by range
    kw = {"cam_v": cam_v_mph * MPH} if cam_v_pass else {}
    r = g.update(v_ego, {t.identifier: t}, 0.6, cam_d, PX, PY, False, float("nan"), float("nan"), 0.0, **kw)
    fired.append(r is not None)
    d -= v_ego * DT
  return any(fired)


@pytest.mark.parametrize("v_ego,d_ft,cam_v", [(41.9, 284, 39.0), (41.9, 284, 41.0), (41.5, 265, 37.0), (41.5, 265, 40.0),
                                              (24.5, 340, 26.0), (24.5, 229, 30.0)],
                         ids=["42mph_284ft_cam39", "42mph_284ft_cam41", "41mph_265ft_cam37", "41mph_265ft_cam40", "24mph_340ft_cam26", "24mph_229ft_cam30"])
def test_moving_camera_lead_does_not_confirm_a_stationary_return(v_ego, d_ft, cam_v):
  assert not drive(v_ego, d_ft, cam_v)


@pytest.mark.parametrize("cam_v", [0.0, 3.0, 10.0, 17.0])
def test_stopped_or_slow_camera_lead_still_confirms(cam_v):
  assert drive(41.5, 265, cam_v)
  assert drive(36.0, 300, cam_v)


def test_threshold_edge():
  # 41.5 mph: the camera limit is 80% of our speed, 33.2 mph
  assert drive(41.5, 265, 33.0)
  assert not drive(41.5, 265, 33.6)
  # 15 mph: the 18 mph floor
  assert drive(15.0, 150, slg.CAM_MAX_V_MS / MPH - 0.1)
  assert not drive(15.0, 150, slg.CAM_MAX_V_MS / MPH + 0.5)


def test_camera_that_misreads_a_stopped_car_as_slower_traffic_still_confirms():
  # the gate's purpose: at 49 mph the camera often reads a stopped car far ahead as a 31 mph car
  assert drive(49.0, 420, 31.0)


def test_no_camera_speed_is_no_confirmation():
  assert not drive(41.5, 265, float("nan"))


def test_direct_callers_without_a_speed_keep_the_old_rule():
  assert drive(41.5, 265, 40.0, cam_v_pass=False)


def test_radard_passes_the_camera_lead_speed():
  from pathlib import Path
  src = (Path(__file__).resolve().parents[4] / "openpilot/selfdrive/controls/radard.py").read_text()
  assert "cam_v=float(cam.v[0]) if len(cam.v) else math.nan" in src


def test_radar_priority_handoff_skips_camera_speed_rejection_on_same_track():
  """When RadarPriority was already tracking a slowing car on trackId, handoff to StoppedLeadGate skips the
  CAM_MOVING_FRAC camera-speed rejection while still requiring range match, in-path offset, persistence and no moving
  radar car explaining the camera lead."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 44.0 * MPH
  d = 430.0 * FT
  # First 10 frames: RadarPriority follows track 851 slowing from 5.5 -> 4.0 mph while camera misreads ~38 mph
  for i in range(10):
    v_l = (5.5 - 0.15 * i) * MPH
    t = track(d, v_ego, tid=851, v=v_l)
    r = g.update(v_ego, {851: t}, 0.4, d - 5.0, PX, PY, True, d, v_l, 0.3, lead_radar=True,
                 cam_v=38.0 * MPH, rp_track_id=851)
    assert r is None  # RadarPriority still owns it (lead_radar=True at same d)
    d -= (v_ego - v_l) * DT
  # Track 851 slows below 4 mph and RadarPriority releases it; radard falls back to camera lead at ~38 mph
  fired = False
  for i in range(15):
    v_l = max(0.0, (3.8 - 0.25 * i) * MPH)
    t = track(d, v_ego, tid=851, v=v_l)
    r = g.update(v_ego, {851: t}, 0.6, d - 4.0, PX, PY, True, d - 4.0, 38.0 * MPH, 0.1, lead_radar=False,
                 cam_v=38.0 * MPH, rp_track_id=-1)
    if r is not None:
      assert r.identifier == 851
      fired = True
      break
    d -= (v_ego - v_l) * DT
  assert fired


def test_radar_priority_handoff_still_requires_camera_range_and_no_moving_explainer():
  """Handoff never fires without camera range match or when another moving radar car explains the camera lead."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 44.0 * MPH
  d = 350.0 * FT
  t = track(d, v_ego, tid=851, v=4.5 * MPH)
  g.update(v_ego, {851: t}, 0.5, d, PX, PY, True, d, 4.5 * MPH, 0.2, lead_radar=True, cam_v=38.0 * MPH, rp_track_id=851)
  # Now track slows to 1 mph, but camera is way off in range -> must NOT fire
  for _ in range(20):
    t = track(d, v_ego, tid=851, v=1.0 * MPH)
    assert g.update(v_ego, {851: t}, 0.6, d * 0.5, PX, PY, False, float("nan"), float("nan"), 0.0,
                    cam_v=38.0 * MPH, rp_track_id=-1) is None
    d -= v_ego * DT
  # With a moving radar car at the same range explaining the camera lead -> must NOT fire
  g2 = StoppedLeadGate(DT, enabled=True)
  d = 350.0 * FT
  t = track(d, v_ego, tid=851, v=4.5 * MPH)
  g2.update(v_ego, {851: t}, 0.5, d, PX, PY, True, d, 4.5 * MPH, 0.2, lead_radar=True, cam_v=38.0 * MPH, rp_track_id=851)
  for _ in range(20):
    t = track(d, v_ego, tid=851, v=1.0 * MPH)
    mover = track(d + 1.0, v_ego, tid=999, v=35.0 * MPH)
    assert g2.update(v_ego, {851: t, 999: mover}, 0.6, d, PX, PY, False, float("nan"), float("nan"), 0.0,
                     cam_v=38.0 * MPH, rp_track_id=-1) is None
    d -= v_ego * DT


def test_radar_priority_handoff_clears_when_track_disappears():
  """Once a handed-off track leaves tracks, a later unrelated track reusing the same id does not inherit handoff."""
  g = StoppedLeadGate(DT, enabled=True)
  v_ego = 41.5 * MPH
  d = 265.0 * FT
  t = track(d, v_ego, tid=7, v=4.5 * MPH)
  g.update(v_ego, {7: t}, 0.5, d, PX, PY, True, d, 4.5 * MPH, 0.2, lead_radar=True, cam_v=39.0 * MPH, rp_track_id=7)
  # Track 7 drops out for one tick
  g.update(v_ego, {}, 0.5, d, PX, PY, False, float("nan"), float("nan"), 0.0, cam_v=39.0 * MPH, rp_track_id=-1)
  # New stationary return reuses id 7 with moving camera car -> must be rejected by CAM_MOVING_FRAC
  for _ in range(25):
    t2 = track(d, v_ego, tid=7, v=0.2)
    assert g.update(v_ego, {7: t2}, 0.6, d + 2.0, PX, PY, False, float("nan"), float("nan"), 0.0,
                    cam_v=39.0 * MPH, rp_track_id=-1) is None
    d -= v_ego * DT
