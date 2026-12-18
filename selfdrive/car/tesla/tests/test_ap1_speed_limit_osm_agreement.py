"""OpenStreetMap agreement for the held dashboard limit (speed_limit.py _map_guess / osm_ms, carstate.py osm_limit_ms).

With the camera reading no sign and the car's base map unknown (0), the car's map / fused limit may never raise the held
limit (test_ap1_speed_limit_map_guess.py). When OpenStreetMap (mapd) names the same limit within 5 mph, two independent maps
agree and the rise is taken. A wrong car-map jump that OpenStreetMap does not confirm is still held.
"""
import math

import pytest

from openpilot.common.conversions import Conversions as CV
from openpilot.selfdrive.car.tesla import speed_limit as sl
from openpilot.selfdrive.car.tesla.speed_limit import dashboard_speed_limit_ms
from openpilot.selfdrive.car.tesla.tests.test_ap1_speed_limit_base_map_guard import MPH, mph
from openpilot.selfdrive.car.tesla.tests.test_ap1_speed_limit_map_guess import UI, Replay, _settle, between

KPH = CV.KPH_TO_MS
CODE = {5: 1, 15: 4, 25: 6, 35: 8, 45: 10, 55: 12, 70: 15}   # UI_mapSpeedLimit enum codes


def limit(candidate_mph, hold_mph, osm_mph, base=0.0, vision=0):
  """Fused and car map both say candidate_mph with no camera sign; returns the dashboard limit in mph."""
  osm = None if osm_mph is None else osm_mph * MPH
  out = dashboard_speed_limit_ms(candidate_mph, CODE[candidate_mph], candidate_mph, 0, vision_phys=vision, base_map_ms=base,
                                 hold_ms=hold_mph * MPH, osm_ms=osm)
  return mph(out)


# ---- the function ----

@pytest.mark.parametrize("candidate", [35, 55, 70])
def test_both_maps_agree_raises_the_held_25(candidate):
  assert limit(candidate, 25, candidate) == pytest.approx(candidate, abs=1e-3)


@pytest.mark.parametrize("candidate", [25, 35, 45])
def test_both_maps_agree_raises_the_held_5(candidate):
  """The held 5 (a parking area / a crawl at the start of a drive) rises as soon as both maps name the road's limit."""
  assert limit(candidate, 5, candidate) == pytest.approx(candidate, abs=1e-3)


def test_residential_false_jump_25_to_55_with_osm_at_25_stays_25():
  assert limit(55, 25, 25) == pytest.approx(25.0, abs=1e-3)


def test_without_osm_the_rule_is_unchanged():
  for osm in (None, 0.0, -3.0):
    assert limit(55, 25, osm) == pytest.approx(25.0, abs=1e-3), osm
  # The argument left out entirely behaves like None.
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=25 * MPH)
  assert mph(out) == pytest.approx(25.0, abs=1e-3)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), "x", object(), [55 * MPH]])
def test_invalid_osm_never_agrees(bad):
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=25 * MPH, osm_ms=bad)
  assert mph(out) == pytest.approx(25.0, abs=1e-3)


def test_disagreement_over_5_mph_stays_held():
  assert limit(55, 25, 45) == pytest.approx(25.0, abs=1e-3)    # 10 mph apart
  assert limit(55, 25, 48) == pytest.approx(25.0, abs=1e-3)    # 7 mph apart
  assert limit(55, 25, 70) == pytest.approx(25.0, abs=1e-3)    # OpenStreetMap higher than the car map by 15
  assert limit(35, 25, 25) == pytest.approx(25.0, abs=1e-3)    # OpenStreetMap still on the held road


def test_tolerance_is_5_mph_inclusive():
  assert limit(55, 25, 50) == pytest.approx(55.0, abs=1e-3)    # exactly 5 mph below
  assert limit(55, 25, 49.9) == pytest.approx(25.0, abs=1e-3)  # a little more than 5


def test_tolerance_is_5_mph_above_too():
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=25 * MPH, osm_ms=60 * MPH)
  assert mph(out) == pytest.approx(55.0, abs=1e-3)
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=25 * MPH, osm_ms=60.2 * MPH)
  assert mph(out) == pytest.approx(25.0, abs=1e-3)


