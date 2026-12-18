"""Developer > BogPilot Log Upload: labels, choices, gating, and the comma 3X rows / comma 4 cards when the real raylib
UI imports (run in the headless raylib venv, like the other native UI tests)."""
import os
import time
from pathlib import Path

import pytest

from openpilot.system.bogpilot.log_upload import common as C

OP = Path(__file__).resolve().parents[3]


@pytest.fixture
def env(tmp_path, monkeypatch):
  for k, v in {"BOGPILOT_UPLOAD_ROOT": "up", "BOGPILOT_UPLOAD_STATUS": "st.json", "BOGPILOT_UPLOAD_LOG_ROOT": "realdata",
               "BOGPILOT_ERROR_LOGS": "error_logs", "BOGPILOT_PARAMS_DIR": "pb"}.items():
    monkeypatch.setenv(k, str(tmp_path / v))
  (tmp_path / "realdata").mkdir()
  return tmp_path


def _seg(root, name, size, mtime):
  d = root / name
  d.mkdir()
  (d / "rlog.zst").write_bytes(b"x" * size)
  os.utime(d / "rlog.zst", (mtime, mtime))


def test_labels_and_options(env):
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  t = time.mktime((2026, 11, 16, 20, 15, 0, 0, 0, -1))
  _seg(env / "realdata", "0000000a--abcdef0123--0", 9_000_000, t)
  _seg(env / "realdata", "0000000a--abcdef0123--1", 9_500_000, t + 60)
  routes = C.group_routes(C.list_segments())
  opts = L.route_options(routes)
  (label,) = opts
  assert "2 min" in label and "18.5 MB" in label and "Nov 16" in label
  segs = L.segment_options(opts[label])
  assert list(segs) == [f"Part 0  -  {C.fmt_time(t - 60)}  -  9.0 MB", f"Part 1  -  {C.fmt_time(t)}  -  9.5 MB"]
  assert L.WHAT_OPTIONS == ("Error logs", "All rlogs", "One rlog")
  assert [L.WHAT_TO_KIND[o] for o in L.WHAT_OPTIONS] == ["errorlogs", "all_rlogs", "rlog"]
  txt = L.all_rlogs_confirm_text(C.list_segments())
  assert "2 one-minute parts" in txt and "18.5 MB" in txt
  assert "No Logging is on" in L.all_rlogs_confirm_text([], no_logging=True)


def test_status_and_link_text():
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  assert L.status_text({}).startswith("Not running")
  s = L.status_text({"state": "uploading", "message": "Uploading 2/5", "items_total": 5, "items_done": 1, "item_progress": 0.42})
  assert s == "Uploading 2/5  -  1/5 sent  -  42 % of this part"
  assert L.link_text(None) == "Not linked" and L.link_text({"label": "tester-2"}) == "Linked as tester-2"


def test_section_wording_and_developer_wiring_on_both_devices():
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  assert L.SECTION_TITLE == "BogPilot Log Upload" and not hasattr(L, "DEBUG_LABEL")
  src = (OP / "selfdrive/ui/layouts/settings/developer.py").read_text()
  assert "LogUploadSection" in src and "*self._log_upload.items" in src
  assert "self._log_upload.update_visibility()" in src
  mici = (OP / "selfdrive/ui/mici/layouts/settings/developer.py").read_text()
  assert "LogUploadPageMici()" in mici and "self._log_upload_btn," in mici


def test_no_debug_branch_wording_left():
  files = [*(OP / "system/bogpilot/log_upload").glob("*.py"), OP / "selfdrive/ui/bogpilot/log_upload_logic.py",
           OP / "selfdrive/ui/bogpilot/log_upload_panel.py", OP / "selfdrive/ui/mici/layouts/settings/bogpilot/log_upload_page.py",
           OP / "selfdrive/ui/layouts/settings/developer.py", OP / "system/manager/process_config.py",
           OP.parent / "docs/tesla/DIVERGENCES_log_upload.md", OP.parent / "README.md"]
  for f in files:
    text = f.read_text().lower()
    assert "debug branch" not in text and "bogpilot-tesla-debug" not in text, f


def _real_ui():
  try:
    import pyray  # noqa: F401
    import openpilot.system.ui.widgets.list_view  # noqa: F401
    return True
  except Exception:
    return False


@pytest.mark.skipif(not _real_ui(), reason="real raylib UI stack not importable here")
def test_panel_glue(env, monkeypatch):
  from openpilot.selfdrive.ui.tests.test_bogpilot_developer_rows import native_window
  native_window("log upload rows")     # the 3X rows load their fonts when they are built
  from openpilot.selfdrive.ui.bogpilot import log_upload_panel as P
  from openpilot.system.ui.widgets import DialogResult
  pushed = []
  monkeypatch.setattr(P.gui_app, "push_widget", lambda w: pushed.append(w))
  monkeypatch.setattr(P.gui_app, "pop_widget", lambda: None)
  sec = P.LogUploadSection()
  assert len(sec.items) == 5
  assert sec.enable_item.action_item.get_state() is False and not sec.link_item.is_visible
  sec._on_enable(True)
  assert C.enabled() and sec.link_item.is_visible and sec.status_item.is_visible
  # link: keyboard -> request file
  sec._on_link()
  assert pushed[-1] is sec._keyboard
  monkeypatch.setattr(type(sec._keyboard), "text", property(lambda self: "ABCD-2345"))
  sec._on_invite(DialogResult.CONFIRM)
  assert C.read_json(C.link_request_path())["invite_code"] == "ABCD2345"
  # one rlog: what -> drive -> part -> queue
  _seg(env / "realdata", "0000000a--abcdef0123--0", 1000, time.time())
  sec._on_upload()
  what = pushed[-1]
  what.selection = "One rlog"
  what._callback(DialogResult.CONFIRM)
  drive = pushed[-1]
  drive.selection = drive.options[0]
  drive._callback(DialogResult.CONFIRM)
  part = pushed[-1]
  part.selection = part.options[0]
  part._callback(DialogResult.CONFIRM)
  assert C.read_json(C.queue_path())["segments"] == ["0000000a--abcdef0123--0"]
  # pause / cancel
  sec._on_pause()
  assert C.pause_path().exists()
  sec._on_pause()
  assert not C.pause_path().exists()
  sec._on_cancel()
  pushed[-1]._callback(DialogResult.CONFIRM)
  assert C.cancel_path().exists()
  sec._on_enable(False)
  assert not C.enabled() and not sec.upload_item.is_visible


