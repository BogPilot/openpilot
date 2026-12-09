"""card sends bogpilotCarGps once per new 0x3D8 frame (bogpilot_card.bogpilot_car_gps_msg), never on a car without it.
Test positions are made up."""
import pathlib
from types import SimpleNamespace

from opendbc.car.tesla_ap1.car_gps import CarGps
from unittest import mock

from openpilot.selfdrive.car.bogpilot_card import CarGpsLive, bogpilot_car_gps_msg, bogpilot_car_state_msg
from openpilot.system.bogpilot import car_gps_check as cgc


def test_one_message_per_new_frame():
  g = CarGps()
  cs = SimpleNamespace(car_gps=g)
  assert bogpilot_car_gps_msg(cs, 0, True) == (None, 0)                    # no frame yet
  g.frame_nanos, g.latitude, g.longitude, g.accuracy, g.heading, g.speed = 5, 0.5, -0.5, 1.6, 90.0, 10.0
  msg, sent = bogpilot_car_gps_msg(cs, 0, False)
  assert sent == 5 and msg.valid is False
  m = msg.bogpilotCarGps
  assert (m.frameNanos, m.latitude, m.longitude) == (5, 0.5, -0.5) and abs(m.accuracy - 1.6) < 1e-6
  assert bogpilot_car_gps_msg(cs, sent, True) == (None, 5)                 # same frame: not sent again


def test_other_cars_never_send():
  for cs in (None, SimpleNamespace(), SimpleNamespace(car_gps=object()), SimpleNamespace(car_gps=SimpleNamespace(frame_nanos=9))):
    assert bogpilot_car_gps_msg(cs, 0, True) == (None, 0)


# --- bogpilotCarState.carGpsOk: the map feed's own car GPS test, for the no-GPS icon

S = 1_000_000_000


def _gps(frame_s, acc=1.6, speed=10.0, heading=90.0, lat=0.5, lon=-0.5):
  g = CarGps()
  g.frame_nanos, g.latitude, g.longitude = int(frame_s * S), lat, lon
  g.accuracy, g.heading, g.speed = acc, heading, speed
  return SimpleNamespace(car_gps=g)


def test_car_gps_ok_on_a_fresh_good_fix():
  live = CarGpsLive()
  assert live.update(_gps(10.0, speed=0.0, heading=float("nan")), int(10.5 * S))    # parked: no heading needed
  live = CarGpsLive()
  assert live.update(_gps(10.0), int(10.5 * S))
  assert live.update(_gps(10.0), int(11.9 * S))           # same frame, still within 2 s
  assert not live.update(_gps(10.0), int(12.1 * S))       # no new frame for over 2 s: stale


def test_car_gps_not_ok():
  cases = {
    "accuracy at the top of the scale": _gps(10.0, acc=25.4),
    "no accuracy": _gps(10.0, acc=0.0),
    "no speed (0x2F8 missing or the car's GPS feed lost)": _gps(10.0, speed=float("nan")),
    "null island": _gps(10.0, lat=0.0, lon=0.0),
  }
  for name, cs in cases.items():
    assert not CarGpsLive().update(cs, int(10.5 * S)), name


def test_car_gps_not_ok_on_other_cars_or_without_substitution():
  for cs in (None, SimpleNamespace(), SimpleNamespace(car_gps=object()), SimpleNamespace(car_gps=CarGps())):
    assert not CarGpsLive().update(cs, int(10.5 * S))
  with mock.patch.object(cgc, "SUBSTITUTE_CAR_GPS", False):
    assert not CarGpsLive().update(_gps(10.0), int(10.5 * S))


def test_car_gps_frozen_while_moving_is_not_ok():
  live = CarGpsLive()
  assert live.update(_gps(1.0), int(1.1 * S))
  assert live.update(_gps(2.0), int(2.1 * S))              # one repeated frame: allowed (car GPS out of step)
  assert not live.update(_gps(3.0), int(3.1 * S))          # a second one while moving: not live


def test_car_state_msg_carries_the_flag():
  from opendbc.car import structs
  CS = structs.CarState()
  CS.canValid = True
  assert bogpilot_car_state_msg(CS).bogpilotCarState.carGpsOk is False
  assert bogpilot_car_state_msg(CS, True).bogpilotCarState.carGpsOk is True


def test_card_sends_the_flag_in_the_20hz_message_only():
  src = (pathlib.Path(__file__).resolve().parents[1] / "card.py").read_text()
  assert src.count("self.car_gps_live.update(") == 1
  assert src.count("bogpilot_car_state_msg(CS, car_gps_ok)") == 1
