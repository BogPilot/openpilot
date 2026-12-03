"""comma 4 layout: device gate, element positions and visibility rules (no custom lane-change arrows), the shared three-bar gauge in the comma 4 spot."""
import unittest
from types import SimpleNamespace as NS

from openpilot.selfdrive.ui.onroad.bogpilot import c4_layout as C4
from openpilot.selfdrive.ui.onroad.bogpilot import pedal_gauge3 as G3


def overlap(a, b):
  return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class FakeSM:
  def __init__(self, device_type=None):
    self.seen = {"deviceState": device_type is not None}
    self._ds = NS(deviceType=device_type)

  def __getitem__(self, k):
    return self._ds


class TestGate(unittest.TestCase):
  def test_only_comma4_device_type(self):
    self.assertTrue(C4.is_comma4("mici"))
    for d in ("tici", "tizi", "pc", "unknown", "", None, 3):
      self.assertFalse(C4.is_comma4(d), d)

  def test_device_state_wins_over_hardware(self):
    self.assertTrue(C4.comma4_device(FakeSM("mici"), fallback_device_type="pc"))
    self.assertFalse(C4.comma4_device(FakeSM("tizi"), fallback_device_type="mici"))

  def test_hardware_fallback_before_device_state(self):
    self.assertTrue(C4.comma4_device(FakeSM(None), fallback_device_type="mici"))
    self.assertFalse(C4.comma4_device(FakeSM(None), fallback_device_type="tizi"))

  def test_bad_submaster_fails_to_hardware(self):
    self.assertFalse(C4.comma4_device(object(), fallback_device_type="tici"))


class TestPositions(unittest.TestCase):
  def test_screen(self):
    self.assertEqual((C4.SCREEN_W, C4.SCREEN_H, C4.VIEW_W), (536, 240, 476))

  def test_personality_button(self):
    self.assertEqual(C4.personality_rect(), (8, 192, 48, 232))
    self.assertEqual(C4.personality_tap_rect(), (0, 168, 80, 240))
    r, t = C4.personality_rect(), C4.personality_tap_rect()      # the tap zone surrounds the painted button
    self.assertTrue(t[0] <= r[0] and t[1] <= r[1] and t[2] >= r[2] and t[3] >= r[3])

  def test_gauge_hard_left_above_button(self):
    g = C4.gauge_rect()
    self.assertEqual(g, (8, 112, 48, 188))
    self.assertEqual(g[0], C4.personality_rect()[0])
    gap = C4.personality_rect()[1] - g[3]
    self.assertTrue(0 < gap <= 6, gap)
    bars = C4.gauge_bar_rects()
    self.assertEqual([b[2] - b[0] for b in bars], [12, 12, 12])
    self.assertEqual([bars[1][0] - bars[0][2], bars[2][0] - bars[1][2]], [2, 2])

  def test_record_button_side_panel(self):
    self.assertEqual(C4.record_rect(), (488, 192, 528, 232))
    self.assertGreaterEqual(C4.record_rect()[0], C4.VIEW_W)
    rr, w, dot = C4.record_ring()
    self.assertAlmostEqual(rr, 19.354838, places=5)
    self.assertAlmostEqual(w, 0.967741, places=5)
    self.assertAlmostEqual(dot, 7.6, places=6)

  def test_no_overlaps(self):
    rects = {"pill": C4.PILL, "dm": C4.DM_ICON, "gauge": C4.gauge_rect(), "button": C4.personality_rect(),
             "rec": C4.record_rect()}
    names = list(rects)
    for i, a in enumerate(names):
      for b in names[i + 1:]:
        self.assertFalse(overlap(rects[a], rects[b]), (a, b))
    for k, r in rects.items():
      if k != "rec":
        self.assertLessEqual(r[2], C4.VIEW_W, k)


class TestVisibility(unittest.TestCase):
  def test_no_alert_all_on(self):
    v = C4.visibility(False, False)
    self.assertTrue(v.pill and v.gauge and v.dm and v.leads)

  def test_take_control_hides_constant(self):
    v = C4.visibility(True, True)
    for k in ("pill", "gauge", "dm", "leads"):
      self.assertEqual(getattr(v, k), k not in C4.TAKE_CONTROL_HIDES, k)
    self.assertTrue(v.take_control)

  def test_alerts_hide_the_leads_too(self):
    self.assertFalse(C4.visibility(True, True).leads)
    self.assertFalse(C4.visibility(True, False).leads)
    self.assertTrue(C4.visibility(False, False).leads)
    self.assertEqual(C4.TAKE_CONTROL_HIDES, C4.OTHER_ALERT_HIDES)

  def test_other_alert(self):
    v = C4.visibility(True, False)
    self.assertFalse(v.pill or v.gauge or v.dm or v.leads)


class TestSharedGauge(unittest.TestCase):
  """The comma 4 gauge is the shared pedal_gauge3 gauge (state, colours, painter) in the comma 4 spot."""

  def test_palette_is_the_t4_colours(self):
    P = G3.GAUGE3_PALETTE
    self.assertEqual((P[(G3.BRAKE, G3.DRIVER)], P[(G3.BRAKE, G3.OP)]), ((0xC6, 0x28, 0x28), (0xB5, 0x83, 0x8D)))
    self.assertEqual((P[(G3.REGEN, G3.DRIVER)], P[(G3.REGEN, G3.OP)]), ((0x2E, 0x8B, 0xFF), (0x8F, 0xB3, 0xE0)))
    self.assertEqual((P[(G3.ACCEL, G3.DRIVER)], P[(G3.ACCEL, G3.OP)]), ((0x3D, 0xDC, 0x97), (0x5E, 0x8A, 0x72)))

  def test_shared_bar_split_matches_the_comma4_bars(self):
    bars = [(x, y, x + w, y + h) for x, y, w, h in G3.bar_rects(C4.gauge_xywh())]
    for a, b in zip(bars, C4.gauge_bar_rects(), strict=True):
      for u, v in zip(a, b, strict=True):
        self.assertAlmostEqual(u, v)

  def test_regen_full_scale(self):
    self.assertEqual(G3.regen_full_scale_kw("TESLA_AP1_MODELS"), -55.0)
    self.assertAlmostEqual(G3.gauge_state(0, -27.5, 0, False).regen, 0.5)


if __name__ == "__main__":
  unittest.main()
