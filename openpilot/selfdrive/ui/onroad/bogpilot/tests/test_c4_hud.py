"""comma 4 HUD: pill contents, personality button states (stripes, Traffic Mode, take control), tap handling and the
device gate in the mici HUD renderer (headless: draw calls are recorded, not rendered)."""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot import c4_paint as C4P
from openpilot.selfdrive.ui.onroad.bogpilot import lead_labels as LL


class Rec:
  def __init__(self):
    self.calls = []

  def __call__(self, name):
    def f(*a, **k):
      self.calls.append((name, a, k))
    return f

  def named(self, name):
    return [c for c in self.calls if c[0] == name]


def record(module_names):
  rec = Rec()
  patches = [mock.patch.object(C4P, n, rec(n)) for n in module_names]
  patches.append(mock.patch.object(C4P.rl, "draw_line_ex", rec("line")))
  patches.append(mock.patch.object(C4P.rl, "draw_rectangle_rec", rec("rowfill")))
  return rec, patches


class TestPill(unittest.TestCase):
  def run_pill(self, **kw):
    inp = dict(set_speed="70", speed="65", unit="MPH", engaged=True, show_limit=True, limit="\u2013")
    inp.update(kw)
    rec, patches = record(["panel", "_centred"])
    for p in patches:
      p.start()
    try:
      out = C4P.paint_pill(C4P.PillInputs(**inp))
    finally:
      for p in patches:
        p.stop()
    return out, rec

  def test_one_pill_set_speed_and_limit(self):
    out, rec = self.run_pill()
    self.assertEqual(out["speed pill"], C4.PILL)
    self.assertEqual(out["limit tile"], C4.PILL_LIMIT)
    texts = [c[1][0] for c in rec.named("_centred")]
    self.assertEqual(texts, ["70", "MAX", "65", "MPH", "LIMIT", "\u2013"])

  def test_max_label_colour_follows_engagement(self):
    _, on = self.run_pill(engaged=True)
    _, off = self.run_pill(engaged=False)
    col = lambda rec: [c[1][4] for c in rec.named("_centred") if c[1][0] == "MAX"][0]
    self.assertEqual((col(on).r, col(on).g, col(on).b), (61, 220, 151))
    self.assertEqual(col(off).a, 150)

  def test_limit_hidden_when_policy_off(self):
    out, rec = self.run_pill(show_limit=False)
    self.assertNotIn("limit tile", out)
    self.assertNotIn("LIMIT", [c[1][0] for c in rec.named("_centred")])


