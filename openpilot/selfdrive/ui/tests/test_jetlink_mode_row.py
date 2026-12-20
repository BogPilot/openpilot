"""The Jetlink mode picker in both Developer panels (comma 3X list row, comma 4 card): the same words, the same car-off-only rule,
Wi-Fi shown as Wi-Fi, and the rows under it shown for any mode but Off. No window is opened: fonts and textures are stubbed and the taps go
through the row's callbacks, as in test_comma4_menu_parity.py."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import raylib_nb as rl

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
    self.engaged = False
    self.prompts = []
    p = mock.patch.object(ui_state, "is_offroad", lambda: self.offroad)
    p.start()
    self.addCleanup(p.stop)
    from openpilot.selfdrive.ui.bogpilot import onroad_policy
    self.policy = onroad_policy
    onroad_policy.set_state(onroad_policy.DriveState(started=lambda: not self.offroad, parked=lambda: False,
                                                     engaged=lambda: self.engaged))
    onroad_policy.set_prompt_ui(self.prompts.append)
    onroad_policy.new_visit()
    self.addCleanup(onroad_policy.set_state, None)
    self.addCleanup(onroad_policy.set_prompt_ui, None)
    self.addCleanup(onroad_policy.new_visit)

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
    self.assertEqual([b() if callable(b) else b for b in action.buttons][::2], ["\u2212", "+"])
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

  def test_3x_row_works_with_the_car_on_and_prompts_once(self):
    self.put(1)
    self.offroad = False
    panel = self.panel3x()
    self.assertTrue(panel._jetlink_mode.action_item.enabled)
    self.tap3x(panel, 2)                      # USB computer or Android to iPhone: saved, prompt deferred
    self.assertEqual(self.link(), 2)
    self.assertEqual(self.prompts, [])
    self.tap3x(panel, 0)                      # back to USB before leaving: net change cancelled
    self.assertEqual(self.link(), 1)
    panel.hide_event()
    self.assertEqual(self.prompts, [])
    panel.show_event()                        # a new visit with a net change prompts once on exit
    self.tap3x(panel, 2)
    self.assertEqual(self.prompts, [])
    panel.hide_event()
    self.assertEqual(self.prompts, ["jetlink_developer"])

  def test_3x_no_prompt_with_the_car_off(self):
    self.put(0)
    panel = self.panel3x()
    self.tap3x(panel, 2)
    self.assertEqual((self.link(), self.prompts), (1, []))

  def test_3x_engaged_cannot_turn_the_link_on_or_off_and_says_why(self):
    self.put(0)
    self.offroad = False
    self.engaged = True
    panel = self.panel3x()
    self.tap3x(panel, 2)
    self.assertEqual(self.link(), 0)
    self.assertEqual(self.prompts, [])
    note = panel._jetlink_note
    self.assertTrue(note.is_visible)
    self.assertEqual(note.action_item.text, "Disengage first")
    self.engaged = False
    panel._update_toggles()                   # the panel reopens: the refusal is forgotten
    self.assertEqual(note.action_item.text, "After restart")
    self.tap3x(panel, 2)
    self.assertEqual(self.link(), 1)

  def test_3x_engaged_can_still_switch_between_usb_and_iphone(self):
    self.put(1)
    self.offroad = False
    self.engaged = True
    panel = self.panel3x()
    self.tap3x(panel, 2)
    self.assertEqual(self.link(), 2)
    self.tap3x(panel, 0)                      # iPhone to USB is allowed, USB to Off is not
    self.assertEqual(self.link(), 1)
    self.tap3x(panel, 0)
    self.assertEqual(self.link(), 1)

  def test_3x_note_is_only_there_with_the_car_on(self):
    self.put(1)
    panel = self.panel3x()
    self.assertFalse(panel._jetlink_note.is_visible)
    self.offroad = False
    self.assertTrue(panel._jetlink_note.is_visible)
    self.assertEqual(panel._jetlink_note.action_item.text, "After restart")

  def test_3x_early_warp_is_open_with_the_car_on_and_prompts(self):
    self.put(1)
    self.offroad = False
    panel = self.panel3x()
    self.assertTrue(panel._jetlink_warp.action_item.enabled)
    panel._on_jetlink_warp(False)             # what the toggle calls: deferred until leaving
    self.assertFalse(self.params.get_bool("JetlinkEarlyWarp"))
    self.assertEqual(self.prompts, [])
    panel.hide_event()
    self.assertEqual(self.prompts, ["jetlink_developer"])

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
      # Buffered in memory while tapping: param is NOT written mid-tap
      seen.append((self.link(), card.value))
    self.assertEqual(seen, [(0, "usb computer or android"), (0, "iphone"), (0, "off"), (0, "usb computer or android")])
    panel.hide_event()
    self.assertEqual(self.link(), 1)

  def test_4_wifi_shows_as_wifi_and_a_tap_leaves_it(self):
    self.put(3)
    panel = self.panel4()
    card = panel._jetlink_mode
    self.assertEqual(card.value, "wi-fi")
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual((self.link(), card.value), (3, "off"))
    panel.hide_event()
    self.assertEqual(self.link(), 0)

  def test_4_card_works_with_the_car_on_and_prompts_once(self):
    self.put(1)
    self.offroad = False
    panel = self.panel4()
    card = panel._jetlink_mode
    self.assertTrue(card.enabled)
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual((self.link(), card.value), (1, "iphone"))   # deferred until Back
    self.assertEqual(self.prompts, [])
    self.assertTrue(panel._jetlink_note.is_visible)
    self.assertTrue(panel._jetlink_warp.enabled)
    panel.hide_event()
    self.assertEqual(self.link(), 2)
    self.assertEqual(self.prompts, ["jetlink_developer"])

  def test_4_cycling_through_off_does_not_write_off_and_cycling_back_writes_nothing(self):
    self.put(2)
    self.offroad = False
    panel = self.panel4()
    card = panel._jetlink_mode
    # iPhone -> Off -> USB: never writes Off mid-tap; commits USB on Back and prompts once
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual((self.link(), card.value, self.prompts), (2, "off", []))
    card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual((self.link(), card.value, self.prompts), (2, "usb computer or android", []))
    panel.hide_event()
    self.assertEqual((self.link(), self.prompts), (1, ["jetlink_developer"]))
    # New visit: USB -> iPhone -> Off -> USB (back to original): writes nothing and does NOT prompt
    panel.show_event()
    for _ in range(3):
      card._handle_mouse_release(MousePos(10, 10))
    self.assertEqual(card.value, "usb computer or android")
    panel.hide_event()
    self.assertEqual((self.link(), self.prompts), (1, ["jetlink_developer"]))

  def test_4_engaged_card_refuses_off_and_says_why(self):
    self.put(2)
    self.offroad = False
    self.engaged = True
    panel = self.panel4()
    card = panel._jetlink_mode
    card._handle_mouse_release(MousePos(10, 10))      # iPhone to Off (buffered)
    self.assertEqual((self.link(), card.value, self.prompts), (2, "off", []))
    panel.hide_event()                                # commit refuses Off while engaged
    self.assertEqual((self.link(), self.prompts), (2, []))
    panel._update_state()
    self.assertIn("disengage", panel._jetlink_note._sub_label.text)

  def test_4_engaged_card_can_cycle_past_off_from_iphone_to_usb(self):
    self.put(2)
    self.offroad = False
    self.engaged = True
    panel = self.panel4()
    card = panel._jetlink_mode
    card._handle_mouse_release(MousePos(10, 10))      # iPhone -> Off (buffered)
    card._handle_mouse_release(MousePos(10, 10))      # Off -> USB (buffered)
    self.assertEqual((self.link(), card.value), (2, "usb computer or android"))
    panel.hide_event()                                # net iPhone -> USB keeps port held: allowed while engaged
    self.assertEqual((self.link(), self.prompts), (1, ["jetlink_developer"]))

  def test_4_note_is_only_there_with_the_car_on(self):
    self.put(1)
    panel = self.panel4()
    self.assertFalse(panel._jetlink_note.is_visible)
    self.offroad = False
    self.assertTrue(panel._jetlink_note.is_visible)

  def test_4_rows_under_it_follow_any_mode_but_off(self):
    panel = self.panel4()
    for value, shown in ((0, False), (1, True), (2, True), (3, True)):
      self.put(value)
      panel._update_toggles()
      self.assertEqual(panel._jetlink_model.is_visible, shown, value)
      self.assertEqual(panel._jetlink_warp.is_visible, shown, value)

  def test_every_label_draws_with_the_font_atlas(self):
    from openpilot.selfdrive.ui import jetlink_ui
    for text in (*jetlink_ui.MODE_LABELS.values(), jetlink_ui.HELP, jetlink_ui.TITLE, jetlink_ui.ONROAD_SHORT,
                 jetlink_ui.ONROAD_DETAIL, jetlink_ui.ENGAGED_DETAIL, jetlink_ui.ENGAGED_REFUSAL, "Jetlink change"):
      self.assertFalse(set(text) - ATLAS, text)

  def test_the_panels_no_longer_use_a_switch_for_jetlink(self):
    for path in ("layouts/settings/developer.py", "mici/layouts/settings/developer.py"):
      src = (UI / path).read_text()
      self.assertNotIn("set_on(", src, path)
      self.assertIn("ModeRow(", src, path)


if __name__ == "__main__":
  unittest.main()
