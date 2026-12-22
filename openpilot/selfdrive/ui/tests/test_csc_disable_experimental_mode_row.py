"""Disable in Experimental Mode (CSCDisableExperimentalMode) row on the Gas / Brake page, right below Increase Curve
Target Speed: comma 3X list and comma 4 cards (which read the same 3X rows through row_model). OFF by default, a tap turns
it on and off, shown OFF and disabled while Curve Speed Control is off (saved value kept), writes refused when the page is
locked or openpilot longitudinal is off, help text present, showing the page writes nothing."""
import pyray as rl
import pytest
from opendbc.car.structs import car

from openpilot.common.bogpilot_store import ParamStore
from openpilot.common.bogpilot_toggles import FILE_TOGGLES
from openpilot.common.params import Params
from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake as GB
from openpilot.selfdrive.ui.bogpilot import row_model as rm
from openpilot.selfdrive.ui.bogpilot import toggle_help
from openpilot.system.ui.lib.application import gui_app

KEY = GB.EXP_DISABLE_KEY
TITLE = GB.EXP_DISABLE_TITLE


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


def make_cp(fingerprint="TESLA_AP1_MODELS", op_long=True):
  cp = car.CarParams.new_message()
  cp.openpilotLongitudinalControl = op_long
  cp.brand = "tesla"
  cp.carFingerprint = fingerprint
  cp.longitudinalTuning.kiBP = [0.0]
  cp.longitudinalTuning.kiV = [0.2]
  return cp


def page_for(store, cp=None, can_edit=True):
  cp = cp or make_cp()
  page = GB.create_gas_brake_layout(store, cp_source=lambda: cp, can_edit=lambda: can_edit)
  page.show_event()
  return page


def rows(page):
  page.sync_map_curve()
  return [rm.Row(i) for i in rm.static_rows(page)]


def titles(page):
  return [r.title() for r in rows(page)]


def row(page, title):
  found = [r for r in rows(page) if r.title() == title]
  assert len(found) == 1, (title, titles(page))
  return found[0]


def saved(tmp_path):
  p = tmp_path / "prefs" / KEY
  return p.read_text().strip() if p.exists() else None


def test_default_off_in_the_file_toggle_registry():
  assert TITLE == "Disable in Experimental Mode"
  assert FILE_TOGGLES[KEY][0] is False


@pytest.mark.parametrize("fingerprint", ["TESLA_AP1_MODELS", "TESLA_AP1_MODELX"])
def test_row_below_increase_curve_target_speed_off_by_default_and_showing_writes_nothing(store, tmp_path, fingerprint):
  page = page_for(store, make_cp(fingerprint))
  t = titles(page)
  r = row(page, TITLE)
  assert r.kind == rm.TOGGLE and r.state() is False
  assert t.index(TITLE) == t.index("Increase Curve Target Speed") + 1
  assert t.index(TITLE) > t.index(GB.MAP_CURVE_TITLE)
  assert saved(tmp_path) is None


def test_tap_turns_it_on_and_off_and_survives_reopen(store, tmp_path):
  page = page_for(store)
  assert row(page, TITLE).toggle() is True
  assert saved(tmp_path) == "1" and row(page, TITLE).state() is True
  page.hide_event()
  page.show_event()
  assert row(page, TITLE).state() is True
  assert row(page, TITLE).toggle() is True
  assert saved(tmp_path) == "0" and row(page, TITLE).state() is False


def test_gated_by_curve_speed_control_display_only(store, tmp_path):
  (tmp_path / "prefs").mkdir(exist_ok=True)
  (tmp_path / "prefs" / KEY).write_text("1")
  store.put_bool(GB.CSC_KEY, False, block=True)
  page = page_for(store)
  r = row(page, TITLE)
  assert r.state() is False and r.toggle_enabled() is False
  assert r.toggle() is False
  assert saved(tmp_path) == "1"                       # saved choice kept
  assert GB.set_exp_disable(store, False) is False
  assert row(page, GB.CSC_TITLE).toggle() is True     # CSC back on
  r = row(page, TITLE)
  assert r.state() is True and r.toggle_enabled() is True


def test_writes_refused_when_locked_or_without_openpilot_longitudinal(store, tmp_path):
  assert GB.set_exp_disable(store, True, can_edit=lambda: False) is False
  assert GB.set_exp_disable(store, True, long_on=lambda: False) is False
  assert saved(tmp_path) is None
  page = page_for(store, can_edit=False)
  row(page, TITLE).toggle()
  assert saved(tmp_path) is None
  assert GB.set_exp_disable(store, True, can_edit=lambda: True, long_on=lambda: True) is True


def test_comma4_card_matches_the_3x_switch(store):
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import cards_for
  page = page_for(store)
  cards = cards_for(row(page, TITLE), lambda *_: None, lambda *_: None)
  assert len(cards) == 1 and cards[0]._pill() is False
  row(page, TITLE).toggle()
  cards = cards_for(row(page, TITLE), lambda *_: None, lambda *_: None)
  assert cards[0]._pill() is True
  store.put_bool(GB.CSC_KEY, False, block=True)
  cards = cards_for(row(page, TITLE), lambda *_: None, lambda *_: None)
  assert cards[0]._pill() is False and not cards[0].enabled


def test_help_text():
  entry = toggle_help.HELP[KEY]
  text = " ".join([entry.what, entry.note, entry.when])
  assert entry.title == TITLE and entry.default == "Off"
  assert "Experimental Mode" in text and "driving model" in text
