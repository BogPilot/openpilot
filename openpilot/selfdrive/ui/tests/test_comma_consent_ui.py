"""The comma connect upload prompt and Device rows (comma 3X and comma 4): wording, state from memory, the stored
answer, re-asking on a new account, and the real raylib widgets when they import (headless venv). Made-up accounts."""
import threading
import types
from pathlib import Path

import pytest

from openpilot.system.manager import comma_consent as C

OP = Path(__file__).resolve().parents[3]
EMAIL_A = "driver-a@example.invalid"
ACCOUNT_A = C.account_id("google_synthetic000a", EMAIL_A)
ACCOUNT_B = C.account_id("apple_synthetic000b", "driver-b@example.invalid")


@pytest.fixture
def env(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path / "params_bogpilot"))
  monkeypatch.setenv("BOGPILOT_COMMA_ACCOUNT_PATH", str(tmp_path / "shm" / "bogpilot_comma_account"))
  return tmp_path


class FakePrime:
  def __init__(self, paired=True, account=ACCOUNT_A, label=EMAIL_A):
    self.paired, self.account, self.label = paired, account, label

  def is_paired(self):
    return self.paired

  def get_account_id(self):
    return self.account if self.paired else None

  def get_pairing_account(self):
    return self.label


def K_STATUS_KEYS():
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  assert set(K.STATUS) == set(K.STATUS_SHORT)
  return K.STATUS


def _ctrl(prime):
  from openpilot.selfdrive.ui.bogpilot.comma_consent import ConsentController
  return ConsentController(prime)


def test_prompt_wording():
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  assert K.ALLOW_TEXT == "Allow uploads to this account" and K.DENY_TEXT == "Don't upload"
  lines = K.prompt_lines(EMAIL_A)
  assert EMAIL_A in lines[0] and "until you choose" in lines[1] and "Device settings" in lines[2]
  html = K.prompt_html("a<b>c@example.invalid")
  assert "<b>" not in html and "abc@example.invalid" in html   # the account name is shown as text, never as markup
  assert "&" not in html                                        # the renderer shows entities as typed
  for text in [K.TITLE, K.ROW_TITLE, K.ROW_DESCRIPTION, *lines, *K.STATUS.values(), *K.STATUS_SHORT.values()]:
    assert "\u2212" not in text and " -" not in text and "- " not in text   # no minus signs to render


def test_unpaired_never_prompts(env):
  ctrl = _ctrl(FakePrime(paired=False))
  assert ctrl.state() == C.UNPAIRED and ctrl.status_text() == "Not paired" and not ctrl.wants_prompt(False)
  assert not ctrl.choose(True) and C.read_choice() is None


def test_paired_without_an_answer_prompts_once_offroad(env):
  ctrl = _ctrl(FakePrime())
  assert ctrl.state() == C.ASK and ctrl.status_text() == "Waiting for your choice"
  assert not ctrl.wants_prompt(True)          # never while driving
  assert ctrl.wants_prompt(False)
  ctrl.mark_prompted()
  assert not ctrl.wants_prompt(False)         # once per account per run; the Device page row reopens it


def test_waiting_for_the_account(env):
  ctrl = _ctrl(FakePrime(account=None))
  assert ctrl.state() == C.WAITING and not ctrl.wants_prompt(False) and not ctrl.choose(True)


def test_allow_and_dont_upload_are_stored_for_this_account(env):
  ctrl = _ctrl(FakePrime())
  assert ctrl.choose(True) and C.read_choice() == (C.ALLOW, ACCOUNT_A) and ctrl.state() == C.ALLOWED
  assert ctrl.status_text() == "Allowed" and not ctrl.wants_prompt(False)
  assert ctrl.choose(False) and C.read_choice() == (C.DENY, ACCOUNT_A) and ctrl.state() == C.DECLINED
  assert ctrl.status_text() == "Off" and ctrl.short_status_text() == "off" and not ctrl.wants_prompt(False)
  assert set(K_STATUS_KEYS()) == {C.UNPAIRED, C.WAITING, C.ASK, C.ALLOWED, C.DECLINED}
  assert _ctrl(FakePrime()).state() == C.DECLINED   # a new run reads the stored answer once


def test_pairing_changed_asks_again(env):
  prime = FakePrime()
  ctrl = _ctrl(prime)
  ctrl.choose(True)
  prime.account, prime.label = ACCOUNT_B, "driver-b@example.invalid"
  assert ctrl.state() == C.ASK and ctrl.wants_prompt(False)


