"""Regression tests: Automatic Lane Changes (NudgelessLaneChange) is OFF by default and can never silently wake."""
from openpilot.common.bogpilot_fresh_defaults import apply_unset_lane_change_defaults
from openpilot.selfdrive.controls.lib.phase3_lanechange import (
  LANE_CHANGE_ACK,
  NUDGELESS_LANE_CHANGE_ACK,
  configure,
  read_settings,
)
from openpilot.selfdrive.ui.bogpilot.phase3_lanechange import display_bool


class _Store:
  def __init__(self, **values):
    self.values = {k: ("1" if v else "0") if isinstance(v, bool) else str(v) for k, v in values.items()}

  def raw(self, k): return self.values.get(k)
  def get(self, k, default=None): return self.values.get(k, default)
  def tuning_level(self): return 3
  def honoured(self, k, level): return True
  def get_bool(self, k, default=False): return self.values.get(k, "1" if default else "0") in ("1", "true", "True", "yes", "on")
  def put(self, k, v, *, block=False): self.values[k] = ("1" if v else "0") if isinstance(v, bool) else str(v); return True
  def put_bool(self, k, v, *, block=False): self.values[k] = "1" if v else "0"; return True
  def invalidate(self, key=None): pass


def test_fresh_install_has_alc_off_in_runtime_and_ui():
  store = _Store()
  written = apply_unset_lane_change_defaults(store)
  assert store.raw("NudgelessLaneChange") is None  # compiled default in params_keys_bogpilot.h is "0"
  assert store.raw("LaneChangeTime") == "1.5"
  assert store.raw("MinimumLaneChangeSpeed") == "35.0"
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False


def test_upgrade_from_097_editing_sibling_row_never_wakes_alc():
  """Editing MinimumLaneChangeSpeed, OneLaneChange, or LaneChanges must NOT wake a dormant NudgelessLaneChange=1."""
  store = _Store(LaneChanges=True, NudgelessLaneChange=True, LaneChangeTime="1.0", MinimumLaneChangeSpeed="35.0", OneLaneChange=True)
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False

  # Edit every sibling row in Lane Changes
  configure(store, "MinimumLaneChangeSpeed", "40.0")
  configure(store, "OneLaneChange", True)
  configure(store, "LaneChanges", True)
  assert store.get_bool(LANE_CHANGE_ACK) is True
  assert store.get_bool(NUDGELESS_LANE_CHANGE_ACK) is False
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False


def test_upgrade_from_already_adopted_group_without_alc_marker_stays_off():
  """A car whose Phase3LaneChangeEnabled was previously set by a sibling edit still starts with ALC OFF."""
  store = _Store(Phase3LaneChangeEnabled=True, LaneChanges=True, NudgelessLaneChange=True, LaneChangeTime="1.0")
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False


def test_explicit_ui_toggle_enables_and_disables_alc_and_ui_matches_runtime():
  store = _Store(LaneChanges=True, NudgelessLaneChange=True, LaneChangeTime="1.5")
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False

  configure(store, "NudgelessLaneChange", True)
  assert store.get_bool(NUDGELESS_LANE_CHANGE_ACK) is True
  assert read_settings(store).nudgeless is True
  assert display_bool(store, "NudgelessLaneChange") is True

  configure(store, "NudgelessLaneChange", False)
  assert read_settings(store).nudgeless is False
  assert display_bool(store, "NudgelessLaneChange") is False
