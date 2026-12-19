"""AP2 Model S gets the AP1 Model S distance wheel and Experimental holds; AP2 Model X follows the AP1 Model X rule."""
from types import SimpleNamespace as NS

from opendbc.car.tesla_ap1.phase3_stalk_controls import experimental_supported, stalk_follow_car, supported
from opendbc.car.tesla_ap1.values import CAR


def _cp(fp, long_control=True, dashcam=False, passive=False):
  return NS(carFingerprint=fp, dashcamOnly=dashcam, passive=passive, openpilotLongitudinalControl=long_control)


def test_stalk_follow_cars():
  assert stalk_follow_car(_cp(CAR.TESLA_AP1_MODELS)) and stalk_follow_car(_cp(CAR.TESLA_AP1_MODELS, long_control=False))
  assert stalk_follow_car(_cp(CAR.TESLA_AP2_MODELS)) and stalk_follow_car(_cp(CAR.TESLA_AP2_MODELS, long_control=False))
  # Model X, AP1 or AP2: only with openpilot longitudinal.
  assert stalk_follow_car(_cp(CAR.TESLA_AP1_MODELX)) and not stalk_follow_car(_cp(CAR.TESLA_AP1_MODELX, long_control=False))
  assert stalk_follow_car(_cp(CAR.TESLA_AP2_MODELX)) and not stalk_follow_car(_cp(CAR.TESLA_AP2_MODELX, long_control=False))
  assert not stalk_follow_car(_cp("TESLA_PREAP_MODELS"))
  assert not stalk_follow_car(None)


def test_ap2_experimental_holds_match_ap1():
  for ap1, ap2 in ((CAR.TESLA_AP1_MODELS, CAR.TESLA_AP2_MODELS), (CAR.TESLA_AP1_MODELX, CAR.TESLA_AP2_MODELX)):
    for long_control in (True, False):
      for dashcam in (True, False):
        a, b = _cp(ap1, long_control, dashcam), _cp(ap2, long_control, dashcam)
        assert supported(a) == supported(b)
        assert experimental_supported(a) == experimental_supported(b)
  assert not experimental_supported(_cp(CAR.TESLA_AP2_MODELS, long_control=False))
  assert not supported(_cp(CAR.TESLA_AP2_MODELS, dashcam=True))


def test_ap2_captures_are_not_ap1_detected_with_second_panda():
  from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
  from opendbc.car.tesla_ap1.tests.tinkla_modelx_data import TINKLA_AP2_MODELS, TINKLA_AP2_MODELX
  from opendbc.car.tesla_ap1.values import CANBUS

  mobileye = {0x399: 8, 0x2B9: 8, 0x488: 4}
  def fp(bus0):
    return {0: dict(bus0), 2: dict(mobileye), CANBUS.powertrain: {0x106: 8, 0x116: 6, 0x1F8: 8, 0x256: 8},
            CANBUS.autopilot_powertrain: {0x2BF: 8}}
  assert detect_ap1_candidate(fp(TINKLA_AP2_MODELS)) is None
  assert detect_ap1_candidate(fp(TINKLA_AP2_MODELX)) != CAR.TESLA_AP2_MODELX
