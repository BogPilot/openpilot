"""Adjacent radar lead boxes, distance colour boundaries, stock 0.11.2 DM, BSM UI wiring.

Current-schema synthetic message stand-ins only (labelled); no device, no recorded data. Native renders and the real
replay are separate VM evidence."""
import hashlib
import math
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from openpilot.selfdrive.ui.onroad.bogpilot.tests.test_release_adapters import ROOT, adapter_namespace, load

UI = ROOT.parents[1]                       # openpilot/selfdrive/ui
REPO = ROOT.parents[4]                     # tree root (openpilot/ package parent)

# pristine stock openpilot 1.0 (both driver monitors changed from 0.11.2); BogPilot
# still wraps it and never edits it
STOCK_SHA256 = {
  "onroad/driver_state.py": "dd3439e063f53e3e5c043ec11de2224192e89b6129faa6e2ded6af998b4de207",
  "mici/onroad/driver_state.py": "0fa6731f1f92c6726bf42ba6017d63151fb856f1aaa15eb8a8da6acd0b962f2b",
}
STOCK_FACE_PNG = "63a9d5027779d9f1e82da718628933eb31e5072097337c42b09bf368b642ecb7"


class R:
  """Style stub recording paints. Boxes: lead_lock_box(cx, cy, d, ...) -> 40x40 at the contact point."""
  ADJ_SPEED_MIN = 5

  def __init__(self):
    self.locks, self.speeds, self.order, self.locks_full = [], [], [], []

  def rect(self, x, y, w, h):
    return SimpleNamespace(x=x, y=y, width=w, height=h)

  def lead_lock_box(self, cx, cy, d, max_x, max_y, min_x=0.0):
    self.last_size_d = d
    return self.rect(cx - 20, cy - 40, 40, 40)

  def lead_distance_color(self, d, adjacent, v):
    return ("adj" if adjacent else "main", d, v)

  def paint_lead_lock(self, box, dist, color, view):
    self.locks.append((round(box.x), color))
    self.locks_full.append((box, color))
    self.order.append("lock:" + color[0])

  def paint_adjacent_speed(self, box, speed, color, keepout, rhd, view):
    self.speeds.append((speed, rhd, len(keepout)))
    self.order.append("speed:" + speed)


class FakeRenderer:
  """Pinhole-like stand-in for the stock calibrated projection: x = 1000 + 20*y_car, y = 900 - 4*d."""
  def __init__(self):
    self._rect = SimpleNamespace(x=0.0, y=0.0, width=2160.0, height=1080.0)
    xs = np.arange(0.0, 150.0, 5.0)
    self._path = SimpleNamespace(raw_points=np.column_stack((xs, xs * 0, xs * 0)))
    self._path_offset_z = 1.22
    self._car_space_transform = np.eye(3)

  def _map_to_screen(self, x, y, z):
    return 1000.0 + 20.0 * y, 900.0 - 4.0 * x


def lead(**kw):
  d = dict(status=True, dRel=40.0, yRel=0.0, vLead=30.0, vRel=0.0, present=True, radar=True)
  d.update(kw)
  return SimpleNamespace(**d)


class SM(dict):
  def __init__(self, now, frame=11):
    super().__init__()
    self.valid, self.alive, self.recv_frame, self.recv_time = {}, {}, {}, {}
    for n in ("radarState", "modelV2", "carState", "selfdriveState", "extrinsicsCalibration", "bogpilotRadarState"):
      self.valid[n] = self.alive[n] = True
      self.recv_frame[n], self.recv_time[n] = frame, now
    self["radarState"] = SimpleNamespace(leadOne=lead(dRel=50.0, yRel=0.0), leadTwo=lead(present=False))
    self["carState"] = SimpleNamespace(vEgo=27.0, leftBlindspot=False, rightBlindspot=False)
    self["bogpilotRadarState"] = SimpleNamespace(leadLeft=lead(dRel=30.0, yRel=3.6, vLead=31.2928),
                                                  leadRight=lead(status=False))


FAKE_RL = SimpleNamespace(begin_scissor_mode=lambda *a: None, end_scissor_mode=lambda: None)


