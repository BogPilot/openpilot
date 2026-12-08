"""Adaptive Accel Near Lead On on every legacy Tesla: registry default "1", and a ONE-TIME forced On (marker AdaptiveLeadForcedOn2)
for devices updated from an earlier build, even over a saved Off or a used Longitudinal Tuning page. After that the driver's own
choice stays: a later Off, a fresh install, a reset and a restored backup are never forced again. No other car is touched."""
import pytest

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.common.bogpilot_params import BOGPILOT_PARAMS

KEY, ACK, MARKER = "AdaptiveAccelLead", "Phase3LongAccelProfilesEnabled", "AdaptiveLeadForcedOn2"
LEGACY = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS")
OTHER = ("TESLA_MODEL_3", "TOYOTA_RAV4", None)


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
  return P.apply_legacy_tesla_adaptive_lead_on_once(p, bogpilot_dir=d, refresh=False)


def marker(d):
  return P.adaptive_lead_marker_path(d)


def test_registry_default_is_on_and_stock_column_stays_off():
  assert BOGPILOT_PARAMS[KEY] == ("PERSISTENT", "BOOL", "1", 2, "0")
  assert P.ADAPTIVE_LEAD_FORCED_ON == {KEY: "1"} and P.ADAPTIVE_LEAD_MARKER_NAME == MARKER


def test_synced_defaults_agree():
  from pathlib import Path
  from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULT_ROWS
  from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_feature_specs import FEATURE_SPECS
  header = (Path(P.__file__).parent / "params_keys_bogpilot.h").read_text()
  assert '{"AdaptiveAccelLead", {PERSISTENT, BOOL, "1"}},' in header
  assert [r for r in DEFAULT_ROWS if r[0] == KEY] == [(KEY, "1", 2, "0")]
  assert FEATURE_SPECS[KEY]["declared_default"] == "1"


@pytest.mark.parametrize("car", LEGACY)
@pytest.mark.parametrize("stored,ack", [(None, None), ("0", None), ("0", "1"), ("1", None), ("1", "1"), ("0.000000", "1")])
def test_forced_on_once_on_every_legacy_tesla_whatever_was_saved(tmp_path, car, stored, ack):
  p = FakeParams(CarModel=car, **{KEY: stored, ACK: ack})
  written = run(p, tmp_path)
  assert P.values_equal(p.vals[KEY], "1") and marker(tmp_path).exists()
  if P.values_equal(stored, "1"):
    assert written == [] and p.puts == []
  else:
    assert written == [KEY] and p.blocks == [True]


def test_adoption_file_does_not_stop_the_force(tmp_path):
  (tmp_path / ACK).write_text("1")
  p = FakeParams(CarModel="TESLA_AP1_MODELS", **{KEY: "0"})
  assert run(p, tmp_path) == [KEY] and p.vals[KEY] == "1"


@pytest.mark.parametrize("car", LEGACY)
def test_toggle_off_after_the_force_is_respected(tmp_path, car):
  p = FakeParams(CarModel=car, **{KEY: "0"})
  assert run(p, tmp_path) == [KEY]
  p.vals[KEY] = "0"                                   # the driver turns it off afterwards
  for _ in range(3):                                  # every later start
    assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_value_is_written_before_the_marker(tmp_path, monkeypatch):
  seen = []
  real = P._write_marker_durable
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "0"})
  monkeypatch.setattr(P, "_write_marker_durable", lambda m, t: (seen.append(p.vals.get(KEY)), real(m, t)))
  run(p, tmp_path)
  assert seen == ["1"]


def test_from_car_params_persistent_without_car_model(tmp_path, monkeypatch):
  monkeypatch.setattr(P, "_persistent_fingerprint", lambda params: "TESLA_AP1_MODELX")
  p = FakeParams(**{KEY: "0"})
  assert run(p, tmp_path) == [KEY]


@pytest.mark.parametrize("car", OTHER)
def test_other_cars_and_unknown_car_untouched_and_no_marker(tmp_path, car):
  p = FakeParams(CarModel=car, **{KEY: "0"})
  assert run(p, tmp_path) == [] and p.puts == [] and not marker(tmp_path).exists()


def test_unknown_car_first_then_forced_when_the_car_is_known(tmp_path):
  p = FakeParams(**{KEY: "0"})
  assert run(p, tmp_path) == [] and not marker(tmp_path).exists()
  p.vals["CarModel"] = "TESLA_PREAP_MODELS"
  assert run(p, tmp_path) == [KEY]


def test_fresh_install_gets_on_from_the_default_and_a_choice_before_the_first_force_stays(tmp_path):
  # fresh install: the registered default loop wrote "1"; the force only adds its marker
  p = FakeParams(CarModel="TESLA_AP1_MODELS", **{KEY: BOGPILOT_PARAMS[KEY][2]})
  assert run(p, tmp_path) == [] and p.vals[KEY] == "1" and marker(tmp_path).exists()
  # fresh install whose car became known during the first session, the driver turned it off before the next start
  d2 = tmp_path / "second"
  q = FakeParams(**{KEY: "1"})
  assert run(q, d2) == []                             # car not known yet at this start
  q.vals.update(CarModel="TESLA_PREAP_MODELS", **{KEY: "0"})
  assert P.mark_adaptive_lead_choice(d2)              # what the Settings change does (configure())
  assert run(q, d2) == [] and q.vals[KEY] == "0"


