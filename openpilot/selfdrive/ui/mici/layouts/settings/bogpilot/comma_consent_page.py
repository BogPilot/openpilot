"""comma 4: the comma connect upload prompt (selfdrive/ui/bogpilot/comma_consent.py) as BogPilot cards.

The text as grey cards, then the two choices as cards. A swipe down leaves it undecided: nothing is sent, and the
Device page card opens it again.
"""
from __future__ import annotations

from openpilot.selfdrive.ui.bogpilot import comma_consent as K
from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import InfoCard, LiveCard, chunk_text
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.scroller import NavScroller


class ConsentPageMici(NavScroller):
  def __init__(self, ctrl: K.ConsentController):
    super().__init__()
    self.ctrl = ctrl
    account = ctrl.account_label()
    lines = K.prompt_lines(account)
    # the title, then the account on its own card so a long address is never cut off, then the rest of the text
    cards = [InfoCard(lambda: tr(K.TITLE)), InfoCard(lambda: tr("paired to"), lambda: account)]
    for line in lines[1:]:
      cards.extend(InfoCard(lambda: "", lambda p=p: p) for p in chunk_text(line))
    self.allow_card = LiveCard(lambda: tr(K.ALLOW_TEXT), on_tap=lambda: self._pick(True))
    self.deny_card = LiveCard(lambda: tr(K.DENY_TEXT), on_tap=lambda: self._pick(False))
    self.cards = [*cards, self.allow_card, self.deny_card]
    self._scroller.add_widgets(self.cards)

  def _pick(self, allow: bool):
    self.ctrl.choose(allow)
    self.dismiss()


class ConsentCardMici(LiveCard):
  """Device page card next to the pairing button: the state now; a tap opens the prompt. Shown only while paired."""

  def __init__(self, ctrl: K.ConsentController | None = None):
    self.ctrl = ctrl or K.controller()
    super().__init__(lambda: tr(K.ROW_TITLE), lambda: tr(self.ctrl.short_status_text()), on_tap=lambda: K.open_prompt(self.ctrl))
    self.set_visible(lambda: self.ctrl.prime_state.is_paired())