def test_state_is_from_memory(env, monkeypatch):
  ctrl = _ctrl(FakePrime())
  monkeypatch.setattr(C, "read_choice", lambda: pytest.fail("the UI must not re-read the answer each frame"))
  monkeypatch.setattr(C, "current_account", lambda: pytest.fail("the UI keeps the account in memory"))
  for _ in range(3):
    ctrl.state(), ctrl.status_text(), ctrl.wants_prompt(False)


# ---- PrimeState: the account comes from the existing account lookup --------------------------------------------------

def _prime_state(monkeypatch, prime_type, reply):
  from openpilot.selfdrive.ui.lib import prime_state as P
  ps = P.PrimeState.__new__(P.PrimeState)
  ps._lock = threading.Lock()
  ps.prime_type = prime_type
  ps._pairing_provider, ps._pairing_email, ps._account_id = None, None, None
  store = {"DongleId": "synthetic-id"}
  ps._params = types.SimpleNamespace(get=store.get, put=store.__setitem__, remove=lambda k: store.pop(k, None))
  ps._session, ps._running, ps._thread = None, False, None
  calls = []

  def api_get(endpoint, **kw):
    calls.append(endpoint)
    return types.SimpleNamespace(status_code=200, json=lambda: reply)
  monkeypatch.setattr(P, "api_get", api_get)
  monkeypatch.setattr(P, "get_token", lambda dongle_id: "token")
  monkeypatch.setattr(P, "set_offroad_alert", lambda *a, **k: None)
  return P, ps, calls


def test_account_lookup_names_the_account(env, monkeypatch):
  P, ps, calls = _prime_state(monkeypatch, 0, {"user_id": "google_synthetic000a", "email": EMAIL_A})
  ps._fetch_pairing_provider()
  assert len(calls) == 1 and calls[0].startswith("v1/devices/synthetic-id/")   # the same single request as stock
  assert ps.get_account_id() == ACCOUNT_A and C.current_account() == ACCOUNT_A
  assert EMAIL_A not in C.account_path().read_text()         # only the one-way identity is written
  ps.set_type(P.PrimeType.UNPAIRED)
  assert ps.get_account_id() is None and C.current_account() is None


def test_account_lookup_while_unpaired_names_nothing(env, monkeypatch):
  P, ps, _ = _prime_state(monkeypatch, -1, {"user_id": "google_synthetic000a", "email": EMAIL_A})
  ps._fetch_pairing_provider()
  assert ps.get_account_id() is None and C.current_account() is None


def test_account_lookup_runs_once_until_allowed(env, monkeypatch):
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  P, ps, calls = _prime_state(monkeypatch, 0, {"user_id": "google_synthetic000a", "email": EMAIL_A})
  monkeypatch.setattr(K, "_controller", K.ConsentController(ps))
  assert ps._account_lookup_wanted()                 # paired, account not named yet this run
  ps._fetch_pairing_provider()
  assert not ps._account_lookup_wanted()             # named, not allowed: no more lookups
  K.controller().choose(False)
  assert not ps._account_lookup_wanted()             # Don't upload: none either
  K.controller().choose(True)
  assert ps._account_lookup_wanted()                 # allowed: stock refresh
  ps.set_type(P.PrimeType.UNPAIRED)
  assert not ps._account_lookup_wanted()             # unpaired: nothing to look up
  ps.set_type(P.PrimeType.NONE)
  assert ps._account_lookup_wanted()                 # a new pairing: one lookup to name it
  assert len(calls) == 1


def test_prime_state_keeps_its_fetch_cadence():
  src = (OP / "selfdrive/ui/lib/prime_state.py").read_text()
  assert "FETCH_INTERVAL = 5.0" in src and "PAIRED_FETCH_INTERVAL = 60.0" in src
  assert src.count("api_get(") == 2                           # no new request


def test_wiring_on_both_devices():
  dev3 = (OP / "selfdrive/ui/layouts/settings/device.py").read_text()
  assert "self._comma_uploads_btn," in dev3 and dev3.index("self._connect_status") < dev3.index("self._comma_uploads_btn,")
  dev4 = (OP / "selfdrive/ui/mici/layouts/settings/device/device_layout.py").read_text()
  assert dev4.index("self._pairing_button,") < dev4.index("self._comma_uploads_card,")
  for rel in ("selfdrive/ui/layouts/main.py", "selfdrive/ui/mici/layouts/main.py"):
    assert "gui_app.add_nav_stack_tick(lambda: comma_consent_ui.prompt_tick(self))" in (OP / rel).read_text(), rel