class TestPillCsc(unittest.TestCase):
  """CSC MAX slot on the comma 4 pill: compact scaled-down copy of the 3X amber slot (same colours, same glyph)."""

  def run_pill(self, **kw):
    inp = dict(set_speed="70", speed="65", unit="MPH", engaged=True, show_limit=False, limit="\u2013")
    inp.update(kw)
    rec, patches = record(["panel", "_centred", "fill_rounded", "stroke_rounded", "paint_curve_glyph"])
    for p in patches:
      p.start()
    try:
      out = C4P.paint_pill(C4P.PillInputs(**inp))
    finally:
      for p in patches:
        p.stop()
    return out, rec

  def texts(self, rec):
    return [c[1][0] for c in rec.named("_centred")]

  def test_no_csc_pill_is_unchanged(self):
    out, rec = self.run_pill()
    self.assertNotIn("csc slot", out)
    self.assertEqual(self.texts(rec), ["70", "MAX", "65", "MPH"])
    self.assertEqual(rec.named("paint_curve_glyph"), [])
    self.assertEqual(rec.named("fill_rounded"), [])

  def test_slot_is_inside_the_max_cell(self):
    x0, y0, x1, y1 = C4.PILL_CSC_SLOT
    self.assertGreater(x0, C4.PILL[0])
    self.assertLess(x1, C4.PILL_DIVIDER_X)
    self.assertGreater(y0, C4.PILL[1])
    self.assertLess(y1, C4.PILL[3])
    self.assertAlmostEqual(C4.CSC_SCALE, 48.0 / 164.0)
    self.assertEqual(C4.CSC_SLOT_RADIUS, round(38 * C4.CSC_SCALE))

  def test_active_replaces_max_with_amber_target(self):
    out, rec = self.run_pill(csc_active=True, csc_speed="45", csc_left=False)
    self.assertEqual(out["csc slot"], C4.PILL_CSC_SLOT)
    self.assertEqual(self.texts(rec), ["45", "65", "MPH"])        # no set speed / MAX under the slot
    fill, pen = rec.named("fill_rounded"), rec.named("stroke_rounded")
    self.assertEqual((len(fill), len(pen)), (1, 1))
    self.assertEqual((fill[0][1][2].r, fill[0][1][2].g, fill[0][1][2].b, fill[0][1][2].a), (255, 176, 32, 46))
    self.assertEqual((pen[0][1][3].r, pen[0][1][3].g, pen[0][1][3].b, pen[0][1][3].a), (255, 176, 32, 210))
    g = rec.named("paint_curve_glyph")
    self.assertEqual(len(g), 1)
    self.assertEqual((g[0][1][3].r, g[0][1][3].g, g[0][1][3].b), (255, 176, 32))   # redesign.CSC_AMBER
    self.assertFalse(g[0][1][4])                                                    # right curve
    speed = [c for c in rec.named("_centred") if c[1][0] == "45"][0]
    self.assertEqual((speed[1][4].r, speed[1][4].g, speed[1][4].b), (255, 176, 32))

  def test_active_corner_arrow_direction_follows_curve(self):
    for left in (True, False):
      _, rec = self.run_pill(csc_active=True, csc_speed="45", csc_left=left)
      self.assertEqual(rec.named("paint_curve_glyph")[0][1][4], left)

  def test_from_label_shown_under_the_target(self):
    _, rec = self.run_pill(csc_active=True, csc_speed="45", csc_label="from 70")
    self.assertEqual(self.texts(rec), ["45", "from 70", "65", "MPH"])
    lab = [c for c in rec.named("_centred") if c[1][0] == "from 70"][0]
    self.assertEqual((lab[1][4].r, lab[1][4].g, lab[1][4].b, lab[1][4].a), (255, 205, 110, 245))
    self.assertEqual(lab[1][3], C4P.CSC_LABEL_PX)

  def test_training_pulses_outline_and_keeps_set_speed(self):
    out, rec = self.run_pill(csc_training=True, csc_label="training", csc_pulse=1.0)
    self.assertEqual(out["csc slot"], C4.PILL_CSC_SLOT)
    self.assertEqual(self.texts(rec), ["70", "training", "65", "MPH"])
    self.assertEqual(rec.named("fill_rounded"), [])
    pen = rec.named("stroke_rounded")[0]
    self.assertEqual(pen[1][2], C4.CSC_SLOT_PEN + 1.0)
    self.assertEqual(pen[1][3].a, 210)
    self.assertEqual(rec.named("paint_curve_glyph")[0][1][3].a, 200)

  def test_active_wins_over_training(self):
    _, rec = self.run_pill(csc_active=True, csc_training=True, csc_speed="45", csc_label="training")
    self.assertEqual(len(rec.named("fill_rounded")), 1)

  def test_limit_tile_still_drawn_next_to_the_slot(self):
    out, _ = self.run_pill(csc_active=True, csc_speed="45", show_limit=True, limit="65")
    self.assertEqual(out["limit tile"], C4.PILL_LIMIT)
    self.assertLess(C4.PILL_CSC_SLOT[2], C4.PILL_LIMIT[0])


