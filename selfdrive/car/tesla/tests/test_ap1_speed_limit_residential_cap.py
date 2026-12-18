"""Residential cap for a map guess with nothing held (speed_limit.py RESIDENTIAL_ROAD_CLASS, carstate.py road_class).

UI_roadClass has no value table in the DBC; class 6 = residential is inferred from logged bench drives."""
import pytest

from openpilot.common.conversions import Conversions as CV
from openpilot.selfdrive.car.tesla import speed_limit as sl
from openpilot.selfdrive.car.tesla.speed_limit import dashboard_speed_limit_ms
from openpilot.selfdrive.car.tesla.tests.test_ap1_speed_limit_base_map_guard import MPH, mph
from openpilot.selfdrive.car.tesla.tests.test_ap1_speed_limit_map_guess import Replay


def dash(fused, vision, base, hold, cls, ui=None, units=0):
  return dashboard_speed_limit_ms(fused, ui, fused if ui is None else None, units, vision_phys=vision, base_map_ms=base,
                                  hold_ms=hold, road_class=cls)


def test_residential_guess_with_nothing_held_is_capped_at_30():
  for vision in (None, 0, 155):
    for base in (0.0, None, 24.6 * MPH):
      assert mph(dash(55, vision, base, 0.0, 6)) == pytest.approx(30.0, abs=1e-3), (vision, base)
  assert mph(dash(55, 0, 0.0, 0.0, 6, ui=12)) == pytest.approx(30.0, abs=1e-3)


def test_below_the_cap_and_other_classes_are_unchanged():
  assert mph(dash(25, 0, 0.0, 0.0, 6)) == pytest.approx(25.0, abs=1e-3)
  for cls in (None, 0, 1, 3, 4, 5, 7, "x"):
    assert mph(dash(55, 0, 0.0, 0.0, cls)) == pytest.approx(55.0, abs=1e-3), cls


def test_held_limit_camera_or_agreeing_base_map_are_not_capped():
  assert mph(dash(55, 0, 0.0, 25 * MPH, 6)) == pytest.approx(25.0, abs=1e-3)     # held 25 kept (map-guess rule)
  assert mph(dash(55, 0, 0.0, 45 * MPH, 6)) == pytest.approx(45.0, abs=1e-3)     # held 45 kept, not capped to 30
  assert mph(dash(45, 45, 0.0, 0.0, 6)) == pytest.approx(45.0, abs=1e-3)         # camera reads 45
  assert mph(dash(45, 0, 44.7 * MPH, 0.0, 6)) == pytest.approx(45.0, abs=1e-3)   # base map agrees


def test_metric_cap_is_50_kph():
  assert dash(80, 0, 0.0, 0.0, 6, units=1) == pytest.approx(50 * CV.KPH_TO_MS)
  assert dash(40, 0, 0.0, 0.0, 6, units=1) == pytest.approx(40 * CV.KPH_TO_MS)


def test_legacy_callers_without_road_class_are_unchanged():
  assert mph(dashboard_speed_limit_ms(55, None, None, 0)) == pytest.approx(55.0)
  assert mph(dashboard_speed_limit_ms(55, None, None, 0, vision_phys=0, base_map_ms=0.0)) == pytest.approx(55.0)


def test_carstate_drive_start_on_a_residential_guess_is_capped():
  car = Replay()
  out = car.run([(0.0, dict(fused=55, vision=0, ui=55, base=0.0, cls=6))], 3.0)
  assert max(v for _, v in out) == pytest.approx(30.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(30.0, abs=1e-3)
  assert car.limit_seen and max(mph(x) for x in car.limit_seen) <= 30.0 + 1e-3   # pull engage input
  # Later a real lower limit is taken at once; the held limit then rules.
  out = car.run([(0.0, dict(fused=25, ui=25))], 1.0)
  assert out[-1][1] == pytest.approx(25.0, abs=1e-3)


def test_carstate_drive_start_on_a_primary_road_guess_is_not_capped():
  car = Replay()
  out = car.run([(0.0, dict(fused=55, vision=0, ui=55, base=0.0, cls=4))], 2.0)
  assert out[-1][1] == pytest.approx(55.0, abs=1e-3)


def test_carstate_stale_road_class_is_no_class():
  car = Replay()
  car.run([(0.0, dict(fused=25, vision=25, ui=25, base=0.0, cls=6))], 0.2)
  assert car.state.base_map_guard_args(car.chassis, car.cam)["road_class"] == 6
  car.s["ui"] = None   # UI_driverAssistMapData stops
  car.run([], sl.LIMIT_MAX_AGE_S + 0.5)
  assert car.state.base_map_guard_args(car.chassis, car.cam)["road_class"] is None