@pytest.mark.skipif(not _real_ui(), reason="real raylib UI stack not importable here")
def test_comma4_cards_match_the_3x_rows(env, monkeypatch):
  from openpilot.selfdrive.ui.tests.test_bogpilot_developer_rows import native_window
  native_window("log upload cards")
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.selfdrive.ui.bogpilot import row_model as rm
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import mici_title
  pushed = []
  monkeypatch.setattr(gui_app, "push_widget", lambda w: pushed.append(w))
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot import dialogs
  monkeypatch.setattr(dialogs, "_installed", False)
  monkeypatch.setattr(gui_app, "big_ui", lambda: False)
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.log_upload_page import LogUploadPageMici
  page = LogUploadPageMici()
  rows = page.rows
  # same rows, same order, same kinds as the 3X Developer panel
  assert [r.kind for r in rows] == [rm.TOGGLE, rm.BUTTON, rm.BUTTON, rm.DUAL, rm.INFO]
  assert [r.title() for r in rows] == [i.title for i in page.section.items]
  assert len(page.cards) == 1 + 1 + 1 + 1 + 2 + 1
  assert page.cards[1].text == mici_title(rows[0].title())
  # off: only the header and the switch show
  assert [bool(c.is_visible) for c in page.cards] == [True, True, False, False, False, False, False]
  assert rows[0].toggle() and C.enabled()
  assert all(bool(c.is_visible) for c in page.cards[:3]) and page.cards[-1].is_visible
  # Link opens the comma 4 keyboard page for the invite code (the 3X keyboard's handler gets the text)
  rows[1].press()
  from openpilot.selfdrive.ui.mici.widgets.dialog import BigInputDialog
  assert isinstance(pushed[-1], BigInputDialog)
  from openpilot.system.ui.widgets import DialogResult
  monkeypatch.setattr(type(page.section._keyboard), "text", property(lambda self: "ABCD-2345"))
  page.section._on_invite(DialogResult.CONFIRM)
  assert C.read_json(C.link_request_path())["invite_code"] == "ABCD2345"
  assert rows[0].toggle() and not C.enabled()
  assert [bool(c.is_visible) for c in page.cards][2:] == [False] * 5


def test_return_to_developer_restores_settings_panel_offroad(monkeypatch):
  """Regression: after tapping Upload on comma 3X, always return to Settings > Developer (not off-road Home)."""
  import sys
  import types
  from enum import IntEnum

  # Exercise LogUploadSection._return_to_developer without requiring a display/pyray window.
  opened = []

  class FakePanelType(IntEnum):
    DEVELOPER = 5

  class FakeRoot:
    def open_settings(self, panel):
      opened.append(panel)

  fake_settings_mod = types.ModuleType("openpilot.selfdrive.ui.layouts.settings.settings")
  fake_settings_mod.PanelType = FakePanelType
  monkeypatch.setitem(sys.modules, "openpilot.selfdrive.ui.layouts.settings.settings", fake_settings_mod)

  src = (OP / "selfdrive/ui/bogpilot/log_upload_panel.py").read_text()
  assert "def _return_to_developer" in src
  assert "root.open_settings(PanelType.DEVELOPER)" in src
  # Extract and run the real method body against stubbed gui_app / ui_state
  import ast
  tree = ast.parse(src)
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "LogUploadSection")
  fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_return_to_developer")
  mod = ast.Module(body=[fn], type_ignores=[])
  ast.fix_missing_locations(mod)

  fake_gui = types.SimpleNamespace(_nav_stack=[FakeRoot()], big_ui=lambda: True)
  fake_ui = types.SimpleNamespace(started=False)
  ns = {"gui_app": fake_gui, "ui_state": fake_ui}
  exec(compile(mod, str(OP / "selfdrive/ui/bogpilot/log_upload_panel.py"), "exec"), ns)

  sec = types.SimpleNamespace(_status_cache=(123.0, {"state": "idle"}))
  ns["_return_to_developer"](sec)
  assert opened == [FakePanelType.DEVELOPER]
  assert sec._status_cache == (0.0, {})

  # Onroad: must not yank the driver out of onroad view
  opened.clear()
  fake_ui.started = True
  ns["_return_to_developer"](sec)
  assert opened == []

  # comma 4 (small UI): nav stack already pops back to LogUploadPageMici
  fake_ui.started = False
  fake_gui.big_ui = lambda: False
  ns["_return_to_developer"](sec)
  assert opened == []
