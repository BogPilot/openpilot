"""Adaptive Accel Near Lead on by default on the Pre-AP Model S only: one-time write, saved values kept, AP1 untouched."""
import pytest

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.common.bogpilot_params import BOGPILOT_PARAMS

KEY, ACK = "AdaptiveAccelLead", "Phase3LongAccelProfilesEnabled"
OTHER = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_MODEL_3", "TOYOTA_RAV4", None)


class FakeParams:
  def __init__(self, **vals):
    self.vals = {k: v for k, v in vals.items() if v is not None}
    self.puts = []
    self.blocks = []

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    self.vals[key] = value
    self.puts.append(key)
    self.blocks.append(block)

  def invalidate(self):
    pass


def run(p, tmp_path):
  return P.apply_preap_adaptive_lead_on_once(p, bogpilot_dir=tmp_path, refresh=False)


def test_registry_default_stays_off_for_every_car():
  assert BOGPILOT_PARAMS[KEY][2] == "0"
  assert P.PREAP_ADAPTIVE_LEAD_ON == {KEY: "1"}


@pytest.mark.parametrize("stored", [None, "0", "0.000000"])
def test_preap_unset_or_still_default_is_written_on_once(tmp_path, stored):
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: stored})
  assert run(p, tmp_path) == [KEY] and p.vals[KEY] == "1" and p.blocks == [True]
  assert P.preap_adaptive_lead_marker_path(tmp_path).exists()
  p.vals[KEY] = "0"                                  # the driver turns it off afterwards
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0", "one time only"


def test_preap_from_car_params_persistent_without_car_model(tmp_path, monkeypatch):
  monkeypatch.setattr(P, "_persistent_fingerprint", lambda params: "TESLA_PREAP_MODELS")
  p = FakeParams(**{KEY: "0"})
  assert run(p, tmp_path) == [KEY]


@pytest.mark.parametrize("saved", ["0", "1"])
def test_a_value_saved_on_the_page_is_never_changed(tmp_path, saved):
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: saved, ACK: "1"})
  assert run(p, tmp_path) == [] and p.vals[KEY] == saved and p.puts == []
  assert P.preap_adaptive_lead_marker_path(tmp_path).exists(), "still once only"


def test_page_adoption_file_toggle_also_counts(tmp_path):
  (tmp_path / ACK).write_text("1")
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "0"})
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


@pytest.mark.parametrize("car", OTHER)
def test_other_cars_are_untouched_and_get_no_marker(tmp_path, car):
  p = FakeParams(CarModel=car, **{KEY: "0"})
  assert run(p, tmp_path) == [] and p.puts == [] and not P.preap_adaptive_lead_marker_path(tmp_path).exists()


def test_full_reset_marker_clear_includes_it(tmp_path):
  P.preap_adaptive_lead_marker_path(tmp_path).write_text("1\n")
  P.clear_ap1_defaults_marker(tmp_path)
  assert not P.preap_adaptive_lead_marker_path(tmp_path).exists()


def test_never_raises(tmp_path):
  class Broken(FakeParams):
    def get(self, key):
      raise RuntimeError("boom")
  assert run(Broken(), tmp_path) == []
