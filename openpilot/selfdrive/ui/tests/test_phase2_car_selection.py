"""Native focused tests for Car Selection; temporary Params only."""
import unittest

from openpilot.selfdrive.ui.bogpilot import phase2_car_selection as cs


class FakeParams:
  def __init__(self):
    self.v = {}
  def get(self, key):
    return self.v.get(key)
  def get_bool(self, key):
    val = self.v.get(key, False)
    if isinstance(val, str):
      return val in ("1", "true", "True")
    return bool(val)
  def put(self, key, value, block=False):
    self.v[key] = value
  def put_bool(self, key, value, block=False):
    self.v[key] = bool(value)
  def remove(self, key):
    self.v.pop(key, None)
  def all_keys(self):
    return list(self.v.keys())


PLATFORMS = {"TESLA_AP1_MODELS": object(), "TESLA_AP1_MODELX": object(), "MOCK": object(), "TOYOTA_RAV4": object()}


class TestPhase2CarSelection(unittest.TestCase):
  def setUp(self):
    self.p = FakeParams()

  def test_default_is_auto(self):
    self.assertEqual(cs.current_choice(self.p), cs.AUTO)
    self.assertEqual(cs.choice_label(self.p), "Auto")
    self.assertFalse(self.p.get_bool(cs.FORCE_KEY))
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (None, False))
    self.assertEqual(cs.selected_fingerprint(self.p, "TOYOTA_RAV4", PLATFORMS), ("TOYOTA_RAV4", False))

  def test_apply_model_s_sets_params_but_detection_wins(self):
    self.assertTrue(cs.apply_choice(self.p, cs.AP1_S, offroad=True))
    self.assertEqual(self.p.get(cs.MODEL_KEY), cs.AP1_S_PLATFORM)
    self.assertEqual(self.p.get(cs.MAKE_KEY), cs.AP1_S_MAKE)
    self.assertEqual(self.p.get(cs.MODEL_NAME_KEY), cs.AP1_S_DOC)
    self.assertTrue(self.p.get_bool(cs.FORCE_KEY))
    self.assertEqual(cs.current_choice(self.p), cs.AP1_S)
    # SAFETY: positively detected different car ALWAYS wins (ForceFingerprint ignored)
    self.assertEqual(cs.selected_fingerprint(self.p, "TOYOTA_RAV4", PLATFORMS), ("TOYOTA_RAV4", False))
    # Only when detection failed
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (cs.AP1_S_PLATFORM, True))

  def test_detected_ap1_wins_even_when_forced(self):
    cs.apply_choice(self.p, cs.AP1_S, offroad=True)
    # detected AP1 + forced = detected wins (used_saved False)
    self.assertEqual(cs.selected_fingerprint(self.p, cs.AP1_S_PLATFORM, PLATFORMS),
                     (cs.AP1_S_PLATFORM, False))

  def test_auto_clears(self):
    cs.apply_choice(self.p, cs.AP1_S, offroad=True)
    self.assertTrue(cs.apply_choice(self.p, cs.AUTO, offroad=True))
    self.assertFalse(bool(cs._text(self.p.get(cs.MODEL_KEY))))
    self.assertFalse(self.p.get_bool(cs.FORCE_KEY))
    self.assertEqual(cs.current_choice(self.p), cs.AUTO)
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (None, False))

  def test_onroad_refuses_writes(self):
    self.assertFalse(cs.apply_choice(self.p, cs.AP1_S, offroad=False))
    self.assertIsNone(self.p.get(cs.MODEL_KEY))

  def test_apply_model_x_sets_params_and_labels(self):
    self.assertFalse(cs.apply_choice(self.p, cs.AP1_X, offroad=False))
    self.assertIsNone(self.p.get(cs.MODEL_KEY))
    self.assertIn(cs.AP1_X, cs.available_choices())
    self.assertEqual(cs.available_choices(), (cs.AUTO, cs.AP1_S, cs.AP1_X, cs.AP2_S, cs.AP2_X, cs.PREAP_S))
    self.assertEqual(cs.CHOICE_LABELS[cs.AP1_X], "Tesla AP1 Model X")
    self.assertNotIn("unavailable", cs.CHOICE_LABELS[cs.AP1_X].lower())
    desc = cs.CHOICE_DESCRIPTIONS[cs.AP1_X]
    for phrase in ("lateral only", "stock cruise", "Same defaults as the AP1 Model S", "automatic detection returns no car",
                   "positively detected", "next time the car starts"):
      self.assertIn(phrase, desc)
    self.assertNotIn("unverified", desc.lower())
    self.assertTrue(cs.apply_choice(self.p, cs.AP1_X, offroad=True))
    self.assertEqual(self.p.get(cs.MODEL_KEY), cs.AP1_X_PLATFORM)
    self.assertEqual(self.p.get(cs.MAKE_KEY), cs.AP1_X_MAKE)
    self.assertEqual(self.p.get(cs.MODEL_NAME_KEY), cs.AP1_X_DOC)
    self.assertEqual(cs.AP1_X_DOC, "Tesla Model X (Autopilot 1) 2016")
    self.assertTrue(self.p.get_bool(cs.FORCE_KEY))
    self.assertEqual(cs.current_choice(self.p), cs.AP1_X)
    self.assertEqual(cs.choice_label(self.p), "Tesla AP1 Model X (forced)")
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (cs.AP1_X_PLATFORM, True))
    self.assertEqual(cs.selected_fingerprint(self.p, "TOYOTA_RAV4", PLATFORMS), ("TOYOTA_RAV4", False))
    self.assertEqual(cs.selected_fingerprint(self.p, cs.AP1_S_PLATFORM, PLATFORMS), (cs.AP1_S_PLATFORM, False))
    self.p.put_bool(cs.FORCE_KEY, False)
    self.assertEqual(cs.choice_label(self.p), "Tesla AP1 Model X (fallback)")
    self.assertTrue(cs.apply_choice(self.p, cs.AUTO, offroad=True))
    self.assertEqual(cs.current_choice(self.p), cs.AUTO)
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (None, False))

  def test_model_x_gets_the_same_profile_as_the_model_s(self):
    import tempfile
    from openpilot.common import bogpilot_ap1_profile as profile
    self.p.put(cs.MODEL_KEY, cs.AP1_X_PLATFORM)
    self.assertTrue(profile.is_ap1(self.p))
    with tempfile.TemporaryDirectory() as tmp:
      written = profile.apply_ap1_defaults_once(self.p, bogpilot_dir=tmp)
    # the full key by key comparison with the Model S is in common/tests/test_ap1_sx_profile_parity.py
    for key in ("ConditionalExperimental", "CECurves", "SidebarMetrics", "Offset1"):
      self.assertIn(key, written)
    model_s = FakeParams()
    model_s.put(cs.MODEL_KEY, cs.AP1_S_PLATFORM)
    self.assertTrue(profile.is_ap1(model_s))

  def test_invalid_saved_platform_ignored(self):
    self.p.put(cs.MODEL_KEY, "NOT_A_REAL_PLATFORM")
    self.p.put_bool(cs.FORCE_KEY, True)
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (None, False))
    self.assertEqual(cs.selected_fingerprint(self.p, "TOYOTA_RAV4", PLATFORMS), ("TOYOTA_RAV4", False))

  def test_saved_without_force_still_fills_none_only(self):
    self.p.put(cs.MODEL_KEY, cs.AP1_S_PLATFORM)
    self.p.put_bool(cs.FORCE_KEY, False)
    self.assertEqual(cs.selected_fingerprint(self.p, None, PLATFORMS), (cs.AP1_S_PLATFORM, True))
    self.assertEqual(cs.selected_fingerprint(self.p, "TOYOTA_RAV4", PLATFORMS), ("TOYOTA_RAV4", False))

  def test_valid_platform_helper(self):
    self.assertTrue(cs.valid_platform(cs.AP1_S_PLATFORM, PLATFORMS))
    self.assertFalse(cs.valid_platform("MOCK", PLATFORMS))
    self.assertFalse(cs.valid_platform("", PLATFORMS))

  def test_labels_document_none_only(self):
    self.assertIn("next time the car starts", cs.CHOICE_DESCRIPTIONS[cs.AUTO])
    self.assertIn("automatic detection returns no car", cs.CHOICE_DESCRIPTIONS[cs.AP1_S])
    self.assertIn("positively detected", cs.CHOICE_DESCRIPTIONS[cs.AP1_S])


if __name__ == "__main__":
  unittest.main()


class TestPreapChoice(unittest.TestCase):
  def setUp(self):
    self.p = FakeParams()

  def test_preap_choice_writes_the_platform_and_detection_still_wins(self):
    from opendbc.car.values import PLATFORMS
    p = self.p
    self.assertTrue(cs.apply_choice(p, cs.PREAP_S, offroad=True))
    self.assertEqual(p.get(cs.MODEL_KEY), "TESLA_PREAP_MODELS")
    self.assertEqual(cs.current_choice(p), cs.PREAP_S)
    self.assertEqual(cs.selected_fingerprint(p, None, PLATFORMS), ("TESLA_PREAP_MODELS", True))
    self.assertEqual(cs.selected_fingerprint(p, "TESLA_AP1_MODELS", PLATFORMS), ("TESLA_AP1_MODELS", False))
    self.assertFalse(cs.apply_choice(p, cs.AUTO, offroad=False))       # offroad only
    self.assertTrue(cs.apply_choice(p, cs.AUTO, offroad=True))
    self.assertEqual(cs.current_choice(p), cs.AUTO)
