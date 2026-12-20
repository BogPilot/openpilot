"""Map Curve Speed (CSCMapCurvature) is gated behind Curve Speed Control (CurveSpeedController) in the Gas / Brake UI,
on the comma 3X list and on the comma 4 cards (which read the same 3X rows through row_model).

While Curve Speed Control is off, ap1_curve_speed ignores map curve speeds, so the Map Curve Speed switch shows OFF and
is disabled. Turning Curve Speed Control off / on updates it at once. Display only: the saved CSCMapCurvature is kept.
"""
try:
  import raylib_nb as rl   # bogpilot-1.0-testing UI stack
except ImportError:
  import pyray as rl       # bogpilot-tesla-alpha UI stack
import pytest
from opendbc.car.structs import car

from openpilot.common.bogpilot_store import ParamStore
from openpilot.common.params import Params
from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake as GB
from openpilot.selfdrive.ui.bogpilot import row_model as rm
from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULT_ROWS
from openpilot.system.ui.lib.application import gui_app


@pytest.fixture(scope="module", autouse=True)
def window():
  original = gui_app.font
  gui_app.font = lambda *a, **kw: rl.Font()
  yield
  gui_app.font = original


@pytest.fixture
def store(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path / "prefs"))
  s = ParamStore(params=Params(str(tmp_path / "native")))
  s.put_bool("TuningLevelConfirmed", True, block=True)
  s.put("TuningLevel", 3, block=True)
  return s


def ap1_cp():
  cp = car.CarParams.new_message()
  cp.openpilotLongitudinalControl = True
  cp.brand = "tesla"
  cp.carFingerprint = "TESLA_AP1_MODELS"
  cp.longitudinalTuning.kiBP = [0.0]
  cp.longitudinalTuning.kiV = [0.2]
  return cp


def page_for(store):
  cp = ap1_cp()
  page = GB.create_gas_brake_layout(store, cp_source=lambda: cp, can_edit=lambda: True)
  page.show_event()
  return page


def rows(page):
  """The page's rows after the per-frame Map Curve Speed sync (the comma 4 draws this same page every frame)."""
  page.sync_map_curve()
  return [rm.Row(i) for i in rm.static_rows(page)]


def row(page, title):
  found = [r for r in rows(page) if r.title() == title]
  assert len(found) == 1, (title, [r.title() for r in rows(page)])
  return found[0]


def map_shown(page):
  """(Map Curve Speed shown on, its switch enabled): the 3X switch state, which the comma 4 card pill / lock read."""
  r = row(page, GB.MAP_CURVE_TITLE)
  assert r.kind == rm.TOGGLE
  return r.state(), r.toggle_enabled()


def tap(page, title):
  return row(page, title).toggle()   # row_model.Row.toggle is what a comma 4 card tap runs


def set_curve(store, csc, map_curve):
  store.put_bool(GB.CSC_KEY, csc, block=True)
  store.put_bool(GB.MAP_CURVE_KEY, map_curve, block=True)


def test_csc_off_with_map_curve_saved_on_shows_off_and_disabled(store):
  set_curve(store, False, True)
  page = page_for(store)
  assert map_shown(page) == (False, False)
  assert tap(page, GB.MAP_CURVE_TITLE) is False          # cannot be turned on while CSC is off
  assert store.get_bool(GB.MAP_CURVE_KEY) is True         # saved choice kept
  assert not GB.set_csc(store, True, key=GB.MAP_CURVE_KEY)


def test_turning_csc_off_turns_map_curve_off_at_once_and_on_restores_it(store):
  set_curve(store, True, True)
  page = page_for(store)
  assert map_shown(page) == (True, True)
  assert tap(page, GB.CSC_TITLE) is True
  assert store.get_bool(GB.CSC_KEY) is False
  assert map_shown(page) == (False, False)               # same page, no reopen
  assert store.get_bool(GB.MAP_CURVE_KEY) is True         # not written off
  assert tap(page, GB.CSC_TITLE) is True
  assert store.get_bool(GB.CSC_KEY) is True
  assert map_shown(page) == (True, True)


def test_csc_on_map_curve_toggles_normally(store):
  set_curve(store, True, True)
  page = page_for(store)
  assert tap(page, GB.MAP_CURVE_TITLE) is True
  assert store.get_bool(GB.MAP_CURVE_KEY) is False and map_shown(page) == (False, True)
  assert tap(page, GB.MAP_CURVE_TITLE) is True
  assert store.get_bool(GB.MAP_CURVE_KEY) is True and map_shown(page) == (True, True)


def test_csc_on_with_map_curve_saved_off_stays_off_and_enabled(store):
  set_curve(store, True, False)
  assert map_shown(page_for(store)) == (False, True)


def test_reopening_the_page_with_csc_off_shows_map_curve_off(store):
  set_curve(store, False, True)
  page = page_for(store)
  page.hide_event()
  page.show_event()
  assert map_shown(page) == (False, False)


def test_comma4_cards_follow_the_3x_switch(store):
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import cards_for
  set_curve(store, False, True)
  page = page_for(store)
  cards = cards_for(row(page, GB.MAP_CURVE_TITLE), lambda *_: None, lambda *_: None)
  assert len(cards) == 1
  assert cards[0]._pill() is False and not cards[0].enabled
  tap(page, GB.CSC_TITLE)
  cards = cards_for(row(page, GB.MAP_CURVE_TITLE), lambda *_: None, lambda *_: None)
  assert cards[0]._pill() is True and cards[0].enabled


def test_shipping_defaults_never_show_map_curve_on_while_csc_is_off(store):
  """Fresh device: apply the shipping defaults, then open the page."""
  defaults = {k: v for k, v, *_ in DEFAULT_ROWS}
  assert defaults[GB.MAP_CURVE_KEY] == "1"
  for key in (GB.CSC_KEY, GB.MAP_CURVE_KEY):
    store.put_bool(key, defaults[key] == "1", block=True)
  page = page_for(store)
  csc_default_on = defaults[GB.CSC_KEY] == "1"
  assert map_shown(page) == (csc_default_on, csc_default_on)
  assert row(page, GB.CSC_TITLE).state() is csc_default_on
