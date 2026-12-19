"""Deceleration Profile Eco+ on every legacy Tesla (AP1 Model S, AP1 Model X, Pre-AP Model S): the default, and a ONE-TIME forced write
(marker DecelProfileForcedEcoPlus1) for devices updated from an earlier build, even over a saved Eco or Standard. After that the
driver's own choice stays: a later change, a reset and a restored backup are never forced again. No other car is touched."""
import pytest

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.common.bogpilot_params import BOGPILOT_PARAMS

KEY, ACK, MARKER = "DecelerationProfile", "Phase3LongAccelProfilesEnabled", "DecelProfileForcedEcoPlus1"
LEGACY = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS")
OTHER = ("TESLA_MODEL_3", "TOYOTA_RAV4", None)   # AP2 / AP2.5 now get the legacy Tesla Eco+ decel default


class FakeParams:
  def __init__(self, **vals):
    self.vals = {k: v for k, v in vals.items() if v is not None}
    self.puts, self.blocks = [], []

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    self.vals[key] = value
    self.puts.append(key)
    self.blocks.append(block)

  def invalidate(self):
    pass


def run(p, d):
  return P.apply_legacy_tesla_decel_eco_plus_once(p, bogpilot_dir=d, refresh=False)


def marker(d):
  return P.decel_profile_marker_path(d)


def test_registry_default_stays_for_other_cars_and_the_force_is_eco_plus():
  assert BOGPILOT_PARAMS[KEY] == ("PERSISTENT", "INT", "1", 2, "0")        # shared registry default, other cars unchanged
  assert P.DECEL_PROFILE_ECO_PLUS == {KEY: "2"} and P.DECEL_PROFILE_MARKER_NAME == MARKER


@pytest.mark.parametrize("car", LEGACY)
def test_every_legacy_tesla_starts_on_eco_plus_from_both_profile_tables(car):
  assert P.legacy_tesla_decel_values(FakeParams(CarModel=car)) == {KEY: "2"}
  assert P.AP1_PARAM_PROFILE[KEY] == "2" and P.LEGACY_TESLA_LONG_PROFILE[P._ACK_PROFILES][KEY] == "2"


@pytest.mark.parametrize("car", OTHER)
def test_other_cars_have_no_eco_plus_default(car):
  assert P.legacy_tesla_decel_values(FakeParams(CarModel=car)) == {}


@pytest.mark.parametrize("car", LEGACY)
@pytest.mark.parametrize("stored,ack", [(None, None), ("0", None), ("1", None), ("1", "1"), ("0", "1"), ("2", None), ("1.000000", "1")])
def test_forced_once_on_every_legacy_tesla_whatever_was_saved(tmp_path, car, stored, ack):
  p = FakeParams(CarModel=car, **{KEY: stored, ACK: ack})
  written = run(p, tmp_path)
  assert P.values_equal(p.vals[KEY], "2") and marker(tmp_path).exists()
  if P.values_equal(stored, "2"):
    assert written == [] and p.puts == []
  else:
    assert written == [KEY] and p.blocks == [True]


def test_adoption_file_does_not_stop_the_force(tmp_path):
  (tmp_path / ACK).write_text("1")
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "1"})
  assert run(p, tmp_path) == [KEY] and p.vals[KEY] == "2"


@pytest.mark.parametrize("car", LEGACY)
@pytest.mark.parametrize("later", ["0", "1"])
def test_a_later_choice_after_the_force_is_respected(tmp_path, car, later):
  p = FakeParams(CarModel=car, **{KEY: "1"})
  assert run(p, tmp_path) == [KEY] and p.vals[KEY] == "2"
  p.vals[KEY] = later                                 # the driver changes it afterwards
  for _ in range(3):                                  # every later start
    assert run(p, tmp_path) == [] and p.vals[KEY] == later


def test_value_is_written_before_the_marker(tmp_path, monkeypatch):
  seen = []
  real = P._write_marker_durable
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "1"})
  monkeypatch.setattr(P, "_write_marker_durable", lambda m, t: (seen.append(p.vals.get(KEY)), real(m, t)))
  run(p, tmp_path)
  assert seen == ["2"]


def test_from_car_params_persistent_without_car_model(tmp_path, monkeypatch):
  monkeypatch.setattr(P, "_persistent_fingerprint", lambda params: "TESLA_PREAP_MODELS")
  p = FakeParams(**{KEY: "1"})
  assert run(p, tmp_path) == [KEY]


@pytest.mark.parametrize("car", OTHER)
def test_other_cars_and_unknown_car_untouched_and_no_marker(tmp_path, car):
  p = FakeParams(CarModel=car, **{KEY: "1"})
  assert run(p, tmp_path) == [] and p.puts == [] and not marker(tmp_path).exists()


def test_unknown_car_first_then_forced_when_the_car_is_known(tmp_path):
  p = FakeParams(**{KEY: "1"})
  assert run(p, tmp_path) == [] and not marker(tmp_path).exists()
  p.vals["CarModel"] = "TESLA_PREAP_MODELS"
  assert run(p, tmp_path) == [KEY] and p.vals[KEY] == "2"


