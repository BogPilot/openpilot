"""Jetlink status icon: states, placement beside the comma 3X driver-monitor icon (personality button on and off, LHD and RHD),
keepouts, the comma 4 spot, and that a painter failure never touches the rest of the frame (synthetic, headless).
The engaged state: the big model driving with openpilot engaged adds a white border round the button."""
import unittest
from types import SimpleNamespace
from unittest import mock

from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot.tests import test_hud_compose as H
from openpilot.selfdrive.ui.onroad.bogpilot.tests.test_release_adapters import load

JL = load("jetlink_icon")


def sm_with(big=None, frame=11, alive=True, valid=True):
  sm = H.SM()
  if big is not None:
    sm["modelV2"] = SimpleNamespace(big=big)
  sm.recv_frame["modelV2"], sm.alive["modelV2"], sm.valid["modelV2"] = frame, alive, valid
  return sm


def ui(on=True, started=True, sm=None, started_frame=10, engaged=False):
  return SimpleNamespace(jetlink_on=on, started=started, started_frame=started_frame, sm=sm if sm is not None else sm_with(False),
                         engaged=engaged)


class TestState(unittest.TestCase):
  def test_off_is_hidden_whatever_the_model_does(self):
    self.assertEqual(JL.read_state(ui(on=False, sm=sm_with(True))), JL.HIDDEN)
    self.assertEqual(JL.icon_state(False, True), JL.HIDDEN)

  def test_on_small_model_is_enabled(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(False))), JL.ENABLED)

  def test_on_big_model_is_active(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True))), JL.ACTIVE)

  def test_big_only_counts_when_fresh_valid_and_this_drive(self):
    for kw in ({"alive": False}, {"valid": False}, {"frame": 10}, {"frame": 3}):
      self.assertEqual(JL.read_state(ui(sm=sm_with(True, **kw))), JL.ENABLED, kw)

  def test_missing_modelv2_is_enabled_not_a_crash(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(None))), JL.ENABLED)
    self.assertEqual(JL.read_state(ui(sm=object())), JL.ENABLED)

  def test_offroad_or_odd_setting_is_hidden(self):
    self.assertEqual(JL.read_state(ui(started=False)), JL.HIDDEN)
    self.assertEqual(JL.read_state(ui(on="1")), JL.HIDDEN)       # only a real bool from ui_state counts
    self.assertEqual(JL.read_state(SimpleNamespace()), JL.HIDDEN)


class TestEngagedState(unittest.TestCase):
  def test_big_model_and_engaged_is_active_engaged(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=True)), JL.ACTIVE_ENGAGED)
    self.assertEqual(JL.icon_state(True, True, True), JL.ACTIVE_ENGAGED)

  def test_big_model_not_engaged_stays_active(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=False)), JL.ACTIVE)
    self.assertEqual(JL.icon_state(True, True), JL.ACTIVE)

  def test_engaged_on_the_small_model_stays_enabled(self):
    self.assertEqual(JL.read_state(ui(sm=sm_with(False), engaged=True)), JL.ENABLED)
    for kw in ({"alive": False}, {"valid": False}, {"frame": 10}):      # a stale or invalid big flag is the small model
      self.assertEqual(JL.read_state(ui(sm=sm_with(True, **kw), engaged=True)), JL.ENABLED, kw)

  def test_engaged_with_jetlink_off_or_offroad_is_hidden(self):
    self.assertEqual(JL.read_state(ui(on=False, sm=sm_with(True), engaged=True)), JL.HIDDEN)
    self.assertEqual(JL.read_state(ui(started=False, sm=sm_with(True), engaged=True)), JL.HIDDEN)
    self.assertEqual(JL.icon_state(False, True, True), JL.HIDDEN)

  def test_only_a_real_true_counts_as_engaged(self):
    for odd in (1, "1", None, object()):
      self.assertEqual(JL.read_state(ui(sm=sm_with(True), engaged=odd)), JL.ACTIVE, odd)
    self.assertEqual(JL.read_state(SimpleNamespace(jetlink_on=True, started=True, started_frame=10, sm=sm_with(True))), JL.ACTIVE)

  def test_an_engaged_read_that_raises_is_not_engaged(self):
    class Raises(SimpleNamespace):
      @property
      def engaged(self):
        raise KeyError("selfdriveState")
    st = Raises(jetlink_on=True, started=True, started_frame=10, sm=sm_with(True))
    self.assertEqual(JL.read_state(st), JL.ACTIVE)

  def test_reads_the_ui_state_engaged_property(self):
    from openpilot.selfdrive.ui import ui_state as U
    self.assertIsInstance(U.UIState.__dict__["engaged"], property)    # started and selfdriveState.enabled, no new read


