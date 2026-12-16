"""comma 4 (mici) driver camera in reverse: MiciMainLayout shows it through the same controller as the comma 3X layout.

The source checks run anywhere. The behaviour tests need pyray (the mici layout imports it) and skip without it.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.ui.bogpilot import reverse_camera as rc

UI = Path(__file__).parents[1]
MAIN = (UI / "mici/layouts/main.py").read_text()
VIEW = (UI / "mici/onroad/reverse_camera_view.py").read_text()


def test_mici_layout_uses_the_shared_controller_and_gates():
  assert "ReverseCameraController" in MAIN and "enabled_from" in MAIN and "read_gear" in MAIN
  # only while this layout is the shown screen and not body; the toggle comes from enabled_from (QOLVisuals + DriverCamera)
  assert "gui_app.get_active_widget() is self" in MAIN
  assert "ui_state.started and not ui_state.is_body" in MAIN
  assert "enabled_from(self._visual_store)" in MAIN


def test_mici_layout_draws_view_then_alerts_then_skips_the_scroller():
  camera = MAIN.index("self._reverse_view.render(self._rect)")
  skip = MAIN.index("if not is_stock_reverse_gear_screen(ui_state.sm):")
  overlay = MAIN.index("self._car_onroad_layout._alert_renderer.render(self._rect)")
  ret = MAIN.index("return", overlay)
  scroller = MAIN.index("super()._render(self._rect)")
  assert camera < skip < overlay < ret < scroller      # stock visual alerts stay over the camera; touches never reach the scroller


def test_mici_view_has_no_manual_preview_side_effects():
  body = "\n".join(line.split("#")[0] for line in VIEW.split('"""', 2)[-1].splitlines())   # code only, not comments
  assert "IsDriverViewEnabled" not in body and "params.put" not in body
  assert "PubMaster" not in body and "BaseCabinCameraDialog.show_event" not in body
  for hook in ("def show_event", "def hide_event", "def _handle_mouse_release", "def _render_dm_alerts", "def _draw_eyes"):
    assert hook in VIEW
  assert "Widget.show_event(self)" in VIEW      # not the base show_event (it writes IsDriverViewEnabled and makes a PubMaster)


# ---- behaviour (needs pyray) ----

class _Clock:
  t = 100.0

  def __call__(self):
    return self.t


class _FakeView:
  def __init__(self):
    self.shown = self.hidden = self.rendered = 0
    self.rect = None

  def set_rect(self, rect):
    self.rect = rect

  def show_event(self):
    self.shown += 1

  def hide_event(self):
    self.hidden += 1

  def render(self, rect):
    self.rendered += 1


@pytest.fixture
def layout(monkeypatch):
  pytest.importorskip("raylib_nb")
  from openpilot.selfdrive.ui.mici.layouts import main as mm
  lay = object.__new__(mm.MiciMainLayout)
  clock = _Clock()
  lay._reverse = rc.ReverseCameraController(clock=clock)
  lay._reverse_view = _FakeView()
  lay._reverse_active = False
  lay._visual_store = object()
  state = SimpleNamespace(started=True, is_body=False, sm=None, reverse=True, fresh=True, enabled=True, active=lay)
  monkeypatch.setattr(mm, "ui_state", state)
  monkeypatch.setattr(mm, "gui_app", SimpleNamespace(get_active_widget=lambda: state.active, width=536, height=240))
  monkeypatch.setattr(mm, "read_gear", lambda sm, now=None: (state.reverse, state.fresh))
  monkeypatch.setattr(mm, "enabled_from", lambda store: state.enabled)

  def tick(dt, **kw):
    clock.t += dt
    for k, v in kw.items():
      setattr(state, k, v)
    return lay._update_reverse_camera()
  return lay, state, tick


def test_shows_after_hold_and_hides_on_leaving_reverse(layout):
  lay, state, tick = layout
  assert tick(0.0) is False
  assert tick(0.3) is False
  assert tick(0.25) is True and lay._reverse_view.shown == 1
  assert tick(0.1) is True and lay._reverse_view.shown == 1       # show_event once
  assert tick(0.05, reverse=False) is False and lay._reverse_view.hidden == 1


@pytest.mark.parametrize("kw", [dict(enabled=False), dict(started=False), dict(is_body=True), dict(fresh=False), dict(active=None)])
def test_stock_onroad_when_toggle_off_offroad_body_stale_or_another_page_on_top(layout, kw):
  lay, state, tick = layout
  for k, v in kw.items():
    setattr(state, k, v)
  assert not any(tick(0.3) for _ in range(5))
  assert lay._reverse_view.shown == 0


def test_page_pushed_on_top_drops_the_view(layout):
  lay, state, tick = layout
  tick(0.0)
  assert tick(0.6) is True
  assert tick(0.05, active=object()) is False and lay._reverse_view.hidden == 1