def test_a_choice_made_before_the_first_force_stays(tmp_path):
  p = FakeParams(**{KEY: "2"})
  assert run(p, tmp_path) == []                       # car not known yet at this start
  p.vals.update(CarModel="TESLA_AP1_MODELS", **{KEY: "0"})
  assert P.mark_decel_profile_choice(tmp_path)        # what the Settings change does (configure())
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_settings_change_marks_the_choice(tmp_path, monkeypatch):
  from openpilot.selfdrive.controls.lib.phase3_long_accel import configure
  from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store
  monkeypatch.setattr(P, "BOGPILOT_DIR", tmp_path)
  store = Store()
  configure(store, KEY, 0)
  assert marker(tmp_path).exists() and store.values[KEY] == 0
  p = FakeParams(CarModel="TESLA_AP1_MODELX", **{KEY: "0"})
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_other_settings_changes_do_not_mark(tmp_path, monkeypatch):
  from openpilot.selfdrive.controls.lib.phase3_long_accel import configure
  from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store
  monkeypatch.setattr(P, "BOGPILOT_DIR", tmp_path)
  configure(Store(), "AccelerationProfile", 1)
  configure(Store(), "AdaptiveAccelLead", False)
  assert not marker(tmp_path).exists()


def test_reset_keeps_the_marker(tmp_path):
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "1"})
  assert run(p, tmp_path) == [KEY]
  P.clear_ap1_defaults_marker(tmp_path)               # "Reset BogPilot Settings to Defaults" clears the profile markers
  assert marker(tmp_path).exists(), "the force is once per device, never re-armed by a reset"
  p.vals[KEY] = "0"
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_shipping_reset_gets_eco_plus_back_through_the_default_rule_on_every_legacy_tesla(tmp_path):
  from openpilot.system.bogpilot import toggle_reset
  assert toggle_reset.shipping_defaults()[KEY] == "1"      # the shared registry default; the legacy default rule moves it
  for car in LEGACY:
    d = tmp_path / car
    d.mkdir()
    p = FakeParams(CarModel=car, **{KEY: "1"})             # the value a shipping reset writes
    assert P.apply_legacy_tesla_long_defaults_once(p, bogpilot_dir=d, refresh=False)
    assert p.vals[KEY] == "2"


def test_marker_is_outside_every_backup_and_restore_scope():
  from openpilot.system.bogpilot import settings_backup, toggle_reset
  from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_feature_specs import FEATURE_SPECS
  assert MARKER not in settings_backup.FILE_KEYS and MARKER not in settings_backup.SETTING_KEYS
  assert MARKER not in FEATURE_SPECS and MARKER not in toggle_reset.RESET_KEYS and MARKER not in toggle_reset.UNSET_ALL
  assert MARKER not in BOGPILOT_PARAMS
  assert KEY in settings_backup.SETTING_KEYS and KEY in FEATURE_SPECS   # the value itself is backed up and restored


@pytest.mark.parametrize("restored", ["0", "1", "2"])
def test_backup_restored_after_the_marker_keeps_the_saved_value(tmp_path, restored):
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "1"})
  assert run(p, tmp_path) == [KEY]
  p.vals[KEY] = restored                              # Toggle Backups restore writes the saved value
  for _ in range(2):
    assert run(p, tmp_path) == [] and p.vals[KEY] == restored


def test_startup_hook_runs_it_after_the_other_one_time_defaults():
  from openpilot.system.manager import bogpilot_startup as BS
  src = open(BS.__file__).read()
  call = "apply_legacy_tesla_decel_eco_plus_once(params, bogpilot_dir=directory)"
  assert call in src and 'f"legacy-tesla-decel:{len(changed)}"' in src
  assert src.index("apply_legacy_tesla_long_defaults_once(params") < src.index(call)
  assert src.index('"ap1:suppressed-stock-reset"') < src.index(call)   # never after a reset to stock


@pytest.mark.parametrize("car", LEGACY)
def test_startup_end_to_end_once(tmp_path, monkeypatch, car):
  from openpilot.system.manager import bogpilot_startup as BS
  from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  p = MemoryParams()
  p.values.update(CarModel=car, **{KEY: "0", ACK: "1"})      # a saved Standard: the default rules keep it, the one-time force moves it
  first = BS.after_defaults(p, file_root=tmp_path)
  assert "legacy-tesla-decel:1" in first.events and str(p.values[KEY]) == "2" and (tmp_path / MARKER).exists()
  p.values[KEY] = "1"                                         # the driver picks Eco afterwards
  second = BS.after_defaults(p, file_root=tmp_path)
  assert "legacy-tesla-decel:0" in second.events and str(p.values[KEY]) == "1"


@pytest.mark.parametrize("car", LEGACY)
def test_startup_moves_a_saved_eco_to_eco_plus_in_the_first_boot(tmp_path, monkeypatch, car):
  from openpilot.system.manager import bogpilot_startup as BS
  from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  p = MemoryParams()
  p.values.update(CarModel=car, **{KEY: "1"})
  BS.after_defaults(p, file_root=tmp_path)
  assert str(p.values[KEY]) == "2" and (tmp_path / MARKER).exists()


def test_startup_leaves_a_non_legacy_car_alone(tmp_path, monkeypatch):
  from openpilot.system.manager import bogpilot_startup as BS
  from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  p = MemoryParams()
  p.values.update(CarModel="TOYOTA_RAV4", **{KEY: "1"})
  r = BS.after_defaults(p, file_root=tmp_path)
  assert "legacy-tesla-decel:0" in r.events and p.values[KEY] == "1" and not (tmp_path / MARKER).exists()


def test_never_raises(tmp_path):
  class Broken(FakeParams):
    def get(self, key):
      raise RuntimeError("boom")
  assert run(Broken(), tmp_path) == []
  blocker = tmp_path / "file"
  blocker.write_text("x")
  assert run(FakeParams(CarModel="TESLA_AP1_MODELS", **{KEY: "1"}), blocker / "sub") == []
  assert P.mark_decel_profile_choice(blocker / "sub") is False
