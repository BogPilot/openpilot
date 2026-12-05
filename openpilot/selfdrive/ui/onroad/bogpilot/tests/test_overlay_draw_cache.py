"""Onroad overlay draw diet: same pixels, fewer GPU batch flushes and no per-frame rebuilds of unchanged shapes."""
from __future__ import annotations
import unittest
from pathlib import Path
from unittest import mock

import pyray as rl

from openpilot.selfdrive.ui.onroad.bogpilot import confidence_ball, redesign, style


class TestFillRibbon(unittest.TestCase):
  PTS = [(0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (0.0, 5.0)]

  def setUp(self):
    style._RIBBON_CACHE.clear()

  def test_solid_ribbon_draws_in_batch_without_shader(self):
    with mock.patch.object(rl, "draw_triangle_strip") as strip, mock.patch.object(rl, "begin_shader_mode") as shader:
      style.fill_ribbon(self.PTS, rl.Color(1, 2, 3, 200))
    self.assertEqual(strip.call_count, 1)
    shader.assert_not_called()

  def test_unchanged_shape_is_triangulated_once(self):
    with mock.patch.object(rl, "draw_triangle_strip"), mock.patch.object(style, "triangulate", wraps=style.triangulate) as tri:
      for _ in range(5):
        style.fill_ribbon(self.PTS, rl.Color(1, 2, 3, 200))
      style.fill_ribbon([(x + 1, y) for x, y in self.PTS], rl.Color(1, 2, 3, 200))
    self.assertEqual(tri.call_count, 2)

  def test_invisible_or_degenerate_draws_nothing(self):
    with mock.patch.object(rl, "draw_triangle_strip") as strip:
      style.fill_ribbon(self.PTS, rl.Color(1, 2, 3, 0))
      style.fill_ribbon(self.PTS[:2], rl.Color(1, 2, 3, 255))
    strip.assert_not_called()

  def test_cache_is_bounded(self):
    with mock.patch.object(rl, "draw_triangle_strip"):
      for i in range(style._RIBBON_CACHE_MAX * 3):
        style.fill_ribbon([(x + i, y) for x, y in self.PTS], rl.Color(1, 2, 3, 255))
    self.assertLessEqual(len(style._RIBBON_CACHE), style._RIBBON_CACHE_MAX)

  def test_arcs_use_it_for_solid_layers_only(self):
    here = Path(style.__file__).parent
    for name in ("steering_arc.py", "c4_arc.py"):
      src = (here / name).read_text()
      self.assertIn("fill_ribbon(", src, name)
      self.assertNotIn("draw_polygon(rect, bg, color=", src, name)


class TestLeadLockFastPath(unittest.TestCase):
  CR = 9.0 + 8.0 / 2
  WIDTHS = (14.0, 11.0, 8.0)

  def _box(self):
    # same geometry paint_lead_lock builds for a 120 x 100 box
    box = rl.Rectangle(400.0, 300.0, 120.0, 100.0)
    centre = redesign.inflate(box, 4.0)
    lw, lh, o = 36.0, 30.0, 16.0
    l, t, r, b = 400.0, 300.0, 520.0, 400.0
    corners = [redesign.rect_lrtb(l - o, t - o, l + lw, t + lh), redesign.rect_lrtb(r - lw, t - o, r + o, t + lh),
               redesign.rect_lrtb(l - o, b - lh, l + lw, b + o), redesign.rect_lrtb(r - lw, b - lh, r + o, b + o)]
    return centre, corners

  def test_needs_a_parent_clip(self):
    centre, corners = self._box()
    self.assertIsNone(redesign._lock_corner_clips(corners, None, centre, self.CR, self.WIDTHS))

  def test_corner_cut_by_the_view_falls_back(self):
    centre, corners = self._box()
    view = rl.Rectangle(0.0, 0.0, 500.0, 1080.0)   # cuts the right-hand corners
    self.assertIsNone(redesign._lock_corner_clips(corners, view, centre, self.CR, self.WIDTHS))

  def test_whole_box_in_view_uses_one_scissor_box(self):
    centre, corners = self._box()
    view = rl.Rectangle(0.0, 0.0, 2160.0, 1080.0)
    fast = redesign._lock_corner_clips(corners, view, centre, self.CR, self.WIDTHS)
    self.assertIsNotNone(fast)
    clips, bbox = fast
    self.assertEqual(bbox, (384, 284, 536, 416))
    self.assertEqual(clips[0], (384, 284, 436, 330))

  def test_clipped_ring_has_no_scissor_or_shader_switch(self):
    centre, corners = self._box()
    clips, _ = redesign._lock_corner_clips(corners, rl.Rectangle(0.0, 0.0, 2160.0, 1080.0), centre, self.CR, self.WIDTHS)
    with mock.patch.object(rl, "draw_ring") as ring, mock.patch.object(rl, "draw_rectangle_rec"), \
         mock.patch.object(rl, "begin_scissor_mode") as sc, mock.patch.object(rl, "begin_shader_mode") as sh:
      redesign._ring_centre_clipped(centre, self.CR, 8.0, rl.Color(255, 255, 255, 255), clips)
    self.assertEqual(ring.call_count, 4)
    sc.assert_not_called()
    sh.assert_not_called()


class TestConfidenceBallRows(unittest.TestCase):
  def test_rows_built_once_per_colour_pair(self):
    confidence_ball._ROWS_CACHE.clear()
    a = confidence_ball._ball_rows((10, 20, 30, 255), (40, 50, 60, 255))
    b = confidence_ball._ball_rows((10, 20, 30, 255), (40, 50, 60, 255))
    self.assertIs(a, b)
    self.assertTrue(all(half > 0 for _, half, _ in a))
    for i in range(confidence_ball._ROWS_CACHE_MAX * 2):
      confidence_ball._ball_rows((i % 256, 0, 0, 255), (0, 0, 0, 255))
    self.assertLessEqual(len(confidence_ball._ROWS_CACHE), confidence_ball._ROWS_CACHE_MAX)


if __name__ == "__main__":
  unittest.main()
