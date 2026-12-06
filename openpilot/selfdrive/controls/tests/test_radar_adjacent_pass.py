"""get_adjacent_leads / get_adjacent_lead: one pass over the tracks must pick the same leads as adjacent_side() per track."""
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(ROOT.parent / "opendbc_repo"))

import numpy as np  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from openpilot.cereal import log  # noqa: E402
from openpilot.selfdrive.controls.lib.bogpilot_radar import (  # noqa: E402
  BogPilotRadar, adjacent_side, get_adjacent_lead, get_adjacent_leads, live_tracks,
)


class Track:
  def __init__(self, tid, d, y, v=20.0):
    self.identifier, self.dRel, self.yRel, self.vLeadK = tid, float(d), float(y), float(v)
    self.vRel = 0.0

  def get_RadarState(self, model_prob=0.0):
    return {"dRel": self.dRel, "yRel": self.yRel, "vLeadK": self.vLeadK, "radarTrackId": self.identifier, "present": True}


def reference(tracks, model, left, exclude=()):
  """The per-track version this replaced, built on adjacent_side()."""
  side = 0 if left else 1
  candidates = [t for t in tracks.values() if adjacent_side(t, model, exclude)[side]]
  if not candidates:
    return {"status": False}
  closest = min(candidates, key=lambda t: t.dRel)
  lead = dict(closest.get_RadarState())
  lead.pop("present", None)
  lead["status"] = True
  return lead


def model_from(rng, n_lines=4, n_pts=33, flat=False):
  m = log.ModelDataV2.new_message()
  xs = sorted(rng.uniform(0, 150) for _ in range(n_pts))
  m.position.x = xs
  m.init("laneLines", n_lines)
  base = [-5.4, -1.8, 1.8, 5.4]
  for i in range(n_lines):
    m.laneLines[i].x = xs
    b = base[i] if i < 4 else 0.0
    m.laneLines[i].y = [b if flat else b + rng.uniform(-0.6, 0.6) + 0.004 * x * rng.uniform(-1, 1) for x in xs]
  return m


def random_tracks(rng, n):
  tracks = {}
  for i in range(n):
    d = rng.choice([rng.uniform(0, 160), float(rng.randint(5, 120))])   # whole metres produce equal dRel (ties)
    tracks[rng.randint(0, 255) if rng.random() < .3 else i] = Track(i, d, rng.uniform(-7, 7), rng.choice([0.0, 0.5, 1.0, 8.0, 25.0]))
  return tracks


class TestAdjacentPass(unittest.TestCase):
  def test_fuzz_identical_to_per_track_version(self):
    rng = random.Random(1234)
    n = 0
    for case in range(4000):
      model = model_from(rng, flat=case % 5 == 0)
      tracks = random_tracks(rng, rng.choice([0, 1, 2, 5, 12, 40, 80]))
      exclude = {t.identifier for t in list(tracks.values())[:rng.randint(0, 2)]} | ({-1} if rng.random() < .5 else set())
      new_l, new_r = get_adjacent_leads(tracks, model, exclude)
      self.assertEqual(new_l, reference(tracks, model, True, exclude))
      self.assertEqual(new_r, reference(tracks, model, False, exclude))
      self.assertEqual(get_adjacent_lead(tracks, model, True, exclude), new_l)
      self.assertEqual(get_adjacent_lead(tracks, model, False, exclude), new_r)
      n += 1
    self.assertEqual(n, 4000)

  def test_interp_array_equals_scalar_bitwise(self):
    rng = np.random.default_rng(7)
    for _ in range(300):
      xp = np.sort(rng.uniform(0, 150, 33))
      fp = rng.uniform(-6, 6, 33)
      for count in (1, 3, 20, 33, 34, 90):
        d = rng.uniform(-5, 170, count)
        d[: count // 3] = np.round(d[: count // 3])
        arr = np.interp(d, xp, fp)
        one = np.array([float(np.interp(float(v), xp, fp)) for v in d])
        self.assertTrue(np.array_equal(arr.view(np.uint64), one.view(np.uint64)))

  def test_short_models_and_no_tracks(self):
    rng = random.Random(5)
    tracks = random_tracks(rng, 6)
    for lines in (0, 1, 3):
      self.assertEqual(get_adjacent_leads(tracks, model_from(rng, n_lines=lines)), ({"status": False}, {"status": False}))
    empty_path = model_from(rng)
    empty_path.position.x = []
    self.assertEqual(get_adjacent_leads(tracks, empty_path), ({"status": False}, {"status": False}))
    self.assertEqual(get_adjacent_leads({}, model_from(rng)), ({"status": False}, {"status": False}))

  def test_nan_and_empty_line(self):
    rng = random.Random(9)
    model = model_from(rng)
    tracks = {1: Track(1, 30.0, float("nan")), 2: Track(2, float("nan"), 3.0), 3: Track(3, 40.0, 3.5), 4: Track(4, 55.0, -3.5)}
    for left in (True, False):
      self.assertEqual(get_adjacent_lead(tracks, model, left), reference(tracks, model, left))
    model.laneLines[1].x = []
    model.laneLines[1].y = []
    for left in (True, False):
      self.assertEqual(get_adjacent_lead(tracks, model, left), reference(tracks, model, left))

  def test_tie_keeps_first_track(self):
    model = model_from(random.Random(2), flat=True)
    tracks = {7: Track(7, 40.0, 3.5), 3: Track(3, 40.0, 3.4)}
    self.assertEqual(get_adjacent_leads(tracks, model)[0]["radarTrackId"], 7)
    self.assertEqual(get_adjacent_leads(tracks, model)[0], reference(tracks, model, True))

  def test_update_publishes_same_leads_and_tracks_on_demand(self):
    rng = random.Random(11)
    model = model_from(rng, flat=True)
    tracks = {i: Track(i, 20 + 5 * i, 3.5 if i % 2 else -3.5) for i in range(1, 7)}
    rs = log.RadarState.new_message()
    rs.leadOne.radarTrackId = 2
    rs.leadTwo.radarTrackId = -1
    RD = SimpleNamespace(tracks=tracks, ready=True, radar_state=rs)
    radar = BogPilotRadar(SimpleNamespace(), store=None)
    radar.toggles = SimpleNamespace(adjacent_lead_tracking=True, human_lane_changes=False)
    radar.last_refresh = 0.0
    radar.update(RD, {"modelV2": model}, now=0.5)
    self.assertEqual(radar.lead_left, reference(tracks, model, True, {2}))
    self.assertEqual(radar.lead_right, reference(tracks, model, False, {2}))
    self.assertEqual(radar.tracks, live_tracks(tracks))
    tracks.pop(6)
    self.assertEqual([t["trackId"] for t in radar.tracks], [1, 2, 3, 4, 5])


if __name__ == "__main__":
  unittest.main()
