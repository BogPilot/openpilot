"""Pre-AP with Comma Pedal: a pull engage takes openpilot 1.0's starting max speed floor (25 mph / 40 km/h), the higher of the current
speed and the floor. What stays as it was: a tip entry (current speed, the AP1 tap rules), a restored last set, a SetSpeedLimit set,
and the from-stop speed at a standstill with Pre-AP From-Stop Speed or Pre AP Auto Speed ON. AP1 Model S / X (pcmCruise) never reach this code.
Sim is the card call order from test_preap_restore_last_set.py."""
from pathlib import Path
import pytest
from openpilot.common.constants import CV
from openpilot.selfdrive.car import cruise
from openpilot.selfdrive.car.cruise import VCruiseHelper, preap_engage_floor_kph, preap_engage_kph
from openpilot.selfdrive.controls.tests.test_preap_restore_last_set import Sim, NS, _first_full_at, FROM_STOP_KPH, LIGHT_UP, LIGHT_DOWN, DEEP_UP, MPH


def test_floor_values_are_25_mph_and_40_kph():
  assert preap_engage_floor_kph(False) == pytest.approx(25 * MPH)
  assert preap_engage_floor_kph(True) == 40.0
  assert preap_engage_floor_kph(True) == cruise.V_CRUISE_INITIAL


def test_default_pull_is_the_higher_of_current_speed_and_the_floor():
  for v, want in ((0.0, 25.0), (10.0, 25.0), (24.6, 25.0), (25.0, 25.0), (30.0, 30.0), (64.6, 65.0)):
    s = Sim()
    assert _first_full_at(s, v) == want                  # first pull's display set and the FULL capture agree
  s = Sim()
  s.v = 10.0
  assert s.pull_engage() == 25.0                          # the first pull (steering only) already shows the floor


def test_metric_floor_is_40_kph():
  for v, want in ((0.0, 40.0), (20.0, 40.0), (39.0, 40.0), (80.0, 80.0)):
    s = Sim(metric=True)
    assert _first_full_at(s, v) == want


def test_floor_off_restores_the_011_behaviour(monkeypatch):
  monkeypatch.setattr(cruise, "PREAP_ENGAGE_FLOOR", False)
  s = Sim()
  assert _first_full_at(s, 10.0) == 10.0
  s0 = Sim()
  assert _first_full_at(s0, 0.0) == 0.0


def test_limit_set_wins_over_the_floor():
  s = Sim()
  assert _first_full_at(s, 20.0, limit_kph=20 * MPH) == pytest.approx(20.0, abs=0.5)   # limit + offset, not raised to 25


def test_a_restored_last_set_below_the_floor_is_kept():
  s = Sim()
  _first_full_at(s, 50.0)
  assert s.tip(LIGHT_DOWN) < 50.0
  s.v = 18.0
  s.tip(DEEP_UP)
  s.brake_to_steering_only()
  last = s.mph()
  s.cancel()
  s.v = 30.0
  s.pull_engage()
  assert s.double_pull_full() == last                     # a pull re-engage restores the driver's set, whatever it is


def test_re_engage_after_floor_set_restores_the_floor_set():
  s = Sim()
  _first_full_at(s, 10.0)                                 # 25 mph set
  s.cancel()
  s.v = 12.0
  s.pull_engage()
  assert s.double_pull_full() == 25.0                     # restored, same as the floor here


def test_tip_entry_latches_the_current_speed_not_the_floor():
  s = Sim()
  s.v = 10.0
  s.pull_engage()
  assert s.tip_full(LIGHT_UP) == 10.0                     # the AP1 tap rules latch the current speed; no raise to 25 mph
  assert s.tip(LIGHT_UP) == 11.0                          # later taps step normally (+1)
  s2 = Sim()
  s2.v = 30.0
  s2.pull_engage()
  assert s2.tip_full(LIGHT_DOWN) == 30.0
  assert s2.tip(LIGHT_DOWN) == 29.0


def test_from_stop_toggle_on_keeps_the_from_stop_speed_at_a_stop_and_the_floor_when_rolling():
  s = Sim(from_stop=True)
  s.v = 0.0
  assert s.pull_engage() == 15.0
  assert s.double_pull_full() == 15.0                     # exactly the from-stop speed, not raised to 25
  s2 = Sim(from_stop=True)
  assert _first_full_at(s2, 10.0) == 25.0                 # rolling pull below the floor: the floor (the from-stop 15 is lower)
  s3 = Sim(from_stop=True)
  assert _first_full_at(s3, 40.0) == 40.0


def test_from_stop_above_the_floor_still_raises_a_slow_pull(monkeypatch):
  h = VCruiseHelper(NS(pcmCruise=False, carFingerprint="TESLA_PREAP_MODELS"))
  h.capture_preap_full(10 * CV.MPH_TO_MS, 0.0, is_metric=False, from_stop_kph=30 * MPH)
  assert h.v_cruise_kph == pytest.approx(30 * MPH)


def test_auto_speed_on_uses_from_stop_at_a_stop_the_floor_rolling_and_never_restores():
  s = Sim(auto_speed=True)
  s.v = 0.0
  assert s.pull_engage() == 15.0
  assert s.double_pull_full() == 15.0
  s.cancel()
  s.v = 10.0
  s.pull_engage()
  assert s.double_pull_full() == 25.0                     # no restore with Auto Speed ON; rolling takes the floor


def test_from_stop_off_standstill_pull_waits_for_the_driver_at_the_floor_speed():
  s = Sim()
  s.v = 0.0
  assert s.pull_engage() == 25.0
  assert s.double_pull_full() == 25.0
  assert s.h.preap_last_set_kph == pytest.approx(25 * MPH)


def test_helper_without_the_preap_args_is_the_stock_path():
  h = VCruiseHelper(NS(pcmCruise=False, carFingerprint="TESLA_PREAP_MODELS"))
  h.initialize_v_cruise(NS(vEgo=5.0, buttonEvents=[]), False, 0.0)
  assert h.v_cruise_kph == cruise.V_CRUISE_INITIAL


def test_ap1_and_pcm_cruise_never_use_the_floor():
  h = VCruiseHelper(NS(pcmCruise=True, carFingerprint="TESLA_AP1_MODELS"))
  h.initialize_v_cruise(NS(vEgo=0.0, buttonEvents=[]), False, 0.0, preap_from_stop_kph=0.0, is_metric=False)
  assert h.v_cruise_kph == cruise.V_CRUISE_UNSET           # the car's cruise owns the set; initialize_v_cruise returns at once


def test_card_passes_the_tip_entry_flag_to_the_capture():
  src = (Path(__file__).resolve().parents[2] / "car" / "card.py").read_text()
  assert "from_stop_kph=from_stop,\n                                               tip_entry=tip_entry)" in src