class TestAdjacentLeads(unittest.TestCase):
  def setUp(self):
    p = patch.dict(sys.modules, {"raylib_nb": FAKE_RL})   # painter calls only; no GL context in unit tests
    p.start()
    self.addCleanup(p.stop)
    self.mod = load("lead_lockon")
    self.now = 100.0
    self.style = R()
    self.lock = self.mod.LeadLockOn(clock=lambda: self.now, style=self.style)
    self.sm = SM(self.now)
    self.r = FakeRenderer()

  def update(self, **kw):
    args = dict(enabled=True, engaged=True, longitudinal=True, adjacent=True, metric=False)
    args.update(kw)
    return self.lock.update(self.r, self.sm, 10, **args)

  def test_left_only_absolute_speed_mph_and_kph(self):
    self.update()
    self.assertEqual([(a.side, a.speed) for a in self.lock.adjacent], [(0, "70")])   # 31.2928 m/s = 70 mph
    self.update(metric=True)
    self.assertEqual(self.lock.adjacent[0].speed, "113")                             # 112.65 km/h, qRound
    self.assertEqual(self.lock.adjacent[0].v_lead, 31.2928)                          # absolute, never ego/relative

  def test_box_sized_by_drel_plus_abs_yrel_projected_at_minus_y(self):
    self.sm["radarState"].leadOne.present = False        # so the last projection is the adjacent one
    self.update()
    a = self.lock.adjacent[0]
    self.assertAlmostEqual(self.style.last_size_d, 30.0 + 3.6)                       # earlier-build d_rel + |yRel|
    self.assertAlmostEqual(a.box.x + 20, 1000.0 + 20.0 * -3.6)                       # car-left lead -> screen left

  def test_both_sides_independent(self):
    self.sm["bogpilotRadarState"].leadRight = lead(dRel=25.0, yRel=-3.4, vLead=20.0)
    self.update()
    self.assertEqual(sorted(a.side for a in self.lock.adjacent), [0, 1])
    self.sm["bogpilotRadarState"].leadLeft.status = False
    self.update()
    self.assertEqual([a.side for a in self.lock.adjacent], [1])

  def test_below_min_speed_box_without_number(self):
    self.sm["bogpilotRadarState"].leadLeft.vLead = 2.0     # 4.5 mph -> 4 < ADJ_SPEED_MIN
    self.update()
    self.assertEqual(self.lock.adjacent[0].speed, "")

  def test_fail_closed_missing_stale_invalid_previous_drive_nonfinite(self):
    for mutate in (lambda: self.sm.valid.__setitem__("bogpilotRadarState", False),
                   lambda: self.sm.alive.__setitem__("bogpilotRadarState", False),
                   lambda: self.sm.recv_frame.__setitem__("bogpilotRadarState", 10),
                   lambda: self.sm.recv_time.__setitem__("bogpilotRadarState", self.now - 0.6),
                   lambda: setattr(self.sm["bogpilotRadarState"].leadLeft, "dRel", float("nan")),
                   lambda: setattr(self.sm["bogpilotRadarState"].leadLeft, "vLead", float("inf")),
                   lambda: setattr(self.sm["bogpilotRadarState"].leadLeft, "dRel", 0.0),
                   lambda: self.sm.pop("bogpilotRadarState")):
      self.setUp()
      mutate()
      self.update()
      self.assertEqual(self.lock.adjacent, [])

  def test_gates(self):
    self.update(adjacent=False)
    self.assertEqual(self.lock.adjacent, [])
    for kw in ({"longitudinal": False}, {"enabled": False}, {"hide_marker": True}):
      self.update(**kw)
      self.assertEqual(self.lock.adjacent, [], kw)
    self.update(engaged=False)                                  # engagement is not a condition
    self.assertEqual([a.side for a in self.lock.adjacent], [0])

  def test_paint_colour_rhd_and_never_suppressed_by_primary_or_keepouts(self):
    self.update()
    sides = self.lock.paint_adjacent(self.r, keepouts=[], label_keepouts=[1, 2], rhd=True, v_ego=27.0)
    self.assertEqual(sides, [0])
    self.assertEqual(self.style.locks[-1][1], ("adj", 30.0, 27.0))                    # leadDistanceColor(dRel, adjacent)
    self.assertEqual(self.style.speeds[-1], ("70", True, 2))
    a = self.lock.adjacent[0]
    self.assertEqual(self.lock.paint_adjacent(self.r, primary=a.box), [0])            # drawn under the leadOne box
    self.assertEqual(self.lock.paint_adjacent(self.r, keepouts=[a.box]), [0])        # drawn under a reserved rect

  def test_layer_draws_adjacent_without_primary_and_returns_none(self):
    self.sm["radarState"].leadOne.present = False
    layer = self.mod.LeadLockOnLayer()
    layer.lock = self.lock
    frame = SimpleNamespace(full_alert=False, mici=False, model_renderer=self.r, sm=self.sm, started_frame=10,
                            redesign=True, engaged=True, longitudinal=True, hide_lead_marker=False, adjacent_leads=True,
                            is_metric=False, keepouts=[], label_keepouts=[], rhd=False)
    self.assertTrue(layer.enabled(frame))
    self.assertIsNone(layer.draw(frame))                # composer then flushes any stock leadOne chevron
    self.assertEqual(self.lock.adjacent_painted, [0])
    frame.engaged = False                               # disengaged and under a full-screen alert: still drawn
    frame.full_alert = True
    self.assertTrue(layer.enabled(frame))
    self.assertIsNone(layer.draw(frame))
    self.assertEqual(self.lock.adjacent_painted, [0])
    frame.adjacent_leads = False
    self.assertFalse(layer.enabled(frame))


