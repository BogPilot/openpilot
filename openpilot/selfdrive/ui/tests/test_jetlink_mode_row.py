"""The Jetlink mode picker in both Developer panels (comma 3X list row, comma 4 card): the same words, the same car-off-only rule,
Wi-Fi shown as Wi-Fi, and the rows under it shown for any mode but Off. No window is opened: fonts and textures are stubbed and the taps go
through the row's callbacks, as in test_comma4_menu_parity.py."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pyray as rl

from openpilot.system.ui.lib.application import EXTRA_FONT_CHARS, MousePos, gui_app

ATLAS = set(map(chr, range(32, 127))) | set(EXTRA_FONT_CHARS)
UI = Path(__file__).resolve().parents[1]


def _native_missing() -> str | None:
  try:
    from openpilot.common.params import Params
    Params()
    from openpilot.selfdrive.ui.ui_state import ui_state  # noqa: F401
  except (ImportError, OSError) as e:
    return f"needs built msgq / params ({type(e).__name__})"
  return None


class TestJetlinkModeRow(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.tmp = tempfile.mkdtemp(prefix="jlmode-")
    os.environ["BOGPILOT_PARAMS_DIR"] = os.path.join(cls.tmp, "bp")
    os.environ.setdefault("PARAMS_ROOT", os.path.join(cls.tmp, "params"))
    os.makedirs(os.environ["BOGPILOT_PARAMS_DIR"], exist_ok=True)
    os.makedirs(os.environ["PARAMS_ROOT"], exist_ok=True)
    if not os.path.exists("/sys/firmware/devicetree/base/model"):
      import openpilot.common.hardware.comma.hardware as comma_hw
      comma_hw.get_device_type = lambda: "pc"

  def setUp(self):
    if why := _native_missing():
      self.skipTest(why)
    for name, value in (("font", lambda *a, **k: rl.Font()), ("texture", lambda *a, **k: rl.Texture())):
      p = mock.patch.object(gui_app, name, value)
      p.start()
      self.addCleanup(p.stop)
    from openpilot.common.params import Params
    from openpilot.selfdrive.ui.ui_state import ui_state
    self.params = Params()
    self.ui_state = ui_state
    self.offroad = True
    p = mock.patch.object(ui_state, "is_offroad", lambda: self.offroad)
    p.start()
    self.addCleanup(p.stop)

  def link(self) -> int:
    return int(self.params.get("JetlinkLink") or 0)

  def put(self, value: int) -> None:
    self.params.put("JetlinkLink", value, block=True)

  # ---- comma 3X: [-] [value] [+]
  def panel3x(self):
    from openpilot.selfdrive.ui.layouts.settings.developer import DeveloperLayout
    return DeveloperLayout()

  def tap3x(self, panel, index):
    action = panel._jetlink_mode.action_item
    action.callback(index)   # 0 is -, 1 the value, 2 is +

  def test_3x_row_is_a_picker_not_a_switch(self):
    self.put(0)
    panel = self.panel3x()
    action = panel._jetlink_mode.action_item
    self.assertEqual([b() if callable(b) else b for b in action.buttons][::2], ["-", "+"])
    self.assertEqual(action.buttons[1](), "Off")
    self.assertFalse(hasattr(action, "get_state"))

  def test_3x_plus_and_minus_walk_the_modes(self):
    self.put(0)
    panel = self.panel3x()
    seen = []
    for index in (2, 2, 2, 0, 0, 0):
      self.tap3x(panel, index)
      seen.append((self.link(), panel._jetlink_mode.action_item.buttons[1]()))
    self.assertEqual(seen, [(1, "USB computer or Android"), (2, "iPhone"), (2, "iPhone"),
                            (1, "USB computer or Android"), (0, "Off"), (0, "Off")])

  def test_3x_wifi_shows_as_wifi_and_steps_down_to_iphone(self):
    self.put(3)
    panel = self.panel3x()
    self.assertEqual(panel._jetlink_mode.action_item.buttons[1](), "Wi-Fi")
    self.tap3x(panel, 2)
    self.assertEqual(self.link(), 3)
    self.tap3x(panel, 0)
    self.assertEqual(self.link(), 2)

  def test_3x_row_is_locked_and_refuses_with_the_car_on(self):
    self.put(1)
    self.offroad = False
    panel = self.panel3x()
    self.assertFalse(panel._jetlink_mode.action_item.enabled)
    self.tap3x(panel, 2)
    self.tap3x(panel, 0)
    self.assertEqual(self.link(), 1)

  def test_3x_rows_under_it_follow_any_mode_but_off(self):
    panel = self.panel3x()
    for value, shown in ((0, False), (1, True), (2, True), (3, True), (7, True)):
      self.put(value)
      panel._update_toggles()
      self.assertEqual(panel._jetlink_model.is_visible, shown, value)
      self.assertEqual(panel._jetlink_warp.is_visible, shown, value)
    self.put(0)
    panel._update_toggles()
    self.tap3x(panel, 2)
    self.assertTrue(panel._jetlink_model.is_visible)

  # ---- comma 4: one card, a tap goes to the next mode
  def panel4(self):
    from openpilot.selfdrive.ui.mici.layouts.settings.developer import DeveloperLayoutMici
    return DeveloperLayoutMici()

  def test_4_card_taps_round_off_usb_iphone(self):
    self.put(0)
    panel = self.panel4()
    card = panel._jetlink_mode
    self.assertEqual(card.value, "off")
    seen = []
    for _ in range(4):
      card._handle_mouse_release(MousePos(10, 10))
      seen.append((self.link(), card.value))
    self.assertEqual(seen, [(1, "usb computer or android"), (2, "iphone"), (0, "off"), (1, "usb computer or android")])

  def test_4_wifi_shows_as_wifi_and_a_tap_leaves_it(self):
    self.put(3)
    panel = self.panel4()
    card = panel._jetlink_mode
    self.assertEqual(card.value, "wi-fi")
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual(self.link(), 0)

  def test_4_card_refuses_with_the_car_on_and_is_locked(self):
    self.put(1)
    self.offroad = False
    panel = self.panel4()
    card = panel._jetlink_mode
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual(self.link(), 1)
    self.assertFalse(card.enabled)

  def test_4_rows_under_it_follow_any_mode_but_off(self):
    panel = self.panel4()
    for value, shown in ((0, False), (1, True), (2, True), (3, True)):
      self.put(value)
      panel._update_toggles()
      self.assertEqual(panel._jetlink_model.is_visible, shown, value)
      self.assertEqual(panel._jetlink_warp.is_visible, shown, value)

  def test_every_label_draws_with_the_font_atlas(self):
    from openpilot.selfdrive.ui import jetlink_ui
    for text in (*jetlink_ui.MODE_LABELS.values(), jetlink_ui.HELP, jetlink_ui.TITLE):
      self.assertFalse(set(text) - ATLAS, text)

  def test_the_panels_no_longer_use_a_switch_for_jetlink(self):
    for path in ("layouts/settings/developer.py", "mici/layouts/settings/developer.py"):
      src = (UI / path).read_text()
      self.assertNotIn("set_on(", src, path)
      self.assertIn("ModeRow(", src, path)


if __name__ == "__main__":
  unittest.main()
