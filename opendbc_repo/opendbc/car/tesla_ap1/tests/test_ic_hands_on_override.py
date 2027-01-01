"""AP1 IC hands-on-wheel warning stays suppressed while openpilot is engaged, including during a steering override.

DAS_autopilotHandsOnState on 0x399: 2 while engaged with no hands-on request, 3 is the visual hands-on request.
A driver steering override (ap1DriverYield, often with EPAS hands-on level below 2) must not raise it to 3.
Hands-on level >= 2 still reports 3, and openpilot's own steerRequired driver-monitoring alert still shows 3.
With openpilot disengaged, openpilot sends no 0x399 and the stock frame is forwarded unchanged.
"""
from types import SimpleNamespace

from opendbc.car import structs
from opendbc.car.tesla_ap1 import cluster as c
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.tests.ap1_harness import decode
from opendbc.car.tesla_ap1.values import CAR

STOCK_399 = {"autopilotStatus": 1, "DAS_autopilotHandsOnState": 0, "DAS_statusCounter": 3}


def _controller():
  cp = CarInterface.get_params(CAR.TESLA_AP1_MODELS, {}, [], False, False, False)
  cc = CarInterface(cp).CC
  cc._ic_integration_on = lambda: True
  cc._cluster_model = lambda enabled, ic_on: None
  cc._model_path_for_cluster = lambda enabled, ic_on, model: None
  cc._ic_lanes_poly = lambda enabled, ic_on, curv, model: None
  cc._lead_dist_for_cluster = lambda enabled, ic_on, model: None
  return cc


def _sent_hands_state(cc, enabled=True, hands_on_level=0, steer_required=False, audible=False, now_nanos=1_000_000_000):
  CS = SimpleNamespace(hands_on_level=hands_on_level, cluster_stock={c.AUTOPILOT_STATUS: dict(STOCK_399)})
  CC = structs.CarControl.new_message(enabled=enabled)
  if steer_required:
    CC.hudControl.visualAlert = structs.CarControl.HUDControl.VisualAlert.steerRequired
  if audible:
    CC.hudControl.audibleAlert = structs.CarControl.HUDControl.AudibleAlert.prompt
  frames = cc.cluster_frames(CC, CS, now_nanos)
  out = [dat for addr, dat, bus in frames if addr == c.AUTOPILOT_STATUS]
  if not out:
    return None
  return int(decode(c.AUTOPILOT_STATUS, bytes(out[0]))[1]["DAS_autopilotHandsOnState"])


def test_steering_override_while_engaged_does_not_show_hands_on_warning():
  cc = _controller()
  cc.ap1_yield.active = False
  assert _sent_hands_state(cc, hands_on_level=0) == c.HANDS_ON_NOT_DETECTED
  cc.ap1_yield.active = True
  for level in (0, 1):
    assert _sent_hands_state(cc, hands_on_level=level) == c.HANDS_ON_NOT_DETECTED


def test_hands_on_level_two_still_reports_human_steering():
  cc = _controller()
  cc.ap1_yield.active = False
  assert _sent_hands_state(cc, hands_on_level=2) == c.HANDS_ON_VISUAL


def test_openpilot_steer_required_alert_still_reaches_the_cluster():
  cc = _controller()
  cc.ap1_yield.active = False
  assert _sent_hands_state(cc, steer_required=True) == c.HANDS_ON_VISUAL
  assert _sent_hands_state(cc, steer_required=True, audible=True) == c.HANDS_ON_CHIME_2
  # also while the driver is overriding steering
  cc.ap1_yield.active = True
  assert _sent_hands_state(cc, hands_on_level=0, steer_required=True) == c.HANDS_ON_VISUAL


def test_disengaged_sends_no_cluster_status_so_stock_is_forwarded():
  cc = _controller()
  cc.ap1_yield.active = True
  # never engaged: no post-disengage window, nothing sent
  assert _sent_hands_state(cc, enabled=False, hands_on_level=0) is None
