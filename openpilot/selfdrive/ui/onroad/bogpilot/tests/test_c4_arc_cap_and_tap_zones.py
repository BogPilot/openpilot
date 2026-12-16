"""comma 4 (mici): the steering arc stays proportionate at high angles, and a tap on the personality / record button is
not taken as a page swipe."""
import unittest
from types import SimpleNamespace as NS

import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.bogpilot import c4_arc as A
from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot import steering_arc as ARC

VIEW = rl.Rectangle(0, 0, C4.VIEW_W, C4.SCREEN_H)


def state(**kw):
  s = ARC.ArcState()
  for k, v in kw.items():
    setattr(s, k, v)
  return s


class TestArcStaysProportionate(unittest.TestCase):
  def test_thickness_bounded_at_every_angle_and_torque(self):
    for angle in range(0, 521, 5):
      for sign in (1, -1):
        g = A.geometry(state(human=True, angle=sign * float(angle), torque=1.0), VIEW)
        self.assertLessEqual(g["thickness"], A.THICKNESS_MAX + 1e-9, angle)
        self.assertGreaterEqual(g["thickness"], A.THICKNESS_MIN - 1e-9, angle)
    for torque in (x / 20 for x in range(-20, 21)):
      g = A.geometry(state(human=False, torque=torque), VIEW)
      self.assertLessEqual(g["thickness"], A.THICKNESS_MAX + 1e-9, torque)

  def test_arc_is_a_small_part_of_the_screen_at_full_lock(self):
    g = A.geometry(state(human=True, angle=ARC.LOCK_DEG, torque=1.0), VIEW)
    x0, y0, x1, y1 = A.band_bbox(g)
    self.assertLessEqual(g["thickness"], 0.15 * C4.SCREEN_H)        # was 56 px = 23% of the height
    self.assertLessEqual(y1 - y0, 0.18 * C4.SCREEN_H)
    self.assertGreater(y0, 0.5 * C4.SCREEN_H)                        # stays in the lower half, clear of the pill and alerts

  def test_growth_ratio_matches_the_3x_arc(self):
    ratio_3x = ARC.THICKNESS_HI / ARC.THICKNESS_LO
    self.assertAlmostEqual(A.THICKNESS_MAX / A.THICKNESS_MIN, ratio_3x, delta=0.05 * ratio_3x)

  def test_still_grows_with_angle(self):
    lo = A.geometry(state(human=True, angle=ARC.HUMAN_GROW_START_DEG, torque=1.0), VIEW)["thickness"]
    mid = A.geometry(state(human=True, angle=250.0, torque=1.0), VIEW)["thickness"]
    hi = A.geometry(state(human=True, angle=ARC.LOCK_DEG, torque=1.0), VIEW)["thickness"]
    self.assertLess(lo, mid)
    self.assertLess(mid, hi)