class TestHudCscFields(unittest.TestCase):
  """_bp_c4_csc_fields reuses the 3X csc_slot (same report, freshness and toggle gate): no second CSC state."""

  def setUp(self):
    self.H = hud_module()

  def hud(self, csc, cruise=True, set_kph=100.0):
    return NS(bp_csc=csc, is_cruise_set=cruise, set_speed=set_kph)

  def fields(self, hud, toggle=True, metric=True):
    H = self.H
    with mock.patch.object(H, "csc_status_toggle", NS(get=lambda: toggle)), mock.patch.object(H.ui_state, "is_metric", metric, create=True):
      return H.BogPilotMiciHudRenderer._bp_c4_csc_fields(hud)

  def test_controlling_curve_shows_reduced_speed_and_from_label(self):
    L = self.H.L
    f = self.fields(self.hud(L.CscStatus(valid=True, controlling=True, csc_speed=12.0, road_curvature=-0.01)))
    self.assertTrue(f["csc_active"])
    self.assertEqual(f["csc_speed"], "43")             # 12 m/s = 43.2 km/h
    self.assertEqual(f["csc_label"], "from 100")
    self.assertTrue(f["csc_left"])                     # negative curvature = left

  def test_hidden_without_valid_report_toggle_or_cruise(self):
    L = self.H.L
    ok = L.CscStatus(valid=True, controlling=True, csc_speed=12.0)
    self.assertFalse(self.fields(self.hud(L.INVALID_CSC))["csc_active"])
    self.assertFalse(self.fields(self.hud(ok), toggle=False)["csc_active"])
    self.assertFalse(self.fields(self.hud(ok, cruise=False))["csc_active"])

  def test_training_report(self):
    L = self.H.L
    f = self.fields(self.hud(L.CscStatus(valid=True, training=True)))
    self.assertTrue(f["csc_training"])
    self.assertFalse(f["csc_active"])

  def test_failure_leaves_plain_pill(self):
    H = self.H
    with mock.patch.object(H, "csc_slot", side_effect=RuntimeError("boom")):
      self.assertEqual(H.BogPilotMiciHudRenderer._bp_c4_csc_fields(NS()), {})

  def test_pill_inputs_carry_the_fields(self):
    H = self.H
    L = H.L
    hud = NS(bp_csc=L.CscStatus(valid=True, controlling=True, csc_speed=12.0), is_cruise_set=True, set_speed=100.0,
             speed=60.0, _engaged=True, bp_limit=H.SL.HIDDEN)
    hud._bp_c4_csc_fields = lambda: H.BogPilotMiciHudRenderer._bp_c4_csc_fields(hud)
    with mock.patch.object(H, "csc_status_toggle", NS(get=lambda: True)), mock.patch.object(H.ui_state, "is_metric", True, create=True):
      inp = H.BogPilotMiciHudRenderer._bp_c4_pill_inputs(hud)
    self.assertTrue(inp.csc_active)
    self.assertEqual(inp.csc_speed, "43")
    self.assertEqual(inp.set_speed, "100")


