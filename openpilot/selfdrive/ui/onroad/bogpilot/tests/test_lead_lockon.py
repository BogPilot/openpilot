"""Headless synthetic contract tests; no native renderer/device validation."""
import ast
import math
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bp_lead_lockon", ROOT / "lead_lockon.py")
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def rect(x, y, width, height):
  return NS(x=x, y=y, width=width, height=height)


def actual_box_helper():
  # Exercise the existing port's actual sizing helper without importing raylib.
  tree = ast.parse((ROOT / "redesign.py").read_text())
  func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "lead_lock_box")
  func.returns = None
  namespace = {"clamp": lambda x, lo, hi: max(lo, min(x, hi)), "rect": rect}
  exec(compile(ast.Module(body=[func], type_ignores=[]), "ported_helper", "exec"), namespace)
  return namespace["lead_lock_box"]


class SM(dict):
  pass


class TestLeadLockOn(unittest.TestCase):
  def setUp(self):
    self.now = 100.0
    self.style = NS(lead_lock_box=actual_box_helper(), rect=rect,
                    lead_distance_color=Mock(return_value="color"), paint_lead_lock=Mock())
    self.lock = module.LeadLockOn(clock=lambda: self.now, style=self.style)
    self.lead = NS(present=True, dRel=30., yRel=2., vRel=-3.)
    self.sm = SM(radarState=NS(leadOne=self.lead), carState=NS(vEgo=20.))
    names = ("carState", "modelV2", "radarState", "extrinsicsCalibration", "selfdriveState")
    self.sm.valid = dict.fromkeys(names, True)
    self.sm.alive = dict.fromkeys(names, True)
    self.sm.recv_frame = dict.fromkeys(names, 51)
    self.sm.recv_time = dict.fromkeys(names, self.now)
    self.renderer = NS(_path=NS(raw_points=[[0., 0., 0.], [30., 0., 0.5], [100., 0., 1.]]),
                       _path_offset_z=1.2, _rect=rect(0, 0, 2160, 1080),
                       _car_space_transform=[[0, 1, 0], [0, 0, 1], [1, 0, 0]],
                       _map_to_screen=Mock(return_value=(1080., 650.)))
    self.flags = dict(enabled=True, longitudinal=True)

  def update(self, **kw):
    return self.lock.update(self.renderer, self.sm, 50, **dict(self.flags, **kw))

  def box(self, cx, cy, d, bottom=1080.):
    """The expected main box: the stock projection point, unclamped left/right/top, rest line at `bottom`."""
    return self.style.lead_lock_box(cx, cy, d, 1.0e6, bottom, -1.0e6)

  def test_real_lead_geometry_and_canonical_box(self):
    target = self.update()
    self.assertIsNotNone(target)
    self.renderer._map_to_screen.assert_called_once_with(30., -2., 1.7)
    self.assertEqual(target.box, self.box(1080., 650., 30.))
    self.assertEqual((target.d_rel, target.v_rel, target.v_ego), (30, -3, 20))

  def test_engagement_is_not_a_gate(self):
    for engaged in (True, False):
      with self.subTest(engaged=engaged):
        target = self.update(engaged=engaged)
        self.assertIsNotNone(target)
        self.assertEqual((target.d_rel, target.v_rel), (30, -3))
    self.assertIsNotNone(self.lock.update(self.renderer, self.sm, 50, enabled=True, longitudinal=True))

  def test_disengaged_still_fails_closed_without_a_real_lead(self):
    self.sm["radarState"].leadOne.present = False
    self.assertIsNone(self.update(engaged=False))
    self.setUp()
    self.sm.valid["radarState"] = False
    self.assertIsNone(self.update(engaged=False))
    self.setUp()
    self.sm.recv_time["radarState"] = self.now - 0.6      # age is not a stock condition: still drawn
    self.assertIsNotNone(self.update(engaged=False))
    self.setUp()
    self.renderer._map_to_screen.return_value = None      # the stock projection rejects the point: no chevron
    self.assertIsNone(self.update(engaged=False))

  def test_hide_lead_marker(self):
    self.assertIsNotNone(self.update())
    self.assertIsNone(self.update(hide_marker=True))

  def test_composer_slot_claim_is_validated(self):
    layer = module.make_layer()
    layer.lock = self.lock
    frame = NS(model_renderer=self.renderer, sm=self.sm, started_frame=50, redesign=True,
               engaged=True, longitudinal=True, hide_lead_marker=False, full_alert=False, mici=False, keepouts=[])
    self.assertTrue(layer.enabled(frame))
    frame.keepouts = [self.lock.target.box]
    self.assertTrue(layer.enabled(frame))           # a reserved rect never hides the box (it is layered under the HUD)
    frame.keepouts = []
    frame.full_alert = True
    self.assertTrue(layer.enabled(frame))           # drawn under a full-screen alert (the alert paints on top)
    frame.full_alert = False
    frame.engaged = False
    self.assertTrue(layer.enabled(frame))           # disengaged: still drawn
    frame.engaged = True
    frame.keepouts = [self.lock.target.box]         # an alert rect over the box ...
    frame.lead_keepouts = []                        # ... is not a box keepout
    self.assertTrue(layer.enabled(frame))
    frame.lead_keepouts = [self.lock.target.box]    # the HUD / DM / pill: layered, never hidden
    self.assertTrue(layer.enabled(frame))
    del frame.lead_keepouts
    frame.keepouts = []
    frame.hide_lead_marker = True
    self.assertFalse(layer.enabled(frame))
    frame.hide_lead_marker = False
    self.assertTrue(layer.enabled(frame))
    layer.reset()
    self.assertIsNone(self.lock.target)
    del frame.model_renderer
    self.assertFalse(layer.enabled(frame))
    self.assertIsNone(module.make_layer(mici=True))

  def test_gates_clear_previous_target(self):
    for flag in self.flags:
      with self.subTest(flag=flag):
        self.assertIsNotNone(self.update())
        self.assertIsNone(self.update(**{flag: False}))
        self.assertIsNone(self.lock.target)
    self.lead.present = False
    self.assertIsNone(self.update())

  def test_main_box_follows_the_stock_chevron_condition_only(self):
    # Stock model_renderer: radarState.valid, a model and a calibration received this drive. Nothing else gates the box.
    for service in ("carState", "selfdriveState"):                        # not stock conditions: any state still draws
      for field, bad in (("valid", False), ("alive", False), ("recv_frame", 0), ("recv_time", 0.),
                         ("recv_time", 101.), ("recv_time", float("nan"))):
        with self.subTest(service=service, field=field):
          getattr(self.sm, field)[service] = bad
          self.assertIsNotNone(self.update())
          self.setUp()
    for service in ("modelV2", "extrinsicsCalibration"):                  # only "received this drive" counts
      for field, bad in (("valid", False), ("alive", False), ("recv_time", 0.), ("recv_time", 101.),
                         ("recv_time", float("nan")), ("recv_frame", 50)):    # == started frame is this drive
        with self.subTest(service=service, field=field):
          getattr(self.sm, field)[service] = bad
          self.assertIsNotNone(self.update())
          self.setUp()
      with self.subTest(service=service, field="previous drive"):
        self.sm.recv_frame[service] = 49
        self.assertIsNone(self.update())
        self.setUp()
    for field, bad, drawn in (("valid", False, False), ("alive", False, True), ("recv_frame", 0, True),
                              ("recv_time", 0., True), ("recv_time", float("nan"), True)):
      with self.subTest(service="radarState", field=field):
        getattr(self.sm, field)["radarState"] = bad
        self.assertEqual(self.update() is not None, drawn)
        self.setUp()
    self.assertIsNone(self.lock.update(self.renderer, self.sm, 60, **self.flags))   # nothing received this drive

  def test_lead_switch_replaces_without_latching(self):
    old = self.update()
    self.sm["radarState"].leadOne = NS(present=True, dRel=60., yRel=-3., vRel=0.)
    new = self.update()
    self.assertNotEqual(old.d_rel, new.d_rel)
    self.assertIsNone(self.lock.paint(self.renderer, old))
    self.sm["radarState"].leadOne.present = False
    self.assertIsNone(self.update())
    self.assertIsNone(self.lock.paint(self.renderer, new))

  def test_nonfinite_and_invalid_leads(self):
    for field in ("dRel", "yRel"):
      original = getattr(self.lead, field)
      for value in (float("nan"), float("inf"), -float("inf")):
        setattr(self.lead, field, value)
        self.assertIsNone(self.update())
      setattr(self.lead, field, original)
    for value in (float("nan"), float("inf"), -float("inf")):             # relative speed only colours: never a gate
      self.lead.vRel = value
      self.assertIsNotNone(self.update())
      self.assertEqual(self.lock.target.v_rel, 0.0)
    self.lead.vRel = -3.
    for d in (-1, 0):
      self.lead.dRel = d
      self.assertIsNone(self.update())

  def test_stopped_car_flat_path_still_gets_a_box(self):
    # Stopped: the model path does not advance, every point is at the car. The box uses the last point's height.
    self.renderer._path.raw_points = [[0., 0., 0.2]] * 33
    self.lead.dRel = 6.
    target = self.update()
    self.assertIsNotNone(target)
    self.renderer._map_to_screen.assert_called_once_with(6., -2., 0.2 + 1.2)
    self.assertEqual(target.box, self.box(1080., 650., 6.))

  def test_creeping_short_path_lead_beyond_path_end(self):
    # Creeping at about 3 mph: the path ends near 4.3 m (14 ft) and the car is 15 m (50 ft) ahead.
    self.renderer._path.raw_points = [[0., 0., 0.], [1.5, 0., 0.1], [3., 0., 0.2], [4.3, 0., 0.3]]
    self.lead.dRel = 15.
    self.assertIsNotNone(self.update())
    self.renderer._map_to_screen.assert_called_once_with(15., -2., 0.3 + 1.2)
    # A lead beyond the end of a long path (the old 100 m limit) is drawn too.
    self.setUp()
    self.lead.dRel = 101.
    self.assertIsNotNone(self.update())
    self.renderer._map_to_screen.assert_called_once_with(101., -2., 1. + 1.2)

  def test_degenerate_path_follows_stock(self):
    # Stock builds no leads without a model path, and a non-finite road height never projects.
    self.renderer._path.raw_points = []
    self.assertIsNone(self.update())
    self.renderer._map_to_screen.assert_not_called()
    self.setUp()
    self.renderer._path.raw_points = [[0, 0, float("nan")]]
    self.assertIsNone(self.update())
    # A single point is the road height for any distance.
    self.setUp()
    self.renderer._path.raw_points = [[0, 0, 0]]
    self.assertIsNotNone(self.update())
    self.renderer._map_to_screen.assert_called_once_with(30., -2., 1.2)
    # A path that is not increasing uses the last point at or before the lead, as stock does.
    self.setUp()
    self.renderer._path.raw_points = [[0., 0., 0.1], [40., 0., 9.], [10., 0., 0.4], [5., 0., 0.7]]
    self.assertIsNotNone(self.update())
    self.renderer._map_to_screen.assert_called_once_with(30., -2., 0.7 + 1.2)
    # Every point beyond the lead: the first point.
    self.setUp()
    self.renderer._path.raw_points = [[50., 0., 0.5], [60., 0., 0.9]]
    self.assertIsNotNone(self.update())
    self.renderer._map_to_screen.assert_called_once_with(30., -2., 0.5 + 1.2)

  def test_stock_projection_failure_and_bad_height_hide(self):
    # Exactly the stock cases with no chevron: the projection rejects the point (outside its clip region), or no height.
    self.renderer._map_to_screen.return_value = None
    self.assertIsNone(self.update())
    self.setUp()
    self.renderer._path_offset_z = float("nan")
    self.assertIsNone(self.update())

  def test_stopped_vego_ringing_around_zero_draws_every_frame(self):
    # The filtered vEgo rings +/-0.01 m/s about zero at standstill; the box must not follow it.
    self.lead.dRel = 5.8                       # about 19 ft
    for i in range(60):
      self.sm["carState"].vEgo = 0.01 if (i // 6) % 2 == 0 else -0.01
      target = self.update()
      self.assertIsNotNone(target, i)
      self.assertGreaterEqual(target.v_ego, 0.0)
      self.assertEqual(math.copysign(1.0, target.v_ego), 1.0)       # never "-0"
    for v in (float("nan"), float("inf"), -float("inf"), -5.0):
      self.sm["carState"].vEgo = v
      self.assertIsNotNone(self.update())
      self.assertTrue(math.isfinite(self.lock.target.v_ego) and self.lock.target.v_ego >= 0)

  def test_stale_or_missing_car_and_model_feeds_still_draw_main_box(self):
    self.now += 30.
    self.sm["carState"] = NS()                 # no usable speed at all
    for service in ("carState", "modelV2", "selfdriveState", "extrinsicsCalibration"):
      self.sm.recv_time[service] = 0.
      self.sm.alive[service] = False
    self.sm.valid["carState"] = self.sm.valid["selfdriveState"] = False
    target = self.update()
    self.assertIsNotNone(target)
    self.assertEqual(target.v_ego, 0.0)

  def test_very_close_lead_with_road_contact_below_screen_draws(self):
    # About 19 ft ahead, the road contact point is below the picture but inside stock's 500 px clip region: drawn,
    # resting on the bottom edge (lifted so the outline stays whole).
    for cy in (1075., 1080., 1200., 1500.):
      with self.subTest(cy=cy):
        self.renderer._map_to_screen.return_value = (1080., cy)
        self.lead.dRel = 5.8
        target = self.update()
        self.assertIsNotNone(target)
        self.assertEqual(target.box.y + target.box.height, 1080. - 8)
        self.assertEqual(target.box, self.box(1080., cy, 5.8))
    # Beyond that region stock draws no chevron, and neither does the box.
    self.renderer._map_to_screen.return_value = None
    self.assertIsNone(self.update())

  def test_box_near_or_past_the_left_right_top_edges_is_drawn_unclamped(self):
    for point in ((-1, 650), (2161, 650), (1080, -1), (1080, 20), (0, 650), (2160, 650), (-400., 650.), (2500., 650.),
                  (1080., -300.)):
      with self.subTest(point=point):
        self.renderer._map_to_screen.return_value = point
        target = self.update()
        self.assertIsNotNone(target)
        self.assertEqual(target.box, self.box(point[0], point[1], 30.))   # true position, never moved onto the edge
    for point in ((float("nan"), 650), (1080, float("inf")), None):
      self.renderer._map_to_screen.return_value = point
      self.assertIsNone(self.update(), point)

  def test_keepout_overlap_layers_instead_of_hiding(self):
    target = self.update()
    rl = NS(begin_scissor_mode=Mock(), end_scissor_mode=Mock())
    with patch.dict(sys.modules, raylib_nb=rl):
      for _ in range(2):
        self.assertEqual(self.lock.paint(self.renderer, target, keepouts=[target.box]), target.box)
      self.assertEqual(self.style.paint_lead_lock.call_count, 2)

  def test_composer_keeps_and_paints_a_box_resting_on_the_bottom_edge(self):
    self.renderer._map_to_screen.return_value = (1080., 1200.)
    self.lead.dRel = 5.8
    self.assertIsNotNone(self.update())
    layer = module.make_layer()
    layer.lock = self.lock
    frame = NS(model_renderer=self.renderer, sm=self.sm, started_frame=50, redesign=True,
               engaged=True, longitudinal=True, hide_lead_marker=False, full_alert=False, mici=False, keepouts=[])
    self.assertTrue(layer.enabled(frame))
    rl = NS(begin_scissor_mode=Mock(), end_scissor_mode=Mock())
    with patch.dict(sys.modules, raylib_nb=rl):
      self.assertEqual(layer.draw(frame), self.lock.target.box)
    self.style.paint_lead_lock.assert_called_once()

  def test_primary_box_lift_keeps_outline_inside_and_adjacent_unclamped(self):
    self.style.LEAD_BOTTOM_LIFT = 12.0
    self.renderer._map_to_screen.return_value = (1080., 1200.)
    self.lead.dRel = 3.
    target = self.update()
    self.assertEqual(target.box.y + target.box.height, 1080. - 12 - 8)
    self.assertEqual(target.box, self.box(1080., 1200., 3., 1080. - 12))
    # side boxes are not lifted or clamped at all: they are cut by the picture like everything else
    box = self.lock._project_side_box(self.renderer, 3., 0., 3., False)
    self.assertEqual(box, self.style.lead_lock_box(1080., 1200., 3., 1.0e6, 1.0e6, -1.0e6))

  def test_c3x_and_c4_resize_coordinate_offsets(self):
    self.assertIsNotNone(self.update())
    old = self.lock.target
    self.renderer._rect.width = 1920
    self.assertIsNone(self.lock.paint(self.renderer, old))
    self.renderer._rect = rect(120, 50, 1920, 1080)
    self.renderer._map_to_screen.return_value = (960, 600)
    target = self.update(local=True)
    expected = self.box(1080, 650, 30, 1130)
    self.assertEqual(target.box, expected)
    self.assertIsNotNone(self.update(local=False))
    self.assertNotEqual(self.lock.target.box, expected)

  def test_small_c4_camera_viewport(self):
    self.renderer._rect = rect(15, 10, 536, 240)
    self.renderer._map_to_screen.return_value = (268, 150)
    target = self.update(local=True)
    self.assertIsNotNone(target)
    self.assertTrue(module._inside(target.box, target.view, 24))
    self.assertEqual(target.box, self.box(283, 160, 30, 250))

  def test_draw_scissor_and_no_age_limit(self):
    target = self.update()
    rl = NS(begin_scissor_mode=Mock(), end_scissor_mode=Mock())
    with patch.dict(sys.modules, raylib_nb=rl):
      self.assertEqual(self.lock.paint(self.renderer, target), target.box)
      self.style.paint_lead_lock.assert_called_once_with(target.box, "", "color", target.view)
      rl.begin_scissor_mode.assert_called_once_with(0, 0, 2160, 1080)
      rl.end_scissor_mode.assert_called_once()
      self.now += .51                        # drawn for as long as the frame's own update says there is a lead
      self.assertEqual(self.lock.paint(self.renderer, target), target.box)

  def test_scissor_restored_if_painter_fails(self):
    target = self.update()
    rl = NS(begin_scissor_mode=Mock(), end_scissor_mode=Mock())
    self.style.paint_lead_lock.side_effect = RuntimeError("synthetic")
    with patch.dict(sys.modules, raylib_nb=rl), self.assertRaises(RuntimeError):
      self.lock.paint(self.renderer, target)
    rl.end_scissor_mode.assert_called_once()


if __name__ == "__main__":
  unittest.main()