class TestTapZones(unittest.TestCase):
  def test_zones_run_to_the_screen_edge_and_surround_the_buttons(self):
    p, r = C4.personality_tap_rect(), C4.record_tap_rect()
    self.assertEqual(p[0], 0)
    self.assertEqual(r[2], C4.SCREEN_W)
    for z, vis in ((p, C4.personality_rect()), (r, C4.record_rect())):
      self.assertTrue(z[0] <= vis[0] and z[1] <= vis[1] and z[2] >= vis[2] and z[3] >= vis[3])
      self.assertGreaterEqual(z[2] - z[0], 72)       # well over a 4 mm (48 px) target
      self.assertGreaterEqual(z[3] - z[1], 64)
    self.assertFalse(C4.in_rect(p, *(C4.record_rect()[:2])))
    self.assertEqual(C4.in_tap_zone(2, 236), True)   # the extreme edge pixels still belong to the button

  def test_record_zone_only_when_record_is_on(self):
    self.assertTrue(C4.in_tap_zone(C4.REC_CX, C4.REC_CY, record=True))
    self.assertFalse(C4.in_tap_zone(C4.REC_CX, C4.REC_CY, record=False))
    self.assertFalse(C4.in_tap_zone(268, 120))

  def test_hud_taps_use_the_zones(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
    writes = []
    w = lambda k, v: writes.append(k)
    hud = NS(bp_c4=True, bp_c4_rec=True, _bp_c4_personality=lambda: (None, False))
    for x, y in ((C4.REC_CX, C4.REC_CY), (C4.SCREEN_W - 3, 175), (470, 238)):      # button, edge, below-left corner
      self.assertTrue(H.BogPilotMiciHudRenderer.bp_c4_handle_tap(hud, x, y, write=w), (x, y))
    self.assertEqual(writes, ["ScreenRecorderToggle"] * 3)
    self.assertTrue(H.BogPilotMiciHudRenderer.bp_c4_tap_zone(hud, 3, 238))
    hud.bp_c4 = False
    self.assertFalse(H.BogPilotMiciHudRenderer.bp_c4_tap_zone(hud, 3, 238))


class TestPressInAZoneIsNotASwipe(unittest.TestCase):
  """GuiScrollPanel2 with the drag threshold the main layout installs: a fingertip that lands on a button and shifts is a
  tap; a real swipe that starts on the button still scrolls."""

  def panel(self):
    from openpilot.system.ui.lib.scroll_panel2 import GuiScrollPanel2, MIN_DRAG_PIXELS

    def threshold(pos):
      return C4.TAP_DRAG_PX if C4.in_tap_zone(pos.x, pos.y) else MIN_DRAG_PIXELS
    p = GuiScrollPanel2(horizontal=True)
    p.set_drag_threshold(threshold)
    return p

  def run_gesture(self, panel, start, end, steps=6):
    from openpilot.system.ui.lib.application import MouseEvent, MousePos
    bounds = rl.Rectangle(0, 0, C4.SCREEN_W, C4.SCREEN_H)
    content = 3 * C4.SCREEN_W
    panel.set_offset(-C4.SCREEN_W)     # the onroad page, between home and the empty body page
    def ev(x, y, pressed, down, released, t):
      return MouseEvent(MousePos(x, y), 0, pressed, released, down, t)
    def feed(e):
      panel._handle_mouse_event(e, bounds, C4.SCREEN_W, content)
      panel._previous_mouse_event = e          # what GuiScrollPanel2.update does after each event

    feed(ev(start[0], start[1], True, True, False, 0.0))
    max_state = panel.state
    for i in range(1, steps + 1):
      x = start[0] + (end[0] - start[0]) * i / steps
      y = start[1] + (end[1] - start[1]) * i / steps
      feed(ev(x, y, False, True, False, 0.01 * i))
      if not panel.is_touch_valid():
        max_state = panel.state
    feed(ev(end[0], end[1], False, False, True, 0.01 * (steps + 1)))
    return panel.is_touch_valid() and max_state.name != "MANUAL_SCROLL"

  def test_fingertip_slip_at_the_edge_is_a_tap(self):
    from openpilot.system.ui.lib.scroll_panel2 import ScrollState
    for start, end in (((6, 214), (6 + 25, 218)), ((530, 214), (530 - 30, 210)), ((28, 212), (28 + 38, 212))):
      p = self.panel()
      self.assertTrue(self.run_gesture(p, start, end), (start, end))
      self.assertEqual(p.state, ScrollState.STEADY)

  def test_same_slip_elsewhere_is_still_a_scroll(self):
    for start, end in (((268, 120), (268 + 25, 120)), ((120, 60), (120 - 30, 60))):
      p = self.panel()
      self.assertFalse(self.run_gesture(p, start, end), (start, end))

  def test_a_real_swipe_from_a_button_still_scrolls(self):
    p = self.panel()
    self.assertFalse(self.run_gesture(p, (28, 212), (28 + 200, 212), steps=20))
    p = self.panel()
    self.assertFalse(self.run_gesture(p, (508, 212), (508 - 220, 212), steps=20))

  def test_without_a_threshold_the_stock_value_applies(self):
    from openpilot.system.ui.lib.scroll_panel2 import GuiScrollPanel2
    p = GuiScrollPanel2(horizontal=True)
    self.assertFalse(self.run_gesture(p, (28, 212), (28 + 25, 212)))     # stock: 25 px is already a swipe


class TestWiring(unittest.TestCase):
  def source(self, rel):
    import os
    base = os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..", "..")
    return open(os.path.join(base, rel)).read()

  def test_main_layout_installs_the_threshold(self):
    s = self.source("openpilot/selfdrive/ui/mici/layouts/main.py")
    self.assertIn("scroll_panel.set_drag_threshold(self._drag_threshold)", s)
    self.assertIn("in_tap_zone", s)

  def test_road_view_gives_zone_taps_to_the_buttons_before_the_bookmark_slip(self):
    s = self.source("openpilot/selfdrive/ui/mici/onroad/augmented_road_view.py")
    self.assertIn("_is_zone_tap", s)
    self.assertLess(s.index("zone_tap = self._is_zone_tap"), s.index("bp_c4_handle_tap("))


if __name__ == "__main__":
  unittest.main()