class TestPersonalityButton(unittest.TestCase):
  def run_button(self, personality, traffic, take):
    rec, patches = record(["fill_circle", "stroke_circle", "fill_rounded", "_gradient_disc"])
    for p in patches:
      p.start()
    try:
      out = C4P.paint_personality_button(personality, traffic, take)
    finally:
      for p in patches:
        p.stop()
    return out, rec

  def stripes(self, rec):
    return [c for c in rec.named("fill_rounded") if abs(c[1][0].width - C4.PERSONALITY_STRIPE_W) < 1e-6]

  def test_position_and_stripes(self):
    for pers, n in ((0, 1), (1, 2), (2, 3)):
      out, rec = self.run_button(pers, False, False)
      self.assertEqual(out["personality button"], C4.personality_rect())
      self.assertEqual(len(self.stripes(rec)), n)
      self.assertEqual(rec.named("_gradient_disc"), [])
    out, rec = self.run_button(None, False, False)
    self.assertEqual(len(self.stripes(rec)), 0)

  def test_stripes_centred_on_button(self):
    _, rec = self.run_button(2, False, False)
    ys = [c[1][0].y + c[1][0].height / 2 for c in self.stripes(rec)]
    self.assertEqual(ys, [C4.PERSONALITY_CY - 8, C4.PERSONALITY_CY, C4.PERSONALITY_CY + 8])

  def test_traffic_mode_one_red_stripe(self):
    _, rec = self.run_button(2, True, False)
    s = self.stripes(rec)
    self.assertEqual(len(s), 1)
    self.assertEqual((s[0][1][2].r, s[0][1][2].g, s[0][1][2].b), (232, 70, 80))

  def test_take_control_orange_white_stripes_red_mark(self):
    out, rec = self.run_button(1, False, True)
    g = rec.named("_gradient_disc")
    self.assertEqual(len(g), 1)
    self.assertEqual((g[0][1][3], g[0][1][4]), (C4P.CRIT_TOP, C4P.CRIT_BOTTOM))
    self.assertTrue(all(c[1][2].r == c[1][2].g == c[1][2].b == 255 and c[1][2].a == 255 for c in self.stripes(rec)))
    self.assertIn("take-control !", out)
    reds = [c for c in rec.named("fill_rounded") if (c[1][2].r, c[1][2].g, c[1][2].b) == (224, 32, 42)]
    whites = [c for c in rec.named("fill_rounded") if c[1][0].width in (10.0,) and c[1][2].a == 255]
    self.assertEqual(len(reds), 2)
    self.assertEqual(len(whites), 2)
    m = out["take-control !"]
    self.assertTrue(m[0] >= C4.personality_rect()[0] and m[3] <= C4.PERSONALITY_CY + 20)


def hud_module():
  from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as H
  return H


class TestTapAndGate(unittest.TestCase):
  def setUp(self):
    self.H = hud_module()

  def fake(self, c4=True, pers=2, traffic=False):
    data = None if pers is None else LL.PersonalityData(pers, traffic, "x")
    return NS(bp_c4=c4, bp_c4_rec=False, _bp_c4_personality=lambda: (data, traffic))

  def tap(self, hud, x, y):
    writes = []
    hit = self.H.BogPilotMiciHudRenderer.bp_c4_handle_tap(hud, x, y, write=lambda k, v: writes.append((k, v)))
    return hit, writes

  def test_tap_steps_down_like_the_stalk(self):
    for cur, new in ((2, 1), (1, 0), (0, 2)):
      hit, w = self.tap(self.fake(pers=cur), C4.PERSONALITY_CX, C4.PERSONALITY_CY)
      self.assertTrue(hit)
      self.assertEqual(w, [("LongitudinalPersonality", new)])

  def test_tap_outside_or_not_comma4(self):
    self.assertEqual(self.tap(self.fake(), 100, 100), (False, []))
    self.assertEqual(self.tap(self.fake(c4=False), C4.PERSONALITY_CX, C4.PERSONALITY_CY), (False, []))

  def test_tap_traffic_or_unknown_consumed_no_write(self):
    self.assertEqual(self.tap(self.fake(traffic=True), C4.PERSONALITY_CX, C4.PERSONALITY_CY), (True, []))
    self.assertEqual(self.tap(self.fake(pers=None), C4.PERSONALITY_CX, C4.PERSONALITY_CY), (True, []))

  def test_no_stock_wheel_or_max_box_on_comma4(self):
    ns = NS(bp_c4=True)
    self.assertIsNone(self.H.BogPilotMiciHudRenderer._draw_steering_wheel(ns, None))
    self.assertIsNone(self.H.BogPilotMiciHudRenderer._draw_set_speed(ns, None))

  def test_wide_renderer_has_no_comma4_path(self):
    self.assertFalse(hasattr(self.H.BogPilotHudRenderer, "_bp_render_c4"))
    self.assertFalse(hasattr(self.H.BogPilotHudRenderer, "bp_c4_handle_tap"))


if __name__ == "__main__":
  unittest.main()