def test_osm_value_that_is_a_little_off_but_within_tolerance_raises_to_the_car_value():
  """The limit published is the car's (35), never the OpenStreetMap number."""
  out = dashboard_speed_limit_ms(35, 8, 35, 0, vision_phys=0, base_map_ms=0.0, hold_ms=25 * MPH, osm_ms=33.0 * MPH)
  assert mph(out) == pytest.approx(35.0, abs=1e-3)


def test_metric_tolerance_is_8_kph():
  hold = 40 * KPH
  assert dashboard_speed_limit_ms(90, None, None, 1, vision_phys=0, base_map_ms=0.0, hold_ms=hold, osm_ms=82 * KPH) == pytest.approx(90 * KPH)
  assert dashboard_speed_limit_ms(90, None, None, 1, vision_phys=0, base_map_ms=0.0, hold_ms=hold, osm_ms=81 * KPH) == pytest.approx(hold)
  assert dashboard_speed_limit_ms(90, None, None, 1, vision_phys=0, base_map_ms=0.0, hold_ms=hold, osm_ms=None) == pytest.approx(hold)


def test_a_lower_value_is_still_taken_at_once_and_osm_cannot_raise_above_the_candidate():
  assert limit(25, 55, 70) == pytest.approx(25.0, abs=1e-3)
  assert limit(25, 55, 25) == pytest.approx(25.0, abs=1e-3)


def test_nothing_held_returns_the_candidate_with_the_residential_cap_intact():
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=0.0, road_class=6, osm_ms=25 * MPH)
  assert mph(out) == pytest.approx(30.0, abs=1e-3)
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=0.0, road_class=6, osm_ms=55 * MPH)
  assert mph(out) == pytest.approx(30.0, abs=1e-3)
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=0.0, hold_ms=0.0, osm_ms=25 * MPH)
  assert mph(out) == pytest.approx(55.0, abs=1e-3)


def test_equal_candidate_and_hold_is_unchanged():
  assert limit(35, 35, 35) == pytest.approx(35.0, abs=1e-3)
  assert limit(35, 35, 70) == pytest.approx(35.0, abs=1e-3)


def test_a_known_base_map_far_below_the_candidate_is_not_overruled_by_osm():
  """The car's own base map says 25 and the car map says 55: that contradicts the candidate, OpenStreetMap does not overrule it."""
  out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=0, base_map_ms=25 * MPH, hold_ms=25 * MPH, osm_ms=55 * MPH)
  assert mph(out) == pytest.approx(25.0, abs=1e-3)


def test_a_camera_sign_decides_as_before_and_osm_changes_nothing():
  # camera 25 vs candidate 55 with the base map unknown: the camera limit is returned, with or without OpenStreetMap
  for osm in (None, 55 * MPH, 25 * MPH):
    out = dashboard_speed_limit_ms(55, 12, 55, 0, vision_phys=25, base_map_ms=0.0, hold_ms=25 * MPH, osm_ms=osm)
    assert mph(out) == pytest.approx(25.0, abs=1e-3)
  # camera 45 is a real read: accepted
  assert mph(dashboard_speed_limit_ms(45, 10, 45, 0, vision_phys=45, base_map_ms=0.0, hold_ms=25 * MPH)) == pytest.approx(45.0)


def test_legacy_callers_without_the_guard_are_untouched():
  assert mph(dashboard_speed_limit_ms(55, 12, 55, 0)) == pytest.approx(55.0)
  assert mph(dashboard_speed_limit_ms(None, 12, 55, 0, osm_ms=55 * MPH)) == pytest.approx(55.0)


# ---- the car state, with logged-like frame rates ----

class OsmReplay(Replay):
  """Replay with the OpenStreetMap limit (mph, 0 = none) the card hands to the car state each step: state key "osm"."""

  def frame(self):
    self.state.osm_limit_ms = float(self.s.get("osm") or 0.0) * MPH
    return super().frame()


