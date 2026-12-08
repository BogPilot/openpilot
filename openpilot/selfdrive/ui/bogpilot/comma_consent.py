"""BogPilot: the on-device prompt that asks before anything goes to the paired comma connect account.

Shared by the comma 3X and the comma 4. The state comes from memory only: the pairing state and the account that
PrimeState's existing account lookup already keeps, plus the driver's answer, read from its file once and then kept
here (only this UI writes it). The manager side, and why it is held, is openpilot/system/manager/comma_consent.py.
"""
from __future__ import annotations

from openpilot.system.manager import comma_consent as C

TITLE = "Uploads to comma connect"
ALLOW_TEXT = "Allow uploads to this account"
DENY_TEXT = "Don't upload"
ROW_TITLE = "Uploads to comma"
ROW_DESCRIPTION = ("Nothing goes to comma connect until you allow it on this device for the account it is paired to. " +
                   "A pairing to a different account asks again. Disable Uploads still stops uploads when it is on.")

STATUS = {
  C.UNPAIRED: "Not paired",
  C.WAITING: "Checking the account",
  C.ASK: "Waiting for your choice",
  C.ALLOWED: "Allowed",
  C.DECLINED: "Off",
}
# comma 4 card: the same states in words that fit under the card title
STATUS_SHORT = {
  C.UNPAIRED: "not paired",
  C.WAITING: "checking",
  C.ASK: "choose",
  C.ALLOWED: "allowed",
  C.DECLINED: "off",
}


def prompt_lines(account: str) -> list[str]:
  """The prompt text, one paragraph per item (the same words on both devices)."""
  return [
    f"This comma is paired to the comma connect account {account}.",
    ("Nothing is sent to that account until you choose. If you allow it, this device uploads small drive logs, " +
     "low-res road video and boot logs to it on Wi-Fi, and keeps the comma connect link on, so that account can view " +
     "your drives and ask for full logs and video."),
    "If this is not your account, choose Don't upload. You can change this later in Device settings.",
  ]


def _plain(text: str) -> str:
  """The account name as text: the dialog's HTML renderer reads < and > as tags and shows entities as typed."""
  return str(text).replace("<", "").replace(">", "")


def prompt_html(account: str) -> str:
  body = "".join(f"<p>{p}</p>" for p in prompt_lines(_plain(account)))
  return f"<h2>{TITLE}</h2>{body}"


class ConsentController:
  """Consent state for the UI, from memory. `prime_state` is the UI's PrimeState (ui_state.prime_state)."""

  def __init__(self, prime_state=None):
    self._prime_state = prime_state
    self._choice = C.read_choice()      # one read at start; afterwards only this class writes it
    self._prompted: set[str] = set()    # accounts the prompt already opened for in this run

  @property
  def prime_state(self):
    if self._prime_state is None:
      from openpilot.selfdrive.ui.ui_state import ui_state
      self._prime_state = ui_state.prime_state
    return self._prime_state

  def account(self) -> str | None:
    ps = self.prime_state
    return ps.get_account_id() if ps.is_paired() else None

  def state(self) -> str:
    ps = self.prime_state
    return C.decide(ps.is_paired(), ps.get_account_id(), self._choice)

  def allows(self, account: str | None) -> bool:
    """True when the stored answer allows uploads to `account` (memory only)."""
    return bool(account) and self._choice == (C.ALLOW, account)

  def account_label(self) -> str:
    return self.prime_state.get_pairing_account()

  def status_text(self) -> str:
    return STATUS[self.state()]

  def short_status_text(self) -> str:
    return STATUS_SHORT[self.state()]

  def choose(self, allow: bool) -> bool:
    """The driver tapped Allow (True) or Don't upload (False) for the account paired now."""
    account = self.account()
    if not account or not C.save_choice(allow, account):
      return False
    self._choice = (C.ALLOW if allow else C.DENY, account)
    return True

  def wants_prompt(self, started: bool) -> bool:
    """Open the prompt on its own: offroad, paired to an account with no answer, once per account per run."""
    if started or self.state() != C.ASK:
      return False
    return self.account() not in self._prompted

  def mark_prompted(self) -> None:
    account = self.account()
    if account:
      self._prompted.add(account)


_controller: ConsentController | None = None


def controller() -> ConsentController:
  global _controller
  if _controller is None:
    _controller = ConsentController()
  return _controller


def open_prompt(ctrl: ConsentController | None = None) -> bool:
  """Show the prompt (3X dialog or comma 4 page). False when there is no account to name yet."""
  from openpilot.system.ui.lib.application import gui_app
  ctrl = ctrl or controller()
  if ctrl.account() is None:
    return False
  ctrl.mark_prompted()
  if gui_app.big_ui():
    from openpilot.system.ui.lib.multilang import tr
    from openpilot.system.ui.widgets import DialogResult
    from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog

    def done(result):
      ctrl.choose(result == DialogResult.CONFIRM)

    gui_app.push_widget(ConfirmDialog(prompt_html(ctrl.account_label()), tr(ALLOW_TEXT), tr(DENY_TEXT), rich=True, callback=done))
  else:
    from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.comma_consent_page import ConsentPageMici
    gui_app.push_widget(ConsentPageMici(ctrl))
  return True


def prompt_tick(main_widget, ctrl: ConsentController | None = None) -> None:
  """Nav stack tick: open the prompt by itself when it is wanted and nothing else is on top of the main screen."""
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.selfdrive.ui.ui_state import ui_state
  ctrl = ctrl or controller()
  if gui_app.get_active_widget() is not main_widget or not ctrl.wants_prompt(ui_state.started):
    return
  open_prompt(ctrl)
