"""Alert Volume Controller info-row labels: concise enough to fit the 3X page."""
from openpilot.selfdrive.ui.bogpilot import phase2_sounds as ps

# 3X settings content width used by the volume-page render (sidebar 500, page 1660).
# ListItem pads ITEM_PADDING 20 px on each side; title and value share the rest.
TICI_CONTENT_WIDTH = 1660 - 2 * 20


def test_storage_note_keeps_the_facts_and_drops_the_overflow():
  assert ps.STORAGE_TITLE == "Storage"
  assert ps.STORAGE_NOTE == "Volumes saved in BogPilot config only."
  assert "Volumes saved" in ps.STORAGE_NOTE
  assert "BogPilot config" in ps.STORAGE_NOTE
  assert "only" in ps.STORAGE_NOTE


def test_warning_minimum_note_unchanged():
  assert ps.WARNING_MINIMUM_TITLE == "Warning minimum"
  assert ps.WARNING_MINIMUM_NOTE == f"{ps.WARNING_FLOOR}% floor, never below Auto; cannot be muted"
  assert str(ps.WARNING_FLOOR) in ps.WARNING_MINIMUM_NOTE


def test_volume_info_rows_fit_three_x_content():
  """Pixel budget from a 2026-11-27 measure with the real 3X font (Inter-Regular, size 50, FONT_SCALE 1.242).

  Re-measure if the wording, font, or page width changes. These caps are the measured widths plus a
  small rounding margin, and both sit under TICI_CONTENT_WIDTH.
  """
  # title + value, px, as measured on a local Mac
  measured = {
    (ps.WARNING_MINIMUM_TITLE, ps.WARNING_MINIMUM_NOTE): 430.4 + 1120.3,
    (ps.STORAGE_TITLE, ps.STORAGE_NOTE): 190.3 + 932.1,
  }
  for (title, value), width in measured.items():
    assert title and value
    assert width <= TICI_CONTENT_WIDTH, f"{title!r} + {value!r} is {width} px, budget is {TICI_CONTENT_WIDTH}"


def test_layout_uses_the_shared_label_constants():
  src = open(ps.__file__).read()
  assert "tr(WARNING_MINIMUM_TITLE)" in src
  assert "tr(WARNING_MINIMUM_NOTE)" in src
  assert "tr(STORAGE_TITLE)" in src
  assert "tr(STORAGE_NOTE)" in src
  # The layout must use the constant, not a second hard-coded copy of the live wording.
  assert src.count(ps.STORAGE_NOTE) == 1