def test_replay_of_the_stuck_25_climbs_with_the_maps_35_55_70():
  """A real 25 sign, then the car map and OpenStreetMap climb 35 / 55 / 70 with no sign read (base map 0 all drive).
  Each rise is taken as soon as OpenStreetMap names it (here 0.5 s after the car map)."""
  car = OsmReplay(osm=25)
  _settle(car, fused=25, vision=25, ui=25, base=0.0)
  out = car.run([(0.0, dict(vision=0)),
                 (1.0, dict(ui=35, fused=35)), (1.5, dict(osm=35)),
                 (6.0, dict(ui=55, fused=55)), (6.5, dict(osm=55)),
                 (12.0, dict(ui=70, fused=70)), (12.5, dict(osm=70))], 16.0)
  assert max(between(out, 0.0, 1.5)) == pytest.approx(25.0, abs=1e-3)       # not before OpenStreetMap agrees
  assert between(out, 2.2, 6.0) and min(between(out, 2.2, 6.0)) == pytest.approx(35.0, abs=1e-3)
  assert max(between(out, 2.2, 6.5)) == pytest.approx(35.0, abs=1e-3)
  assert between(out, 7.2, 12.0) and min(between(out, 7.2, 12.0)) == pytest.approx(55.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(70.0, abs=1e-3)
  assert [round(v) for _, v in out if v > 0][0] == 25


def test_replay_residential_25_to_55_with_osm_at_25_stays_25():
  car = OsmReplay(osm=25)
  _settle(car, fused=25, vision=25, ui=25, base=24.6)
  out = car.run([(0.89, dict(vision=0)), (2.70, dict(base=0.0)), (4.19, dict(ui=55)), (4.43, dict(fused=55))], 40.0)
  assert max(v for _, v in out) == pytest.approx(25.0, abs=1e-3)
  assert car.limit_seen and max(mph(x) for x in car.limit_seen) <= 25.0 + 1e-3


def test_replay_osm_comes_and_goes_without_lowering_the_raised_limit():
  """Once raised, the limit is the new hold: OpenStreetMap dropping out (0) leaves it; a lower real value still wins."""
  car = OsmReplay(osm=55)
  _settle(car, fused=25, vision=25, ui=25, base=0.0)
  out = car.run([(0.0, dict(vision=0, ui=55, fused=55)), (3.0, dict(osm=0)), (6.0, dict(osm=55)), (9.0, dict(fused=35, ui=35))], 12.0)
  assert between(out, 0.5, 9.0) and min(between(out, 0.5, 9.0)) == pytest.approx(55.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(35.0, abs=1e-3)


def test_replay_start_of_drive_5_then_25_with_osm():
  """Held 5 at the start (parking area map limit), then the road's 25: taken once OpenStreetMap says 25."""
  car = OsmReplay(osm=0)
  _settle(car, fused=5, vision=0, ui=5, base=0.0)
  out = car.run([(0.0, dict(ui=25, fused=25)), (3.0, dict(osm=25))], 6.0)
  assert max(between(out, 0.2, 3.0)) == pytest.approx(5.0, abs=1e-3)
  assert out[-1][1] == pytest.approx(25.0, abs=1e-3)


def test_replay_engage_set_follows_the_raised_limit():
  car = OsmReplay(osm=55)
  _settle(car, fused=25, vision=25, ui=25, base=0.0, seconds=0.5)
  car.run([(0.0, dict(vision=0, ui=55, fused=55))], 4.0)
  assert car.limit_seen and mph(car.limit_seen[-1]) == pytest.approx(55.0, abs=1e-3)


def test_osm_change_is_picked_up_without_a_new_can_frame():
  """The cached result is worked out again when osm_limit_ms changes, between two frames."""
  car = OsmReplay(osm=0)
  _settle(car, fused=25, vision=25, ui=25, base=0.0)
  car.run([(0.0, dict(vision=0, ui=55, fused=55))], 1.0)
  assert car.frame() == pytest.approx(25.0, abs=1e-3)
  car.s["osm"] = 55
  assert all((car.n + 1) % k != 1 for k in (10, 40, 50))   # the next step brings no frame
  assert car.frame() == pytest.approx(55.0, abs=1e-3)


def test_carstate_osm_limit_defaults_to_unknown():
  car = Replay()
  assert car.state.osm_limit_ms == 0.0


def test_ui_table_has_the_enum_codes_used_here():
  assert all(UI[k] == CODE[k] for k in CODE if k in UI)
  assert math.isclose(sl.OSM_AGREE_TOL_MPH, 5.0) and math.isclose(sl.OSM_AGREE_TOL_KPH, 8.0)

