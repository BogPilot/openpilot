"""comma 4: Developer > BogPilot Log Upload, the 3X rows (selfdrive/ui/bogpilot/log_upload_panel.py) as cards.

The page builds the same LogUploadSection the 3X Developer panel uses and shows each of its rows as stock mici cards
through row_model, so every tap runs the 3X handler (same gates, same request files). The 3X dialogs it opens
(confirm, option lists, the invite-code keyboard) become comma 4 pages through dialogs.install(). No reads of its own:
the cards show the section's cached values.
"""
from __future__ import annotations

from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
from openpilot.selfdrive.ui.bogpilot import row_model as rm
from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot import dialogs
from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import ChoicePage, InfoCard, StepperPage, cards_for
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets.scroller import NavScroller


def _visible(row: rm.Row, card, side: int | None = None):
  if side is None:
    return row.visible
  return lambda: row.visible() and side < len(row.dual()) and row.dual()[side][1]


class LogUploadPageMici(NavScroller):
  def __init__(self, section=None):
    super().__init__()
    dialogs.install()
    from openpilot.selfdrive.ui.bogpilot.log_upload_panel import LogUploadSection
    self.section = section or LogUploadSection()
    self.rows = [rm.Row(item) for item in self.section.items]
    self.cards = [InfoCard(lambda: tr(L.SECTION_TITLE), lambda: tr(L.SECTION_NOTE))]
    for row in self.rows:
      cards = cards_for(row, lambda src: gui_app.push_widget(ChoicePage(src)), lambda r: gui_app.push_widget(StepperPage(r)))
      for i, card in enumerate(cards):
        card.set_visible(_visible(row, card, i if row.kind == rm.DUAL else None))
      self.cards.extend(cards)
    self._scroller.add_widgets(self.cards)

  def show_event(self):
    super().show_event()
    self.section.update_visibility()
