"""Offroad home: the Experimental Mode / Chill Mode banner is gone from the right column.

Pure tests (no window): home.py no longer imports or wires the banner, and the Custom Log Upload Stats card, when shown,
starts at the top of the right column. Native tests (RAYLIB_BACKEND=headless): the real HomeLayout initializes and renders
the 3X offroad home screen without drawing the banner, with and without the upload card.
"""
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import raylib_nb as rl


def _fake_device_type():
  # The AGNOS build environment has no device tree; report the comma 3X so the big UI (2160x1080) layout is used.
  if not os.path.exists("/sys/firmware/devicetree/base/model"):
    import openpilot.common.hardware.comma.hardware as comma_hw
    comma_hw.get_device_type = lambda: "tizi"


_fake_device_type()

HOME_SRC = Path(__file__).resolve().parents[1] / "layouts" / "home.py"
BANNER_TEXTS = ("EXPERIMENTAL MODE ON", "CHILL MODE ON")


class TestBannerRemovedFromSource(unittest.TestCase):
  def test_home_layout_has_no_banner_wiring(self):
    source = HOME_SRC.read_text()
    for needle in ("exp_mode_button", "ExperimentalModeButton", "_exp_mode_button", "exp_height", "exp_rect"):
      self.assertNotIn(needle, source)
    # The rest of the offroad home screen is unchanged.
    self.assertIn("self._stats_widget.render(self.left_column_rect)", source)
    self.assertIn("self.update_alert", source)
    self.assertIn("self.offroad_alert", source)


class TestRightColumnGeometry(unittest.TestCase):
  def _home(self, upload_shown, upload_height=420):
    from openpilot.selfdrive.ui.layouts import home
    obj = home.HomeLayout.__new__(home.HomeLayout)
    # 3X big UI, offroad with the sidebar open: content is 2160 - 300 = 1860 wide, 1080 tall.
    obj._rect = rl.Rectangle(300, 0, 1860, 1080)
    obj.update_notif_rect = rl.Rectangle(0, 0, 200, home.HEADER_HEIGHT - 10)
    obj.alert_notif_rect = rl.Rectangle(0, 0, 220, home.HEADER_HEIGHT - 10)
    obj.update_available = False
    obj._update_state()
    obj._upload_card = MagicMock()
    obj._upload_card.refresh.return_value = upload_shown
    obj._upload_card.height.return_value = upload_height
    return home, obj

  def test_columns_do_not_overlap(self):
    home, obj = self._home(False)
    left, right = obj.left_column_rect, obj.right_column_rect
    self.assertEqual(right.width, home.RIGHT_COLUMN_WIDTH)
    self.assertGreaterEqual(right.x, left.x + left.width + home.SPACING)
    self.assertLessEqual(right.x + right.width, obj.content_rect.x + obj.content_rect.width)
    self.assertEqual((right.y, right.height), (left.y, left.height))

  def test_empty_right_column_draws_nothing(self):
    _, obj = self._home(False)
    obj._render_right_column()
    obj._upload_card.render.assert_not_called()
    self.assertFalse(hasattr(obj, "_exp_mode_button"))

  def test_upload_card_starts_at_top_of_right_column(self):
    _, obj = self._home(True)
    obj._render_right_column()
    obj._upload_card.render.assert_called_once()
    rect = obj._upload_card.render.call_args.args[0]
    right = obj.right_column_rect
    self.assertEqual((rect.x, rect.y, rect.width, rect.height), (right.x, right.y, right.width, 420))

  def test_upload_card_is_clipped_to_the_column(self):
    _, obj = self._home(True, upload_height=5000)
    obj._render_right_column()
    rect = obj._upload_card.render.call_args.args[0]
    self.assertEqual(rect.height, obj.right_column_rect.height)


@unittest.skipUnless(os.getenv("RAYLIB_BACKEND") == "headless", "requires authorized native headless render")
class TestHomeNativeRender(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    from openpilot.system.ui.lib.application import gui_app
    gui_app.init_window("BogPilot offroad home render")

  def _render_home(self, upload_shown):
    from openpilot.selfdrive.ui.layouts.home import HomeLayout, HomeLayoutState
    layout = HomeLayout()
    layout.current_state = HomeLayoutState.HOME
    drawn = []
    real_draw_text = rl.draw_text_ex

    def spy(font, text, *args, **kwargs):
      drawn.append(str(text))
      return real_draw_text(font, text, *args, **kwargs)

    with patch.object(layout._upload_card, "refresh", return_value=upload_shown), \
         patch.object(layout._upload_card, "height", return_value=420), \
         patch.object(layout._upload_card, "_render") as card_draw, \
         patch.object(rl, "draw_text_ex", side_effect=spy):
      for _ in range(3):
        rl.begin_drawing()
        try:
          rl.clear_background(rl.BLACK)
          layout.render(rl.Rectangle(300, 0, 1860, 1080))
        finally:
          rl.end_drawing()
      layout.show_event()
      layout._set_state(HomeLayoutState.ALERTS)
      layout._set_state(HomeLayoutState.HOME)
    return layout, drawn, card_draw

  def test_home_renders_without_banner(self):
    layout, drawn, card_draw = self._render_home(False)
    self.assertFalse(hasattr(layout, "_exp_mode_button"))
    for text in drawn:
      for banner in BANNER_TEXTS:
        self.assertNotIn(banner, text.upper())
    self.assertTrue(any(t.startswith("BogPilot") for t in drawn), drawn)
    card_draw.assert_not_called()

  def test_home_renders_with_upload_card_at_top(self):
    layout, drawn, card_draw = self._render_home(True)
    for text in drawn:
      for banner in BANNER_TEXTS:
        self.assertNotIn(banner, text.upper())
    self.assertTrue(card_draw.called)
    rect = card_draw.call_args.args[0]
    self.assertEqual((rect.x, rect.y), (layout.right_column_rect.x, layout.right_column_rect.y))


if __name__ == "__main__":
  unittest.main()
