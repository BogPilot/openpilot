"""Increase Curve Target Speed (CurveTargetSpeedIncrease) moved from Tesla Tuning to Gas / Brake, right below
Map Curve Speed, on the comma 3X list and the comma 4 cards (same 3X rows through row_model).

Same store, default 10 %, 0..20 % range and 1 % step. Shown at every Tuning Level wherever Curve Speed Control is shown;
disabled unless Curve Speed Control and Map Curve Speed are both on; same onroad policy as the other curve rows.
"""
import pyray as rl
import pytest
from opendbc.car.structs import car
from opendbc.car.tesla_ap1 import tesla_tuning as tt

from openpilot.common.bogpilot_store import ParamStore
from openpilot.common.params import Params
from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake as GB
from openpilot.selfdrive.ui.bogpilot import row_model as rm
from openpilot.selfdrive.ui.bogpilot import tesla_tuning_menu as menu
from openpilot.system.ui.lib.application import gui_app

TITLE = "Increase Curve Target Speed"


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


def page_for(store, editable=True):
  cp = ap1_cp()
  page = GB.create_gas_brake_layout(store, cp_source=lambda: cp, can_edit=lambda: editable)
  page.show_event()
  return page


def rows(page):
  page.sync_map_curve()
  return [rm.Row(i) for i in rm.static_rows(page) if i.is_visible]


def titles(page):
  return [r.title() for r in rows(page)]


def row(page, title):
  found = [r for r in rows(page) if r.title() == title]
  assert len(found) == 1, (title, titles(page))
  return found[0]


def set_curve(store, csc, map_curve):
  store.put_bool(GB.CSC_KEY, csc, block=True)
  store.put_bool(GB.MAP_CURVE_KEY, map_curve, block=True)


def test_placed_right_below_map_curve_speed_and_removed_from_tesla_tuning(store):
  set_curve(store, True, True)
  t = titles(page_for(store))
  i = t.index(GB.CSC_TITLE)
  assert t[i:i + 3] == [GB.CSC_TITLE, GB.MAP_CURVE_TITLE, TITLE]
  assert TITLE not in [r.title for r in menu.menu_rows()]
  assert "CurveTargetSpeedIncrease" not in menu.controls()
  layout = menu.create_tesla_tuning_layout(car_fn=lambda: "TESLA_AP1_MODELS", editable=lambda: True)
  assert "CurveTargetSpeedIncrease" not in layout.rows
  assert "CurveTargetSpeedIncrease" not in menu.reset_table()


def test_default_range_step_and_storage_unchanged(store):
  set_curve(store, True, True)
  page = page_for(store)
  r = row(page, TITLE)
  assert r.kind == rm.STEPPER and r.value() == "10 %" and menu.read_value(GB.INCREASE_KEY) == 10.0
  assert r.plus() and menu.read_value(GB.INCREASE_KEY) == 11.0 and row(page, TITLE).value() == "11 %"
  for _ in range(30):
    row(page, TITLE).plus()
  assert menu.read_value(GB.INCREASE_KEY) == 20.0
  for _ in range(30):
    row(page, TITLE).minus()
  assert menu.read_value(GB.INCREASE_KEY) == 0.0
  trow = tt.BY_KEY[GB.INCREASE_KEY]
  assert (trow.shipped, trow.lo, trow.hi, trow.step) == (10.0, 0.0, 20.0, 1.0)


def test_disabled_unless_csc_and_map_curve_are_on(store):
  for csc, map_curve, enabled in ((True, True, True), (True, False, False), (False, True, False), (False, False, False)):
    set_curve(store, csc, map_curve)
    page = page_for(store)
    r = row(page, TITLE)
    assert r.enabled() is enabled, (csc, map_curve)
    before = menu.read_value(GB.INCREASE_KEY)
    r.plus()
    assert menu.read_value(GB.INCREASE_KEY) == (before + 1 if enabled else before), (csc, map_curve)
    menu.set_value(GB.INCREASE_KEY, 10.0)


def test_turning_csc_or_map_curve_off_disables_it_at_once(store):
  set_curve(store, True, True)
  page = page_for(store)
  assert row(page, TITLE).enabled()
  row(page, GB.MAP_CURVE_TITLE).toggle()
  assert not row(page, TITLE).enabled()
  row(page, GB.MAP_CURVE_TITLE).toggle()
  assert row(page, TITLE).enabled()
  row(page, GB.CSC_TITLE).toggle()
  assert not row(page, TITLE).enabled()


def test_visible_below_advanced_tuning_level(store):
  set_curve(store, True, True)
  for level in (0, 1, 2, 3):
    store.put("TuningLevel", level, block=True)
    store.invalidate()
    page = page_for(store)
    if GB.csc_visible(store, GB.LiveCP(lambda: ap1_cp())):
      assert TITLE in titles(page), level


def test_saved_increase_applies_below_advanced(store, tmp_path):
  menu.set_value(GB.INCREASE_KEY, 15.0)
  root = tmp_path / "params" / "d"
  root.mkdir(parents=True, exist_ok=True)
  (root / "TuningLevelConfirmed").write_text("1")
  (root / "TuningLevel").write_text("1")
  assert tt.reload().get("CurveTargetSpeedIncrease") == 15.0
  tt.reload()


def test_locked_while_driving_like_the_curve_rows(store):
  set_curve(store, True, True)
  page = page_for(store, editable=False)
  assert not row(page, GB.CSC_TITLE).toggle_enabled()
  assert not row(page, TITLE).enabled()
  row(page, TITLE).plus()
  assert menu.read_value(GB.INCREASE_KEY) == 10.0


def test_comma4_card_for_the_increase_row(store):
  from openpilot.selfdrive.ui.mici.layouts.settings.bogpilot.widgets import cards_for
  set_curve(store, True, True)
  page = page_for(store)
  cards = cards_for(row(page, TITLE), lambda *_: None, lambda *_: None)
  assert len(cards) == 1 and cards[0].enabled
  set_curve(store, False, True)
  page = page_for(store)
  cards = cards_for(row(page, TITLE), lambda *_: None, lambda *_: None)
  assert not cards[0].enabled
