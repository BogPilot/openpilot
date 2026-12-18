"""The car's own GPS from chassis CAN (car_gps.py): 0x3D8 decode, 0x2F8 heading / speed, one decode per new frame, and the
S, X and Pre-AP parsers reading it at frequency 0 (no canValid effect). Test positions are made up."""
import math
from types import SimpleNamespace

from openpilot.selfdrive.car.tesla.compat097 import CANParser
from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.selfdrive.car.tesla import car_gps as G
from openpilot.selfdrive.car.tesla.carstate import CarState as Ap1CarState
from openpilot.selfdrive.car.tesla.preap.carstate import PreApCarState
from openpilot.selfdrive.car.tesla.values import CAR

DBC_AP1 = "tesla_ap1_can"
SEC = 1_000_000_000


def parser():
  return CANParser(DBC_AP1, [(G.MSG, float("nan")), (G.SPEED_MSG, float("nan"))], 0)


def send(cp, t, name, values):
  addr, dat, _ = CANPacker(DBC_AP1).make_can_msg(name, 0, values)
  cp.update([(t, [(addr, dat, 0)])])


def loc(lat=0.5, lon=-0.5, acc=1.6):
  return {"MCU_latitude": lat, "MCU_longitude": lon, "MCU_gpsAccuracy": acc}


def spd(heading=90.0, kph=36.0, mia=0):
  return {"UI_gpsVehicleHeading": heading, "UI_gpsVehicleSpeed": kph, "UI_gpsNmeaMIA": mia}


def test_decode_and_one_update_per_frame():
  cp, g = parser(), G.CarGps()
  assert not g.update(cp) and g.frame_nanos == 0                       # no frame yet: nothing, ever
  send(cp, 10 * SEC, G.SPEED_MSG, spd())
  send(cp, 10 * SEC + 1000, G.MSG, loc(0.5, -0.5, 1.6))
  assert g.update(cp)
  assert g.frame_nanos == 10 * SEC + 1000
  assert math.isclose(g.latitude, 0.5, abs_tol=1e-6) and math.isclose(g.longitude, -0.5, abs_tol=1e-6)
  assert math.isclose(g.accuracy, 1.6, abs_tol=0.01)
  assert math.isclose(g.heading, 90.0, abs_tol=0.01) and math.isclose(g.speed, 10.0, abs_tol=0.01)
  assert not g.update(cp)                                              # same frame: not decoded again
  send(cp, 11 * SEC, G.MSG, loc(-0.25, 0.75, 25.4))
  assert g.update(cp) and math.isclose(g.latitude, -0.25, abs_tol=1e-6) and math.isclose(g.longitude, 0.75, abs_tol=1e-6)
  assert math.isclose(g.accuracy, 25.4, abs_tol=0.01)


def test_heading_and_speed_only_from_a_fresh_frame_with_the_gps_feed_present():
  cp, g = parser(), G.CarGps()
  send(cp, 10 * SEC, G.SPEED_MSG, spd(mia=1))
  send(cp, 10 * SEC, G.MSG, loc())
  g.update(cp)
  assert math.isnan(g.heading) and math.isnan(g.speed)                # the car says its GPS feed is missing
  send(cp, 11 * SEC, G.SPEED_MSG, spd())
  send(cp, 11 * SEC, G.MSG, loc())
  g.update(cp)
  assert math.isclose(g.heading, 90.0, abs_tol=0.01)
  send(cp, 11 * SEC + int(G.SPEED_MAX_AGE_S * SEC) + SEC, G.MSG, loc())   # 0x2F8 stopped
  g.update(cp)
  assert math.isnan(g.heading) and math.isnan(g.speed)


def test_fill_builds_the_message():
  from openpilot.cereal import messaging
  cp, g = parser(), G.CarGps()
  send(cp, 10 * SEC, G.SPEED_MSG, spd())
  send(cp, 10 * SEC, G.MSG, loc())
  g.update(cp)
  msg = messaging.new_message("bogpilotCarGps")
  g.fill(msg.bogpilotCarGps)
  m = msg.bogpilotCarGps
  assert m.frameNanos == 10 * SEC and math.isclose(m.latitude, 0.5, abs_tol=1e-6) and math.isclose(m.speed, 10.0, abs_tol=0.01)


def _messages(parser):
  return {s.name: s for s in parser.message_states.values()}


def test_s_x_and_preap_read_it_at_frequency_zero_on_chassis():
  for cls, fp in ((Ap1CarState, CAR.TESLA_AP1_MODELS), (Ap1CarState, CAR.TESLA_AP1_MODELX), (PreApCarState, CAR.TESLA_PREAP_MODELS)):
    parsers = cls.get_can_parsers(SimpleNamespace(carFingerprint=fp, openpilotLongitudinalControl=False))
    st = _messages(parsers[Bus.chassis])
    assert G.MSG in st and G.SPEED_MSG in st, fp
    assert not st[G.MSG].frequency > 0, fp                            # frequency 0: a car without it keeps canValid
    assert G.MSG not in _messages(parsers[Bus.cam]), fp


def test_carstate_keeps_it_out_of_carstate_output():
  cp = SimpleNamespace(carFingerprint=CAR.TESLA_AP1_MODELX, openpilotLongitudinalControl=False)
  cs, parsers = Ap1CarState(cp), Ap1CarState.get_can_parsers(cp)
  assert isinstance(cs.car_gps, G.CarGps) and cs.car_gps.frame_nanos == 0
  send(parsers[Bus.chassis], 5 * SEC, G.MSG, loc())
  ret = cs.update(parsers)
  assert cs.car_gps.frame_nanos == 5 * SEC
  text = str(ret.to_dict()) if hasattr(ret, "to_dict") else str(ret)
  assert "MCU_" not in text and "carGps" not in text                  # the position is not in carState (it is logged)