class TestPainter(unittest.TestCase):
  """redesign.paint_jetlink_icon: the engaged state adds a solid white border round the dark disc; the others are unchanged."""
  def paint(self, state, d=124, frac=0.60):
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    fills, rings, texs = [], [], []
    tex = SimpleNamespace(width=int(round(d * frac)), height=int(round(d * frac)))
    with mock.patch.object(R, "fill_circle", lambda cx, cy, r, c: fills.append((cx, cy, r, (c.r, c.g, c.b, c.a)))), \
         mock.patch.object(R, "stroke_circle", lambda cx, cy, r, w, c: rings.append((cx, cy, r, w, (c.r, c.g, c.b, c.a)))), \
         mock.patch.object(R.rl, "draw_texture_ex", lambda t, pos, rot, sc, col: texs.append(t)), \
         mock.patch.dict(R._JET_TEXTURES, {(a, tex.width): tex for a in set(R.JET_ASSETS.values())}):
      R.paint_jetlink_icon(500, 900, state, d, frac)
    return fills, rings, texs

  def test_engaged_has_a_solid_white_border_at_the_edge(self):
    fills, rings, texs = self.paint("active_engaged")
    self.assertEqual(fills, [(500, 900, 60, (14, 17, 22, 190))])            # the same black circle
    self.assertEqual(len(rings), 1)
    cx, cy, r, w, col = rings[0]
    self.assertEqual(col, (255, 255, 255, 255))
    self.assertEqual(w, 5)
    self.assertEqual(r + w / 2, 62)                                          # its outside edge is the button edge
    self.assertEqual(len(texs), 1)

  def test_engaged_uses_the_active_mint_jet(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import redesign as R
    self.assertEqual(R.JET_ASSETS["active_engaged"], R.JET_ASSETS["active"])

  def test_other_states_keep_the_faint_ring(self):
    for st in ("enabled", "active"):
      fills, rings, texs = self.paint(st)
      self.assertEqual(rings, [(500, 900, 60, 3, (255, 255, 255, 60))], st)
      self.assertEqual(fills, [(500, 900, 60, (14, 17, 22, 190))], st)

  def test_comma4_size_border_stays_visible(self):
    fills, rings, texs = self.paint("active_engaged", d=40, frac=0.66)
    cx, cy, r, w, col = rings[0]
    self.assertEqual((w, col[3]), (2.0, 255))                               # 5 px at 124 would be 1.6 px: kept at 2 px
    self.assertAlmostEqual(r + w / 2, 20)

  def test_hidden_or_unknown_paints_nothing(self):
    for st in ("hidden", "engaged", None):
      self.assertEqual(self.paint(st), ([], [], []), st)

  def test_comma4_painter_forwards_the_state(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import c4_paint as C4P
    got = []
    with mock.patch.object(C4P.R, "paint_jetlink_icon", lambda *a: got.append(a)):
      out = C4P.paint_jetlink_icon("active_engaged")
    self.assertEqual(got, [(448, 148, "active_engaged", 40, 0.66)])
    self.assertEqual(out, {"jetlink icon": C4.jetlink_rect()})


class TestPlacement(unittest.TestCase):
  def test_beside_dm_personality_on(self):
    # DM disc (192) shifted 185 px by the personality button: x 245..437, centre row y 924
    x, y, w, h = JL.rect_beside_dm(245, 828, 192, 192, False)
    self.assertEqual((x + w / 2, y + h / 2, w, h), (513, 924, 124, 124))
    self.assertEqual(x - 437, 14)

  def test_beside_dm_personality_off(self):
    x, y, w, h = JL.rect_beside_dm(60, 828, 192, 192, False)
    self.assertEqual((x + w / 2, y + h / 2), (328, 924))

  def test_rhd_is_the_mirror(self):
    for dm_x in (1723, 1908):                                   # RHD DM rect with and without the personality button
      x, y, w, h = JL.rect_beside_dm(dm_x, 828, 192, 192, True)
      self.assertEqual((x + w, y + h / 2, w), (dm_x - 14, 924, 124))


class TestComma4Spot(unittest.TestCase):
  def test_spot(self):
    self.assertEqual((C4.JETLINK_CX, C4.JETLINK_CY, C4.JETLINK_D), (448, 148, 40))
    self.assertEqual(C4.jetlink_rect(), (428, 128, 468, 168))

  def test_clear_of_everything_else(self):
    r = C4.jetlink_rect()
    ov = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    for name, other in (("record tap", C4.record_tap_rect()), ("record", C4.record_rect()), ("no-GPS", C4.nogps_rect()),
                        ("DM", C4.DM_ICON), ("personality", C4.personality_tap_rect()), ("pill", C4.PILL), ("gauge", C4.gauge_rect())):
      self.assertFalse(ov(r, other), name)
    self.assertTrue(r[2] <= C4.VIEW_W and r[0] >= 0 and r[3] <= C4.SCREEN_H)     # inside the camera view, not the side panel
    self.assertEqual(r[0], C4.nogps_rect()[0])                                    # same column as the no-GPS icon
    self.assertGreater(C4.nogps_rect()[1] - r[3], 0)                              # stacked above it


class Hud(H.Base):
  def setUp(self):
    super().setUp()
    self.painted = []
    self.ns["R"].paint_jetlink_icon = lambda cx, cy, state, d, frac: self.painted.append((cx, cy, state, d, frac))
    self.state.started = True
    self.state.jetlink_on = True
    self.state.engaged = False
    self.state.sm["modelV2"] = SimpleNamespace(big=False)
    self.state.sm.recv_frame["modelV2"] = 11

  S = min(1.0, 2100 / 2160, 1020 / 1080)         # the cluster scale of the real 3X content rect (2100 x 1020): 0.944
  D = 124 * S                                     # the same button size as the record and no-GPS buttons
  GAP = 6 * S + 8

  def render(self):
    c = self.composer()
    c.render(self.rect)
    return c

  def dm_x(self, rhd, pill):
    """Stock DM rect left edge as hud_compose places it: corner (30 + 96 from the content edge) plus the shift for the pill."""
    off = 30 + 96
    px = self.rect.x + (self.W - off if rhd else off)
    shift = (150 * self.S / 2 + 6 * self.S + 8 + 96) if pill else 0
    return px - 96 + (-shift if rhd else shift)

  def expect_cx(self, rhd, pill):
    x = self.dm_x(rhd, pill)
    return (x - self.GAP - self.D / 2) if rhd else (x + 192 + self.GAP + self.D / 2)

  def assertPainted(self, i, rhd, pill, state=None):
    cx, cy, st, d, frac = self.painted[i]
    self.assertAlmostEqual(cx, self.expect_cx(rhd, pill), places=3)
    self.assertEqual(cy, 30 + 1020 - 126)
    self.assertAlmostEqual(d, self.D, places=3)
    self.assertEqual(frac, 0.6)
    if state:
      self.assertEqual(st, state)


class TestHud3X(Hud):
  def test_off_paints_nothing_and_reserves_nothing(self):
    self.state.jetlink_on = False
    c = self.render()
    self.assertEqual(self.painted, [])
    self.assertIsNone(c.frame.jetlink_rect)
    self.assertNotIn("jetlink_icon", c.order)

  def test_enabled_beside_dm_with_personality_button(self):
    c = self.render()
    self.assertEqual(len(self.painted), 1)
    self.assertPainted(0, False, True, "enabled")
    self.assertAlmostEqual(self.painted[0][0], 504.7, delta=0.1)      # about 513 at scale 1 (the 2100 px content rect scales by 0.944)
    self.assertEqual(c.frame.jetlink_state, "enabled")
    self.assertEqual(c.order.index("jetlink_icon"), c.order.index("stock_dm") + 1)

  def test_active_when_big_model(self):
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.render()
    self.assertEqual(self.painted[0][2], "active")

  def test_active_engaged_when_big_model_and_engaged(self):
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.state.engaged = True
    c = self.render()
    self.assertPainted(0, False, True, "active_engaged")              # same spot and size, only the look changes
    self.assertEqual(c.frame.jetlink_state, "active_engaged")
    self.assertIn(c.frame.jetlink_rect, c.frame.keepouts)

  def test_engaged_small_model_stays_enabled(self):
    self.state.engaged = True
    self.render()
    self.assertEqual(self.painted[0][2], "enabled")

  def test_redesign_off_engaged_state_too(self):
    self.toggles["RedesignUI"] = False
    self.state.sm["modelV2"] = SimpleNamespace(big=True)
    self.state.engaged = True
    self.render()
    self.assertPainted(0, False, False, "active_engaged")

  def test_without_personality_button(self):
    self.policy = SimpleNamespace(get=lambda: {"hide_lead_marker": False, "onroad_distance_button": False})
    self.render()
    self.assertPainted(0, False, False)
    self.assertAlmostEqual(self.painted[0][0], 324.2, delta=0.1)      # about 328 at scale 1

  def test_rhd_mirrors(self):
    self.state.sm["driverMonitoringState"] = SimpleNamespace(isRHD=True)
    self.render()
    self.assertPainted(0, True, True)
    self.painted.clear()
    self.policy = SimpleNamespace(get=lambda: {"hide_lead_marker": False, "onroad_distance_button": False})
    self.render()
    self.assertPainted(0, True, False)

  def test_keepouts_include_the_icon_and_it_clears_the_dm(self):
    c = self.render()
    r = c.frame.jetlink_rect
    for lst in (c.frame.keepouts, c.frame.lead_keepouts, c.frame.label_keepouts, c.frame.dm_keepouts):
      self.assertIn(r, lst)
    self.assertFalse(H.overlaps(r, c.frame.stock_dm_rect))
    self.assertFalse(H.overlaps(r, c.frame.personality_rect))

  def test_redesign_off_draws_beside_the_stock_corner(self):
    self.toggles["RedesignUI"] = False
    self.render()
    self.assertPainted(0, False, False, "enabled")

  def test_compact_rect_has_no_icon(self):
    c = self.composer()
    c.render(H.Rect(0, 0, 1000, 600))
    self.assertEqual(self.painted, [])

  def test_painter_failure_is_contained(self):
    def boom(*a, **k):
      raise RuntimeError("x")
    self.ns["R"].paint_jetlink_icon = boom
    c = self.render()
    self.assertIn("jetlink_icon", c.disabled)
    self.assertTrue(self.log.errors)
    self.assertEqual(list(self.calls)[-2:], ["stock_dm", "alert"])
    self.calls.clear()
    c.render(self.rect)                                          # off for the rest of the drive, frame still complete
    self.assertEqual(list(self.calls)[-2:], ["stock_dm", "alert"])


if __name__ == "__main__":
  unittest.main()