# ---- real raylib widgets ----------------------------------------------------------------------------------------------

def _real_ui():
  try:
    import pyray  # noqa: F401
    import openpilot.system.ui.widgets.list_view  # noqa: F401
    return True
  except Exception:
    return False


@pytest.mark.skipif(not _real_ui(), reason="real raylib UI stack not importable here")
def test_3x_prompt_dialog(env, monkeypatch):
  from openpilot.selfdrive.ui.tests.test_bogpilot_developer_rows import native_window
  native_window("comma consent 3x")
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
  pushed = []
  monkeypatch.setattr(gui_app, "push_widget", lambda w: pushed.append(w))
  monkeypatch.setattr(gui_app, "pop_widget", lambda: None)
  monkeypatch.setattr(gui_app, "big_ui", lambda: True)
  ctrl = _ctrl(FakePrime())
  assert K.open_prompt(ctrl)
  dlg = pushed[-1]
  assert isinstance(dlg, ConfirmDialog) and dlg._rich
  assert dlg._confirm_button._label._text == "Allow uploads to this account"
  assert dlg._cancel_button._label._text == "Don't upload"
  dlg._cancel_button_callback()
  assert ctrl.state() == C.DECLINED
  K.open_prompt(ctrl)
  pushed[-1]._confirm_button_callback()
  assert ctrl.state() == C.ALLOWED
  assert not K.open_prompt(_ctrl(FakePrime(account=None)))   # no account to name yet: nothing opens


@pytest.mark.skipif(not _real_ui(), reason="real raylib UI stack not importable here")
def test_prompt_tick_only_on_the_main_screen_offroad(env, monkeypatch):
  from openpilot.selfdrive.ui.tests.test_bogpilot_developer_rows import native_window
  native_window("comma consent tick")
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  from openpilot.selfdrive.ui.ui_state import ui_state
  from openpilot.system.ui.lib.application import gui_app
  main, other = object(), object()
  top = {"w": other}
  opened = []
  monkeypatch.setattr(gui_app, "get_active_widget", lambda: top["w"])
  monkeypatch.setattr(K, "open_prompt", lambda c=None: opened.append(c) or c.mark_prompted())
  monkeypatch.setattr(type(ui_state), "started", property(lambda self: started["v"]), raising=False)
  started = {"v": False}
  ctrl = _ctrl(FakePrime())
  K.prompt_tick(main, ctrl)
  assert opened == []                     # something else is open
  top["w"] = main
  started["v"] = True
  K.prompt_tick(main, ctrl)
  assert opened == []                     # driving
  started["v"] = False
  K.prompt_tick(main, ctrl)
  K.prompt_tick(main, ctrl)
  assert opened == [ctrl]                 # once


@pytest.mark.skipif(not _real_ui(), reason="real raylib UI stack not importable here")
def test_comma4_prompt_page_and_card(env, monkeypatch):
  from openpilot.selfdrive.ui.tests.test_bogpilot_developer_rows import native_window
  native_window("comma consent c4")
  from openpilot.selfdrive.ui.bogpilot import comma_consent as K
  from openpilot.system.ui.lib.application import gui_app
  pushed = []
  monkeypatch.setattr(gui_app, "push_widget", lambda w: pushed.append(w))
  monkeypatch.setattr(gui_app, "big_ui", lambda: False)
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.comma_consent_page import ConsentCardMici, ConsentPageMici
  prime = FakePrime()
  ctrl = _ctrl(prime)
  card = ConsentCardMici(ctrl)
  card._update_state()
  assert card.text == "uploads to comma" and card.value == "choose" and card.is_visible
  assert K.open_prompt(ctrl)
  page = pushed[-1]
  assert isinstance(page, ConsentPageMici)
  assert page.allow_card.text == "allow uploads to this account" and page.deny_card.text == "don't upload"
  assert page.cards[1].value == EMAIL_A                         # the account on its own card
  monkeypatch.setattr(page, "dismiss", lambda *a, **k: None)
  page._pick(False)
  card._update_state()
  assert ctrl.state() == C.DECLINED and card.value == "off"
  page._pick(True)
  card._update_state()
  assert ctrl.state() == C.ALLOWED and card.value == "allowed"
  prime.paired = False
  assert not card.is_visible