class TestSideBoxesAreAnUnderLayer(unittest.TestCase):
  """Side boxes: gated on bogpilotRadarState freshness and their own finite data only, cut by the screen edge like the
  picture, and always painted first so every other element draws over them."""
  def setUp(self):
    p = patch.dict(sys.modules, {"raylib_nb": FAKE_RL})
    p.start()
    self.addCleanup(p.stop)
    self.mod = load("lead_lockon")
    self.now = 100.0
    self.style = R()
    self.lock = self.mod.LeadLockOn(clock=lambda: self.now, style=self.style)
    self.sm = SM(self.now)
    self.r = FakeRenderer()

  def update(self, **kw):
    args = dict(enabled=True, engaged=True, longitudinal=True, adjacent=True, metric=False)
    args.update(kw)
    return self.lock.update(self.r, self.sm, 10, **args)

  def frame(self, **kw):
    f = SimpleNamespace(full_alert=False, mici=False, model_renderer=self.r, sm=self.sm, started_frame=10,
                        redesign=True, engaged=True, longitudinal=True, hide_lead_marker=False, adjacent_leads=True,
                        is_metric=False, keepouts=[], label_keepouts=[], rhd=False)
    f.__dict__.update(kw)
    return f

  def test_stale_invalid_or_missing_model_car_and_selfdrive_data_never_hides_a_fresh_side_radar(self):
    self.now += 30.0
    self.sm.recv_time["bogpilotRadarState"] = self.now           # only the side radar is current
    for n in ("radarState", "modelV2", "carState", "selfdriveState", "extrinsicsCalibration"):
      self.sm.valid[n] = self.sm.alive[n] = False
      self.sm.recv_time[n] = 0.0
      self.sm.recv_frame[n] = 0
    self.sm["carState"] = SimpleNamespace()                       # no speed at all
    self.update()
    self.assertEqual([a.side for a in self.lock.adjacent], [0])
    self.sm.recv_time["bogpilotRadarState"] = self.now - 0.6      # the side radar itself going stale still hides it
    self.update()
    self.assertEqual(self.lock.adjacent, [])

  def test_negative_or_nonfinite_ego_speed_never_hides_a_side_box(self):
    for v in (-0.01, -3.0, float("nan"), float("inf")):
      self.sm["carState"].vEgo = v
      self.update()
      self.assertEqual([a.side for a in self.lock.adjacent], [0], v)

  def test_uses_the_last_model_shape_and_calibration_and_skips_when_none_was_ever_received(self):
    self.sm.valid["modelV2"] = self.sm.valid["extrinsicsCalibration"] = False   # the renderer still holds the last shape
    self.update()
    self.assertEqual([a.side for a in self.lock.adjacent], [0])
    self.r._path.raw_points = np.empty((0, 3))                    # never received
    self.update()
    self.assertEqual(self.lock.adjacent, [])
    self.r = FakeRenderer()
    self.r._map_to_screen = lambda x, y, z: (_ for _ in ()).throw(TypeError("no clip region yet"))
    self.update()
    self.assertEqual(self.lock.adjacent, [])

  def test_box_partly_or_mostly_off_screen_is_drawn_at_its_true_position(self):
    for y_rel, cx in ((60.0, 1000.0 + 20.0 * -60.0), (-60.0, 1000.0 + 20.0 * 60.0)):   # 200 px past the left / right edge
      self.sm["bogpilotRadarState"].leadLeft = lead(dRel=30.0, yRel=y_rel, vLead=31.2928)
      self.update()
      (a,) = self.lock.adjacent
      self.assertAlmostEqual(a.box.x + 20, cx)                    # not moved onto the edge, not dropped
      self.assertEqual(self.lock.paint_adjacent(self.r, rhd=False, v_ego=27.0), [0])
    far = FakeRenderer()
    far._map_to_screen = lambda x, y, z: None                     # outside stock's 500 px region: no box, like the chevron
    self.r = far
    self.update()
    self.assertEqual(self.lock.adjacent, [])

  def test_draws_underneath_an_overlapping_primary_box_or_keepout(self):
    self.sm["bogpilotRadarState"].leadLeft = lead(dRel=50.0, yRel=0.0, vLead=31.2928)   # same spot as the leadOne box
    layer = self.mod.LeadLockOnLayer()
    layer.lock = self.lock
    f = self.frame()
    f.keepouts = [self.r._rect]
    f.lead_keepouts = [self.r._rect]
    f.label_keepouts = [self.r._rect]
    self.assertTrue(layer.enabled(f))
    primary = layer.draw(f)
    self.assertIsNotNone(primary)
    side = self.lock.adjacent[0].box
    self.assertEqual((primary.x, primary.y), (side.x, side.y))     # they do overlap exactly
    self.assertEqual(self.lock.adjacent_painted, [0])
    self.assertEqual([color[0] for _, color in self.style.locks_full], ["adj", "main"])

  def test_draw_order_side_boxes_and_their_speeds_before_the_primary_box(self):
    self.sm["bogpilotRadarState"].leadRight = lead(dRel=25.0, yRel=-3.4, vLead=20.0)
    layer = self.mod.LeadLockOnLayer()
    layer.lock = self.lock
    f = self.frame()
    self.assertTrue(layer.enabled(f))
    layer.draw(f)
    self.assertEqual(self.style.order, ["lock:adj", "speed:70", "lock:adj", "speed:45", "lock:main"])

  def test_primary_gap_does_not_touch_side_boxes_and_the_reverse(self):
    layer = self.mod.LeadLockOnLayer()
    layer.lock = self.lock
    self.sm["radarState"].leadOne.present = False                  # no primary: sides alone keep the layer on
    f = self.frame()
    self.assertTrue(layer.enabled(f))
    self.assertIsNone(layer.draw(f))
    self.assertEqual(self.style.order, ["lock:adj", "speed:70"])
    self.sm["radarState"].leadOne.present = True
    self.sm.recv_time["bogpilotRadarState"] = self.now - 0.6       # no side radar: the primary alone
    self.style.order.clear()
    self.assertTrue(layer.enabled(f))
    self.assertIsNotNone(layer.draw(f))
    self.assertEqual(self.style.order, ["lock:main"])


