"""Sidebar show / hide on the comma 3X: the road view always comes up full width (a drive starts, or back from settings / menus);
a tap on empty screen space opens the sidebar and it stays open until the next tap or until the driving view is left; offroad
it is always shown; a timeout that finds the driving view already up leaves it alone. Nothing is saved: a stale Sidebar param
from an earlier build is ignored."""
import inspect
import unittest
from types import SimpleNamespace


class FakeSidebar:
  def __init__(self, visible=False):
    self.is_visible = visible

  def set_visible(self, visible):
    self.is_visible = bool(visible)


class FakeParams:
  """What a build before this one would find: the driver had left the sidebar up (Sidebar saved True). Nothing reads or writes it now."""

  def __init__(self, **saved):
    self.saved = dict(saved)
    self.writes = []

  def get_bool(self, key):
    return bool(self.saved.get(key, False))

  def put_bool(self, key, value):
    self.writes.append((key, bool(value)))
    self.saved[key] = bool(value)


class Calls:
  def __init__(self):
    self.log = []


def layout(mode=None, sidebar_visible=False):
  from openpilot.selfdrive.ui.layouts import main as M
  main = M.MainLayout.__new__(M.MainLayout)
  main._sidebar = FakeSidebar(sidebar_visible)
  main._params = FakeParams(Sidebar=True)
  main._current_mode = mode
  main.calls = Calls()
  main._layouts = {state: SimpleNamespace(hide_event=lambda s=state: main.calls.log.append(("hide", s)),
                                          show_event=lambda s=state: main.calls.log.append(("show", s))) for state in M.MainState}
  main._layouts[M.MainState.SETTINGS].set_current_panel = lambda panel: main.calls.log.append(("panel", panel))
  return M, main


