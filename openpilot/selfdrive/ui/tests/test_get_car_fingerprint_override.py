"""Car Selection UI -> real Params -> get_car(fingerprint_override) -> CarParams consumer contract.

Drives the real car_helpers.get_car with detection stubbed to fail/succeed. Requires the native
(AGNOS/py3.12 with tqdm, capnp, compiled Params) environment.
"""
import os
import tempfile
import unittest
from unittest import mock

from opendbc.car import car_helpers
from opendbc.car.car_helpers import get_car
from openpilot.selfdrive.ui.bogpilot import phase2_car_selection as sel

CPS = car_helpers.CarParams.FingerprintSource


def _run(params, detected=None, source=None, fingerprints=None):
  buses = {} if fingerprints is None else fingerprints
  fp = (detected, buses, "", [], source if source is not None else CPS.can, True)
  with mock.patch.object(car_helpers, "fingerprint", return_value=fp):
    return get_car(lambda *a, **k: [], lambda *a, **k: None, lambda *_: None, False, False, None,
                   fingerprint_override=lambda d: sel.selected_fingerprint(params, d))


class TestGetCarOverride(unittest.TestCase):
  def setUp(self):
    self._tmp = tempfile.TemporaryDirectory()
    self._old = os.environ.get("PARAMS_ROOT")
    os.environ["PARAMS_ROOT"] = self._tmp.name
    from openpilot.common.params import Params
    self.p = Params()

  def tearDown(self):
    if self._old is None:
      os.environ.pop("PARAMS_ROOT", None)
    else:
      os.environ["PARAMS_ROOT"] = self._old
    self._tmp.cleanup()

  def test_fresh_install_is_auto_and_unchanged(self):
    self.assertEqual(sel.current_choice(self.p), sel.AUTO)
    self.assertEqual(_run(self.p).CP.carFingerprint, "MOCK")

  def test_ui_apply_model_s_forces_ap1_when_detection_fails(self):
    self.assertTrue(sel.apply_choice(self.p, sel.AP1_S, offroad=True))
    CI = _run(self.p)
    self.assertEqual(CI.CP.carFingerprint, "TESLA_AP1_MODELS")
    self.assertEqual(CI.CP.fingerprintSource, CPS.fixed)

  def test_ui_auto_clears_params_and_returns_mock(self):
    sel.apply_choice(self.p, sel.AP1_S, offroad=True)
    sel.apply_choice(self.p, sel.AUTO, offroad=True)
    self.assertFalse(self.p.get(sel.MODEL_KEY))
    self.assertFalse(self.p.get_bool(sel.FORCE_KEY))
    self.assertEqual(_run(self.p).CP.carFingerprint, "MOCK")

  def test_detected_car_never_overridden_even_when_forced(self):
    from types import SimpleNamespace
    sel.apply_choice(self.p, sel.AP1_S, offroad=True)

    class FakeInterface:
      def __init__(self, CP):
        self.CP = CP

      @staticmethod
      def get_params(candidate, *a, **k):
        return SimpleNamespace(carFingerprint=candidate, fingerprintSource=None)

    with mock.patch.dict(car_helpers.interfaces, {"FAKE_DETECTED_CAR": FakeInterface}):
      CI = _run(self.p, detected="FAKE_DETECTED_CAR")
    self.assertEqual(CI.CP.carFingerprint, "FAKE_DETECTED_CAR")
    self.assertNotEqual(CI.CP.fingerprintSource, CPS.fixed)

  def test_onroad_apply_refused_no_params_written(self):
    self.assertFalse(sel.apply_choice(self.p, sel.AP1_S, offroad=False))
    self.assertEqual(_run(self.p).CP.carFingerprint, "MOCK")

  def test_model_x_used_when_detection_fails(self):
    self.assertTrue(sel.apply_choice(self.p, sel.AP1_X, offroad=True))
    self.assertEqual(self.p.get(sel.MODEL_KEY), "TESLA_AP1_MODELX")
    CI = _run(self.p)
    self.assertEqual(str(CI.CP.carFingerprint), "TESLA_AP1_MODELX")
    self.assertEqual(CI.CP.fingerprintSource, CPS.fixed)

  def test_detected_model_s_not_overridden_by_saved_model_x(self):
    from opendbc.car.tesla_ap1.tests.tinkla_modelx_data import TINKLA_AP1_MODELS_VARIANTS
    sel.apply_choice(self.p, sel.AP1_X, offroad=True)
    buses = {0: dict(TINKLA_AP1_MODELS_VARIANTS[0]), 2: {0x399: 8, 0x2B9: 8, 0x488: 4}}
    CI = _run(self.p, detected=None, fingerprints=buses)
    self.assertEqual(str(CI.CP.carFingerprint), "TESLA_AP1_MODELS")
    self.assertEqual(CI.CP.fingerprintSource, CPS.can)

  def test_ap2_used_when_detection_fails(self):
    for choice, platform in ((sel.AP2_S, "TESLA_AP2_MODELS"), (sel.AP2_X, "TESLA_AP2_MODELX")):
      self.assertTrue(sel.apply_choice(self.p, choice, offroad=True))
      self.assertEqual(self.p.get(sel.MODEL_KEY), platform)
      self.assertEqual(sel.current_choice(self.p), choice)
      CI = _run(self.p)
      self.assertEqual(str(CI.CP.carFingerprint), platform)
      self.assertEqual(CI.CP.fingerprintSource, CPS.fixed)
      # A user-fixed model is taken as given, as for the AP1 cars (no chassis re-check, so not dashcam on an empty
      # capture), but with no second panda traffic there is no openpilot longitudinal.
      ap1_twin = {"TESLA_AP2_MODELS": sel.AP1_S, "TESLA_AP2_MODELX": sel.AP1_X}[platform]
      self.assertTrue(sel.apply_choice(self.p, ap1_twin, offroad=True))
      self.assertEqual(CI.CP.dashcamOnly, _run(self.p).CP.dashcamOnly)
      self.assertFalse(CI.CP.openpilotLongitudinalControl)

  def test_forced_ap2_never_replaces_a_positive_detection(self):
    sel.apply_choice(self.p, sel.AP2_X, offroad=True)
    self.assertEqual(str(_run(self.p, detected="TESLA_AP1_MODELX").CP.carFingerprint), "TESLA_AP1_MODELX")
    self.assertEqual(str(_run(self.p, detected="TESLA_AP1_MODELS").CP.carFingerprint), "TESLA_AP1_MODELS")
    sel.apply_choice(self.p, sel.AP2_S, offroad=True)
    self.assertEqual(str(_run(self.p, detected="TESLA_AP1_MODELS").CP.carFingerprint), "TESLA_AP1_MODELS")
    self.assertEqual(str(_run(self.p, detected="TESLA_AP1_MODELX").CP.carFingerprint), "TESLA_AP1_MODELX")
    self.assertEqual(str(_run(self.p, detected="TESLA_PREAP_MODELS").CP.carFingerprint), "TESLA_PREAP_MODELS")

  def test_ap2_without_force_never_replaces_a_detection(self):
    sel.apply_choice(self.p, sel.AP2_S, offroad=True)
    self.p.put_bool(sel.FORCE_KEY, False, block=True)
    self.assertEqual(str(_run(self.p, detected="TESLA_AP1_MODELS").CP.carFingerprint), "TESLA_AP1_MODELS")

  def test_default_signature_without_override_unchanged(self):
    fp = (None, {}, "", [], CPS.can, True)
    with mock.patch.object(car_helpers, "fingerprint", return_value=fp):
      CI = get_car(lambda *a, **k: [], lambda *a, **k: None, lambda *_: None, False, False, None)
    self.assertEqual(CI.CP.carFingerprint, "MOCK")


if __name__ == "__main__":
  unittest.main()