class TestDistanceColour(unittest.TestCase):
  """redesign.lead_distance_color == daily bogpilot_redesign.cc leadDistanceColor (thresholds 2v/1v/0.5v, 3.58 m/s)."""
  def setUp(self):
    self.R = load("redesign")

  def c(self, d, adj, v):
    x = self.R.lead_distance_color(d, adj, v)
    return (x.r, x.g, x.b, x.a)

  def test_boundaries_primary_and_adjacent(self):
    v = 20.0                                             # FAR 40, MID 20, NEAR 10
    self.assertEqual(self.c(40.0, False, v), (255, 255, 255, 245))
    self.assertEqual(self.c(20.0, False, v), (255, 140, 0, 250))
    self.assertEqual(self.c(10.0, False, v), (240, 40, 40, 255))
    self.assertEqual(self.c(5.0, False, v), (240, 40, 40, 255))
    self.assertEqual(self.c(40.0, True, v), (150, 150, 155, 200))
    self.assertEqual(self.c(20.0, True, v), (190, 130, 80, 210))
    self.assertEqual(self.c(10.0, True, v), (185, 80, 80, 215))

  def test_slow_is_white_and_floors(self):
    self.assertEqual(self.c(1.0, False, 3.5), (255, 255, 255, 245))
    self.assertEqual(self.c(1.0, True, 3.5), (150, 150, 155, 200))
    self.assertEqual(self.c(2.0, False, 3.6), (240, 40, 40, 255))   # NEAR floor 2 m, MID floor 5 m