class TestSidebarVisibility(unittest.TestCase):
  def setUp(self):
    from openpilot.selfdrive.ui.layouts import main as M
    self.M = M
    self._ui_state = M.ui_state
    self.addCleanup(lambda: setattr(M, "ui_state", self._ui_state))

  def state(self, started, body=False, ignition=None):
    self.M.ui_state = SimpleNamespace(started=started, is_body=body, ignition=started if ignition is None else ignition)

  def test_tap_toggles_the_sidebar_each_time(self):
    M, main = layout(None, sidebar_visible=False)
    main._on_onroad_clicked()
    self.assertTrue(main._sidebar.is_visible)
    main._on_onroad_clicked()
    self.assertFalse(main._sidebar.is_visible)

  def test_a_drive_starting_lands_full_width(self):
    M, main = layout(None)
    main._current_mode = M.MainState.HOME
    main._sidebar.set_visible(True)          # offroad home shows it
    self.state(started=True)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)
    self.assertEqual(main._current_mode, M.MainState.ONROAD)

  def test_coming_back_from_settings_lands_full_width(self):
    M, main = layout(None)
    main._current_mode = M.MainState.SETTINGS
    self.state(started=True)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)
    self.assertEqual(main._current_mode, M.MainState.ONROAD)

  def test_a_stale_saved_sidebar_param_is_ignored(self):
    """Builds before this one saved the tap as the Sidebar param and restored it onroad; nothing reads it now."""
    src = inspect.getsource(self.M)
    self.assertFalse('"Sidebar"' in src or "Params" in src)
    self.assertFalse(hasattr(self.M.MainLayout, "_saved_sidebar"))
    M, main = layout(None)
    self.assertTrue(main._params.saved["Sidebar"])
    main._current_mode = M.MainState.HOME
    self.state(started=True)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)
    main._on_onroad_clicked()
    self.assertEqual(main._params.writes, [])

  def test_a_tap_keeps_the_sidebar_up_through_timeouts_while_onroad(self):
    M, main = layout(None)
    main._current_mode = M.MainState.ONROAD
    self.state(started=True)
    main._on_onroad_clicked()
    self.assertTrue(main._sidebar.is_visible)
    for _ in range(5):                       # interactive timeouts, repeated engage / disengage updates
      main._set_mode_for_state()
      self.assertTrue(main._sidebar.is_visible)
    main._on_onroad_clicked()
    self.assertFalse(main._sidebar.is_visible)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)

  def test_a_timeout_while_already_onroad_does_not_change_the_sidebar(self):
    M, main = layout(None, sidebar_visible=False)
    main._current_mode = M.MainState.ONROAD
    self.state(started=True)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)
    main._sidebar.set_visible(True)
    main._set_mode_for_state()
    self.assertTrue(main._sidebar.is_visible)

  def test_opening_settings_hides_it_and_coming_back_does_not_restore_it(self):
    M, main = layout(None)
    main._current_mode = M.MainState.ONROAD
    self.state(started=True)
    main._on_onroad_clicked()                # driver keeps it up
    self.assertTrue(main._sidebar.is_visible)
    main.open_settings(M.PanelType.DEVICE)
    self.assertEqual(main._current_mode, M.MainState.SETTINGS)
    self.assertFalse(main._sidebar.is_visible)
    main._set_mode_for_state()               # settings closed, or the interactive timeout while in settings
    self.assertEqual(main._current_mode, M.MainState.ONROAD)
    self.assertFalse(main._sidebar.is_visible)

  def test_offroad_always_shows_it(self):
    for mode_name in ("ONROAD", "SETTINGS", "HOME"):
      M, main = layout(None)
      main._current_mode = getattr(M.MainState, mode_name)
      main._sidebar.set_visible(False)
      self.state(started=False)
      main._set_mode_for_state()
      self.assertTrue(main._sidebar.is_visible, mode_name)
      self.assertEqual(main._current_mode, M.MainState.HOME)

  def test_full_sequence_of_a_day(self):
    M, main = layout(None)
    main._current_mode = M.MainState.HOME
    main._sidebar.set_visible(True)
    seen = []
    def step(started):
      self.state(started=started)
      main._set_mode_for_state()
      seen.append((main._current_mode.name, main._sidebar.is_visible))
    step(False)                              # offroad home
    step(True)                               # ignition: road view, full width
    main._on_onroad_clicked(); seen.append(("tap", main._sidebar.is_visible))
    main.open_settings(M.PanelType.TOGGLES); seen.append((main._current_mode.name, main._sidebar.is_visible))
    step(True)                               # back from settings
    main._on_onroad_clicked(); seen.append(("tap", main._sidebar.is_visible))
    step(False)                              # ignition off
    step(True)                               # next drive
    self.assertEqual(seen, [("HOME", True), ("ONROAD", False), ("tap", True), ("SETTINGS", False), ("ONROAD", False),
                            ("tap", True), ("HOME", True), ("ONROAD", False)])
    self.assertEqual(main._params.writes, [])

  def test_ignition_flicker_never_leaves_it_open_onroad(self):
    M, main = layout(None)
    main._current_mode = M.MainState.ONROAD
    self.state(started=True)
    main._on_onroad_clicked()
    for started in (False, True, False, True):
      self.state(started=started)
      main._set_mode_for_state()
    self.assertEqual(main._current_mode, M.MainState.ONROAD)
    self.assertFalse(main._sidebar.is_visible)

  def test_body_home_is_unchanged(self):
    M, main = layout(None)
    main._current_mode = M.MainState.ONROAD
    self.state(started=True, body=True, ignition=False)
    main._set_mode_for_state()
    self.assertEqual(main._current_mode, M.MainState.HOME)
    self.assertTrue(main._sidebar.is_visible)         # shown while the body is off
    self.state(started=True, body=True, ignition=True)
    main._set_mode_for_state()
    self.assertFalse(main._sidebar.is_visible)        # hidden with the ignition on

  def test_content_rect_is_full_width_when_collapsed_and_shifted_when_open(self):
    import raylib_nb as rl
    M, main = layout(None)
    main._rect = rl.Rectangle(0, 0, 2160, 1080)
    main._sidebar_rect = rl.Rectangle(0, 0, 0, 0)
    main._content_rect = rl.Rectangle(0, 0, 0, 0)
    main._sidebar.set_visible(False)
    main._update_layout_rects()
    self.assertEqual((main._content_rect.x, main._content_rect.width), (0, 2160))
    main._sidebar.set_visible(True)
    main._update_layout_rects()
    self.assertEqual((main._content_rect.x, main._content_rect.width), (M.SIDEBAR_WIDTH, 2160 - M.SIDEBAR_WIDTH))
    self.assertEqual(main._sidebar_rect.width, M.SIDEBAR_WIDTH)

  def test_comma_4_layout_has_no_sidebar_state(self):
    from openpilot.selfdrive.ui.mici.layouts import main as mici_main
    src = inspect.getsource(mici_main).lower().replace("developer", "")
    self.assertFalse("sidebar" in src)


if __name__ == "__main__":
  unittest.main()

