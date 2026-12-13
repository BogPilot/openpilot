"""Lead-marker fixes (synthetic, headless): the lead marker is never hidden by a settings read failure, a single
painter error, a narrow road view or RedesignUI OFF, and the second car ahead (radarState.leadTwo) gets its own box."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from openpilot.selfdrive.ui.onroad.bogpilot.tests.test_hud_compose import Base, Layer, Rect, TestPolicy, env, Log
from openpilot.selfdrive.ui.onroad.bogpilot.tests import test_lead_lockon as TL

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bp_lead_lockon_fixes", ROOT / "lead_lockon.py")
LL = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = LL
spec.loader.exec_module(LL)


# ---- Fix 1: a settings read failure never hides the lead marker ----
class TestPolicyFailVisible(unittest.TestCase):
  Store = TestPolicy.Store

  def P(self):
    return env(NS(), {}, Log())["PolicyToggles"]

  def test_read_error_shows_marker(self):
    for boom in ({"HideLeadMarker": OSError("stall")}, {"AdvancedCustomUI": KeyError("x")}, {"QOLVisuals": RuntimeError("lock")}):
      with self.subTest(boom=list(boom)):
        v = self.P()(self.Store(**boom), clock=lambda: 0.0).get()
        self.assertFalse(v["hide_lead_marker"])
        self.assertFalse(v["onroad_distance_button"])   # the optional extras still fail closed
        self.assertFalse(v["adjacent_leads"])

  def test_store_construction_error_shows_marker(self):
    class Broken:
      def tuning_level(self):
        raise OSError("storage stall")
    self.assertFalse(self.P()(Broken(), clock=lambda: 0.0).get()["hide_lead_marker"])
    self.assertFalse(self.P().CLOSED["hide_lead_marker"])

  def test_keeps_last_good_value_on_failure(self):
    t = [0.0]
    for hide in (False, True):
      with self.subTest(hide=hide):
        store = self.Store(AdvancedCustomUI=True, HideLeadMarker=hide)
        p = self.P()(store, clock=lambda: t[0], ttl=2.0)
        self.assertEqual(p.get()["hide_lead_marker"], hide)
        store.vals["HideLeadMarker"] = OSError("stall")
        t[0] += 2.5
        self.assertEqual(p.get()["hide_lead_marker"], hide)   # the user's last saved choice, never a forced hide
        t[0] = 0.0

  def test_layer_missing_value_is_shown(self):
    case = TL.TestLeadLockOn("test_real_lead_geometry_and_canonical_box")
    case.setUp()
    layer = LL.make_layer()
    layer.lock = LL.LeadLockOn(clock=lambda: case.now, style=case.style)
    frame = NS(model_renderer=case.renderer, sm=case.sm, started_frame=50, redesign=True, longitudinal=True, mici=False)
    self.assertTrue(layer.enabled(frame))              # no hide_lead_marker attribute: shown

  def test_composer_missing_policy_key_is_shown(self):
    b = Base("setUp")
    b.setUp()
    b.policy = NS(get=lambda: {"onroad_distance_button": False})   # no hide_lead_marker key at all
    c = b.composer()
    c.render(b.rect)
    self.assertFalse(c.frame.hide_lead_marker)

  def test_comma4_default_is_shown(self):
    src = (ROOT / "bogpilot_hud.py").read_text()
    self.assertIn('hide_marker=bool(pol.get("hide_lead_marker", False))', src)
    self.assertNotIn('pol.get("hide_lead_marker", True)', src)


class RecLayer(Layer):
  """Fake lead layer that records the frame it was asked about."""
  def enabled(self, frame):
    self.frames.append(frame)
    return super().enabled(frame)


# ---- Fix 2: one painter error skips one frame only ----
class TestLeadRetriesNextFrame(Base):
  def test_single_frame_error_then_drawn_next_frame(self):
    lead = Layer(self.calls, "lead_lockon", {"lead_chevron"}, raises="draw")
    c = self.composer({"lead_lockon": lead})
    c.render(self.rect)
    self.assertNotIn("lead_lockon", c.disabled)
    self.assertNotIn("lead_lockon", self.calls)
    self.assertEqual(len(self.log.errors), 1)
    self.assertIn("this frame skipped, retried next frame", self.log.errors[0])
    self.assertNotIn("stock element kept", self.log.errors[0])
    lead.raises = None
    self.calls.clear()
    c.render(self.rect)                                  # same drive, very next frame
    self.assertIn("lead_lockon", self.calls)
    self.assertEqual(c.frame.lead_label_box.t(), (900, 500, 120, 100))

  def test_enabled_error_also_retried(self):
    lead = Layer(self.calls, "lead_lockon", {"lead_chevron"}, raises="enabled")
    c = self.composer({"lead_lockon": lead})
    c.render(self.rect)
    self.assertNotIn("lead_lockon", c.disabled)
    lead.raises = None
    self.calls.clear()
    c.render(self.rect)
    self.assertIn("lead_lockon", self.calls)

  def test_repeated_errors_are_rate_limited_in_the_log(self):
    lead = Layer(self.calls, "lead_lockon", {"lead_chevron"}, raises="draw")
    c = self.composer({"lead_lockon": lead})
    for _ in range(20):
      c.render(self.rect)
    self.assertEqual(len(self.log.errors), 1)
    self.assertNotIn("lead_lockon", c.disabled)

  def test_other_layers_still_off_until_next_drive(self):
    labels = Layer(self.calls, "lead_labels", raises="draw")
    c = self.composer({"lead_labels": labels})
    c.render(self.rect)
    self.assertIn("lead_labels", c.disabled)
    self.assertIn("layer off until the next drive", self.log.errors[0])


# ---- Fix 3: narrow road view and RedesignUI OFF ----
class TestNarrowAndStockPath(Base):
  def test_real_layer_supports_any_width(self):
    self.assertTrue(LL.LeadLockOnLayer.supports_compact)

  def test_both_sidebars_open_1500px_still_draws_lead(self):
    lead = Layer(self.calls, "lead_lockon", {"lead_chevron"})
    lead.supports_compact = LL.LeadLockOnLayer.supports_compact
    c = self.composer({"lead_lockon": lead})
    rect = Rect(330, 30, 2160 - 300 - 300 - 60, 1020)   # left sidebar + Developer Sidebar + 30 px border each side
    self.assertEqual(rect.width, 1500)
    c.render(rect)
    self.assertFalse(c.frame.wide)
    self.assertIn("lead_lockon", self.calls)
    self.assertEqual(self.calls[-1], "alert")

  def test_redesign_off_draws_lead_box_after_model(self):
    self.toggles["RedesignUI"] = False
    lead = RecLayer(self.calls, "lead_lockon", {"lead_chevron"})
    c = self.composer({"lead_lockon": lead})
    c.render(self.rect)
    self.assertEqual(list(self.calls), ["model", "lead_lockon", "hud", "alert", "stock_dm"])
    self.assertTrue(lead.frames[-1].stock_lead)
    self.assertFalse(lead.frames[-1].redesign)

  def test_redesign_off_lead_error_keeps_stock_order(self):
    self.toggles["RedesignUI"] = False
    lead = Layer(self.calls, "lead_lockon", {"lead_chevron"}, raises="draw")
    c = self.composer({"lead_lockon": lead})
    c.render(self.rect)
    self.assertEqual(list(self.calls), ["model", "hud", "alert", "stock_dm"])
    self.assertNotIn("lead_lockon", c.disabled)

  def test_real_layer_enabled_on_stock_frame(self):
    case = TL.TestLeadLockOn("test_real_lead_geometry_and_canonical_box")
    case.setUp()
    layer = LL.make_layer()
    layer.lock = LL.LeadLockOn(clock=lambda: case.now, style=case.style)
    frame = NS(model_renderer=case.renderer, sm=case.sm, started_frame=50, redesign=False, stock_lead=True,
               longitudinal=True, hide_lead_marker=False, mici=False)
    self.assertTrue(layer.enabled(frame))
    frame.stock_lead = False
    self.assertFalse(layer.enabled(frame))               # neither redesign nor the stock-path lead frame


# ---- Fix 4: second car ahead ----
class TestSecondLead(unittest.TestCase):
  def setUp(self):
    self.case = TL.TestLeadLockOn("test_real_lead_geometry_and_canonical_box")
    self.case.setUp()
    c = self.case
    c.style.paint_adjacent_speed = Mock()
    # farther leads project higher in the picture, like the real camera transform
    c.renderer._map_to_screen = Mock(side_effect=lambda d, y, z: (1080. - 20. * y, 300. + 9000. / d))
    self.lead2 = NS(present=True, dRel=70., yRel=-1., vRel=-1., vLead=24.6)
    c.sm["radarState"].leadTwo = self.lead2
    self.lock = LL.LeadLockOn(clock=lambda: c.now, style=c.style)

  def update(self, **kw):
    return self.lock.update(self.case.renderer, self.case.sm, 50, **dict(dict(enabled=True, longitudinal=True), **kw))

  def test_second_box_drawn_under_its_own_conditions(self):
    self.assertIsNotNone(self.update())
    s = self.lock.second
    self.assertIsNotNone(s)
    self.assertEqual(s.d_rel, 70.)
    self.assertEqual(s.speed, "55")                       # 24.6 m/s = 55 mph
    self.assertFalse(LL._overlaps(s.box, self.lock.target.box))
    self.assertEqual(self.update(metric=True) and self.lock.second.speed, "89")

  def test_second_box_gates(self):
    self.lead2.present = False
    self.update()
    self.assertIsNone(self.lock.second)
    self.setUp()
    self.case.sm.valid["radarState"] = False
    self.update()
    self.assertIsNone(self.lock.second)
    self.setUp()
    self.update(longitudinal=False)
    self.assertIsNone(self.lock.second)
    self.setUp()
    self.update(hide_marker=True)
    self.assertIsNone(self.lock.second)
    self.setUp()
    del self.case.sm["radarState"].leadTwo                 # message without leadTwo: main box unaffected
    self.assertIsNotNone(self.update())
    self.assertIsNone(self.lock.second)

  def test_second_never_sits_on_primary(self):
    self.lead2.dRel, self.lead2.yRel = 31., 2.1            # radard reporting the same car twice
    self.assertIsNotNone(self.update())
    self.assertIsNone(self.lock.second)

  def test_second_without_primary(self):
    self.case.sm["radarState"].leadOne.present = False
    self.assertIsNone(self.update())
    self.assertIsNotNone(self.lock.second)                 # stock draws leadTwo independently of leadOne

  def test_second_error_never_drops_primary(self):
    self.lead2.dRel = "bad"
    self.assertIsNotNone(self.update())
    self.assertIsNone(self.lock.second)

  def test_layer_paints_side_then_second_then_primary(self):
    layer = LL.make_layer()
    layer.lock = self.lock
    order = []
    st = self.case.style
    st.paint_lead_lock = Mock(side_effect=lambda box, *a: order.append(box))
    frame = NS(model_renderer=self.case.renderer, sm=self.case.sm, started_frame=50, redesign=True, longitudinal=True,
               hide_lead_marker=False, mici=False, label_keepouts=[], rhd=False)
    rl = NS(begin_scissor_mode=Mock(), end_scissor_mode=Mock())
    with patch.dict(sys.modules, raylib_nb=rl):
      self.assertTrue(layer.enabled(frame))
      box = layer.draw(frame)
    self.assertEqual(box, self.lock.target.box)
    self.assertEqual(order, [self.lock.second.box, self.lock.target.box])
    self.assertTrue(self.lock.second_painted)
    st.paint_adjacent_speed.assert_called_once()
    self.assertEqual(st.paint_adjacent_speed.call_args[0][1], "55")
    # muted (adjacent) colour for the second box, primary colour for the main box
    self.assertEqual([c[0][1] for c in st.lead_distance_color.call_args_list], [True, False])

  def test_layer_enabled_with_only_second(self):
    self.case.sm["radarState"].leadOne.present = False
    layer = LL.make_layer()
    layer.lock = self.lock
    frame = NS(model_renderer=self.case.renderer, sm=self.case.sm, started_frame=50, redesign=True, longitudinal=True,
               hide_lead_marker=False, mici=False, label_keepouts=[], rhd=False)
    self.assertTrue(layer.enabled(frame))

  def test_comma4_second_between_adjacent_and_primary(self):
    from openpilot.selfdrive.ui.onroad.bogpilot import c4_leads as CL

    def R(x, y, w, h):
      return NS(x=x, y=y, width=w, height=h)

    class FakeLock:
      def __init__(self):
        self.adjacent = [NS(side=0, box=R(50, 130, 30, 26), d_rel=24.0, speed="68")]
        self.second = LL.SecondTarget(R(300, 100, 20, 17), 70.0, 24.6, "55")
        self.target = NS(box=R(223, 112, 30, 25), d_rel=40.0, v_ego=29.0)

      def update(self, *a, **kw):
        return self.target

    leads = CL.Comma4Leads(lock=FakeLock())
    sm = {"radarState": NS(leadOne=NS(present=True, dRel=40.0, vLead=27.7, vRel=-1.3, radar=True)), "carState": NS(vEgo=29.0)}
    out, _ = leads.update(None, sm, 0, longitudinal=True, adjacent=True, hide_marker=False, metric=False, gauge=None)
    self.assertEqual([d.key for d in out], ["left", "second", "primary"])
    self.assertEqual(out[1].speed, "55")
    self.assertEqual(out[1].box, (300, 100, 320, 117))


if __name__ == "__main__":
  unittest.main()

