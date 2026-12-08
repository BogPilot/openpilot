"""card sends bogpilotCarGps once per new 0x3D8 frame (bogpilot_card.bogpilot_car_gps_msg), never on a car without it.
Test positions are made up."""
from types import SimpleNamespace

from opendbc.car.tesla_ap1.car_gps import CarGps
from openpilot.selfdrive.car.bogpilot_card import bogpilot_car_gps_msg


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