class TestStockDriverMonitor(unittest.TestCase):
  def test_stock_renderer_and_asset_byte_identical_to_pristine_stock(self):
    for rel, digest in STOCK_SHA256.items():
      self.assertEqual(hashlib.sha256((UI / rel).read_bytes()).hexdigest(), digest, rel)
    face = REPO / "openpilot/selfdrive/assets/icons/driver_face.png"
    if face.exists():
      self.assertEqual(hashlib.sha256(face.read_bytes()).hexdigest(), STOCK_FACE_PNG)

  def test_composer_never_loads_relocation(self):
    src = (ROOT / "hud_compose.py").read_text()
    self.assertNotIn('("driver_monitor", BP + "driver_monitor")', src)
    self.assertIn("self.dm.render(rect)", src)


class TestBsm(unittest.TestCase):
  def setUp(self):
    self.m = load("bsm_state")
    self.now = 50.0
    self.sm = SM(self.now)

  def test_sides_independent_both_off(self):
    cs = self.sm["carState"]
    for l, r in ((True, False), (False, True), (True, True), (False, False)):
      cs.leftBlindspot, cs.rightBlindspot = l, r
      self.assertEqual(self.m.blindspots(self.sm, 10, self.now), (l, r))

  def test_stale_missing_invalid_previous_drive(self):
    self.sm["carState"].leftBlindspot = True
    for mutate in (lambda: self.sm.recv_time.__setitem__("carState", self.now - 0.51),
                   lambda: self.sm.valid.__setitem__("carState", False),
                   lambda: self.sm.recv_frame.__setitem__("carState", 10),
                   lambda: self.sm.pop("carState")):
      self.setUp()
      self.sm["carState"].leftBlindspot = True if "carState" in self.sm else None
      mutate()
      self.assertEqual(self.m.blindspots(self.sm, 10, self.now), (False, False))

  def test_rhd_never_swaps_car_frame_sides(self):
    self.sm["carState"].leftBlindspot = True
    self.sm["driverMonitoringState"] = SimpleNamespace(isRHD=True)
    self.assertEqual(self.m.blindspots(self.sm, 10, self.now), (True, False))

  def test_policy_daily_formula(self):
    class Store:
      def __init__(self, custom, debug=False, boom=False):
        self.custom, self.debug, self.boom = custom, debug, boom
      def tuning_level(self):
        if self.boom:
          raise OSError("x")
        return 3
      def toggle_bool(self, k, level=None):
        return self.custom
      def get_bool(self, k, default=False):
        return self.debug
    P = self.m.BsmPolicy
    CP = SimpleNamespace(carFingerprint="TESLA_AP1_MODELS")
    self.assertFalse(P(Store(True), clock=lambda: 0).enabled(True, None))   # no capability
    self.assertTrue(P(Store(True), clock=lambda: 0).enabled(True, CP))
    self.assertFalse(P(Store(False), clock=lambda: 0).enabled(True, CP))      # CustomUI off hides (daily)
    self.assertFalse(P(Store(True), clock=lambda: 0).enabled(False, CP))      # BlindSpotPath off hides
    self.assertTrue(P(Store(False, debug=True), clock=lambda: 0).enabled(False, CP))
    self.assertTrue(P(Store(True, boom=True), clock=lambda: 0).enabled(True, CP))   # unreadable store: prior behaviour

  def test_model_fill_left_right_both_off_and_stale(self):
    draws = []
    sm, now = self.sm, [self.now]

    class Base:
      def __init__(self):
        self._rect = SimpleNamespace(x=0, y=0, width=2160, height=1080)
        x = np.array([0, 10, 20], dtype=np.float32)
        self._lane_lines = [SimpleNamespace(raw_points=np.column_stack((x, np.full(3, y), x * 0))) for y in (-5.4, -1.8, 1.8, 5.4)]
      def _draw_lane_lines(self):
        pass
      def _get_path_length_idx(self, x, d):
        return len(x) - 1
      def _map_line_to_polygon(self, *a):
        return np.array([[0, 0], [0, 10], [10, 10], [10, 0]], dtype=np.float32)

    class Flames:
      def __init__(self):
        self.trigger = SimpleNamespace(update=lambda *a: None)
      def update_and_paint(self, inputs, lanes):
        self.inputs = inputs
    env = adapter_namespace("bogpilot_model", {
      "ModelRenderer": Base, "MiciModelRenderer": Base, "FlameTracks": Flames, "FlameSideInput": lambda *a: a, "np": np,
      "rl": SimpleNamespace(Color=lambda *a: a), "toggles": SimpleNamespace(get=lambda _: True),
      "ui_state": SimpleNamespace(sm=sm, started_frame=10), "adjacent_leads": self.m.adjacent_leads,
      "blindspots": self.m.blindspots, "BsmPolicy": lambda: SimpleNamespace(enabled=lambda b, cp=None: b),
      "time": SimpleNamespace(monotonic=lambda: now[0]), "draw_polygon": lambda *a: draws.append(a)})
    model = env["BogPilotModelRenderer"]()
    cs = sm["carState"]
    for l, r in ((True, False), (False, True), (True, True), (False, False)):
      cs.leftBlindspot, cs.rightBlindspot = l, r
      model._draw_lane_lines()
      self.assertEqual(model.bp_bsm_shown, (l, r))
      self.assertAlmostEqual(model._flames.ego_v, 27.0)   # own speed goes to the flame trigger for its arm window
    cs.leftBlindspot = True
    now[0] = self.now + 0.6                            # carState now stale
    model._draw_lane_lines()
    self.assertEqual(model.bp_bsm_shown, (False, False))