def test_settings_change_marks_the_choice(tmp_path, monkeypatch):
  from openpilot.selfdrive.controls.lib.phase3_long_accel import configure
  from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store
  monkeypatch.setattr(P, "BOGPILOT_DIR", tmp_path)
  store = Store()
  configure(store, KEY, False)
  assert marker(tmp_path).exists() and store.values[KEY] is False
  p = FakeParams(CarModel="TESLA_AP1_MODELX", **{KEY: "0"})
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_other_settings_changes_do_not_mark(tmp_path, monkeypatch):
  from openpilot.selfdrive.controls.lib.phase3_long_accel import configure
  from openpilot.selfdrive.ui.tests.test_gas_brake_profiles_default_on import Store
  monkeypatch.setattr(P, "BOGPILOT_DIR", tmp_path)
  configure(Store(), "AccelerationProfile", 1)
  assert not marker(tmp_path).exists()


def test_reset_keeps_the_marker_and_gives_the_table_value(tmp_path):
  from openpilot.system.bogpilot import toggle_reset
  p = FakeParams(CarModel="TESLA_AP1_MODELS", **{KEY: "0"})
  assert run(p, tmp_path) == [KEY]
  P.clear_ap1_defaults_marker(tmp_path)               # "Reset BogPilot Settings to Defaults" clears the profile markers
  assert marker(tmp_path).exists(), "the force is once per device, never re-armed by a reset"
  assert toggle_reset.shipping_defaults()[KEY] == "1"  # shipping reset: On, from the registry default
  assert toggle_reset.reset_defaults()[KEY] == "0"     # reset to stock: Off (startup one-shots are suppressed after it)
  assert MARKER not in toggle_reset.shipping_defaults() and MARKER not in toggle_reset.reset_defaults()
  p.vals[KEY] = "0"                                   # driver turns it off after the reset
  assert run(p, tmp_path) == [] and p.vals[KEY] == "0"


def test_marker_is_outside_every_backup_and_restore_scope():
  from openpilot.system.bogpilot import settings_backup, toggle_reset
  from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_feature_specs import FEATURE_SPECS
  assert MARKER not in settings_backup.FILE_KEYS and MARKER not in settings_backup.SETTING_KEYS
  assert MARKER not in FEATURE_SPECS and MARKER not in toggle_reset.RESET_KEYS and MARKER not in toggle_reset.UNSET_ALL
  assert MARKER not in BOGPILOT_PARAMS
  assert KEY in settings_backup.SETTING_KEYS and KEY in FEATURE_SPECS   # the value itself is backed up and restored


@pytest.mark.parametrize("restored", ["0", "1"])
def test_backup_restored_after_the_marker_keeps_the_saved_value(tmp_path, restored):
  from openpilot.selfdrive.ui.bogpilot.phase3_system_settings_features import validate_value
  p = FakeParams(CarModel="TESLA_PREAP_MODELS", **{KEY: "0"})
  assert run(p, tmp_path) == [KEY]
  validate_value(KEY, restored)                       # a restore accepts the saved value as it is
  p.vals[KEY] = restored                              # Toggle Backups restore writes the saved value
  for _ in range(2):
    assert run(p, tmp_path) == [] and p.vals[KEY] == restored


def test_startup_hook_runs_it_after_the_long_tune_defaults():
  from openpilot.system.manager import bogpilot_startup as BS
  src = open(BS.__file__).read()
  call = "apply_legacy_tesla_adaptive_lead_on_once(params, bogpilot_dir=directory)"
  assert call in src and 'f"legacy-tesla-aal:{len(changed)}"' in src
  assert src.index("apply_legacy_tesla_long_defaults_once(params") < src.index(call)
  assert src.index('"ap1:suppressed-stock-reset"') < src.index(call)   # never after a reset to stock


def test_startup_end_to_end_once(tmp_path, monkeypatch):
  from openpilot.system.manager import bogpilot_startup as BS
  from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  p = MemoryParams()
  p.values.update(CarModel="TESLA_AP1_MODELX", **{KEY: "0", ACK: "1"})
  first = BS.after_defaults(p, file_root=tmp_path)
  assert "legacy-tesla-aal:1" in first.events and p.values[KEY] in (True, "1", 1) and (tmp_path / MARKER).exists()
  p.values[KEY] = "0"
  second = BS.after_defaults(p, file_root=tmp_path)
  assert "legacy-tesla-aal:0" in second.events and p.values[KEY] == "0"


def test_never_raises(tmp_path):
  class Broken(FakeParams):
    def get(self, key):
      raise RuntimeError("boom")
  assert run(Broken(), tmp_path) == []
  blocker = tmp_path / "file"
  blocker.write_text("x")
  assert run(FakeParams(CarModel="TESLA_AP1_MODELS", **{KEY: "0"}), blocker / "sub") == []
  assert P.mark_adaptive_lead_choice(blocker / "sub") is False