class TestPolicyAdjacentGate(unittest.TestCase):
  def test_adjacent_gate_is_adjacent_leads_setting_not_hlc(self):
    """UI gate = has_radar and (AdjacentLeadsUI or DebugMode); human_lane_changes (no C3X controller) is ignored."""
    from openpilot.selfdrive.ui.onroad.bogpilot.tests.test_hud_compose import env, Log
    ns = env(SimpleNamespace(CP=None), {}, Log())

    class Store:
      def __init__(self, adj, debug=False):
        self.adj, self.debug = adj, debug
      def tuning_level(self):
        return 3
      def get_bool(self, k, default=None):
        return self.debug if k == "DebugMode" else False
      def toggle_bool(self, k, level=None):
        return self.adj if k == "AdjacentLeadsUI" else False
    for adj, debug, radar, hlc, want in ((True, False, True, False, True), (False, False, True, True, False),
                                         (False, True, True, False, True), (True, False, False, False, False)):
      fake = SimpleNamespace(onroad_toggles=lambda s, cp, r=radar, h=hlc: SimpleNamespace(has_radar=r, human_lane_changes=h,
                                                                                           adjacent_lead_tracking=False))
      with patch.dict(sys.modules, {"openpilot.common.bogpilot_onroad_toggles": fake}):
        v = ns["PolicyToggles"](Store(adj, debug), clock=lambda: 0.0).get()
      self.assertEqual(v["adjacent_leads"], want, (adj, debug, radar, hlc))


class TestUiSubscribes(unittest.TestCase):
  def test_ui_state_subscribes_bogpilot_radar_state(self):
    self.assertIn('"bogpilotRadarState"', (UI / "ui_state.py").read_text())


if __name__ == "__main__":
  unittest.main()
