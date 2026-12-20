"""Automatic Lane Change fresh defaults: Lane Change Delay 1.5 s, Minimum Lane Change Speed 35 mph, Automatic OFF.

Saved values are never replaced: the unset-only startup write runs before manager_init writes the compiled
defaults, and a key that already holds a value (for example an older 1.0 s / 20 mph) is left as it is.
The real manager_init and BogPilot startup hooks run against in-memory params; no process or hardware is used.
"""
import re
from pathlib import Path

from openpilot.common import bogpilot_fresh_defaults as fresh
from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
from openpilot.system.bogpilot import toggle_reset
from openpilot.system.manager import bogpilot_startup as lifecycle
from openpilot.system.manager.test.test_bogpilot_startup import MemoryParams, imported_manager

ROOT = Path(__file__).resolve().parents[3]
HEADER = Path(__file__).resolve().parents[1] / "params_keys_bogpilot.h"
# Defaults compiled into the committed prebuilt params library (written to unset keys by manager_init).
COMPILED = {"HasAcceptedTerms": "0", "LaneChangeTime": "1.0", "MinimumLaneChangeSpeed": "20.0",
            "NudgelessLaneChange": "0", "IsMetric": False}


class DeviceParams(MemoryParams):
  def all_keys(self):
    return list(set(super().all_keys()) | set(COMPILED))

  def get_default_value(self, key):
    return COMPILED.get(key)


def boot(tmp_path, params):
  with imported_manager(tmp_path, params) as (manager, _process):
    manager.manager_init()


def defaults_rows():
  from openpilot.selfdrive.ui.bogpilot.bogpilot_defaults import DEFAULT_ROWS
  return {k: (d, lvl, s) for k, d, lvl, s in DEFAULT_ROWS}


def test_registry_ui_and_header_defaults():
  assert BOGPILOT_PARAMS["LaneChangeTime"][2] == "1.5"
  assert BOGPILOT_PARAMS["MinimumLaneChangeSpeed"][2] == "35.0"
  assert BOGPILOT_PARAMS["NudgelessLaneChange"][2] == "0"
  # stock-reset column unchanged
  assert BOGPILOT_PARAMS["LaneChangeTime"][4] == "0"
  assert BOGPILOT_PARAMS["MinimumLaneChangeSpeed"][4] == "20.0"
  rows = defaults_rows()
  assert rows["LaneChangeTime"][0] == "1.5"
  assert rows["MinimumLaneChangeSpeed"][0] == "35.0"
  assert rows["NudgelessLaneChange"][0] == "0"
  header = HEADER.read_text()
  assert '{"LaneChangeTime", {PERSISTENT, FLOAT, "1.5"}}' in header
  assert '{"MinimumLaneChangeSpeed", {PERSISTENT, FLOAT, "35.0"}}' in header
  assert '{"NudgelessLaneChange", {PERSISTENT, BOOL, "0"}}' in header


def test_shipping_reset_restores_the_fresh_defaults_and_stock_reset_is_unchanged():
  ship = toggle_reset.shipping_defaults()
  assert ship["LaneChangeTime"] == "1.5"
  assert ship["MinimumLaneChangeSpeed"] == "35.0"
  assert ship["NudgelessLaneChange"] in ("0", False)
  stock = toggle_reset.reset_defaults()
  assert stock["MinimumLaneChangeSpeed"] == "20.0"


def test_fresh_install_lands_on_the_new_defaults(tmp_path):
  p = DeviceParams()
  boot(tmp_path, p)
  assert p.values["LaneChangeTime"] == "1.5"
  assert p.values["MinimumLaneChangeSpeed"] == "35.0"
  assert p.values["NudgelessLaneChange"] in ("0", False)
  boot(tmp_path, p)  # restart keeps them
  assert p.values["LaneChangeTime"] == "1.5"
  assert p.values["MinimumLaneChangeSpeed"] == "35.0"


def test_saved_older_defaults_are_kept_on_upgrade(tmp_path):
  # An upgraded device already holds the values written by the earlier build.
  p = DeviceParams()
  p.values.update({"HasAcceptedTerms": "0", "LaneChangeTime": "1.0", "MinimumLaneChangeSpeed": "20.0",
                   "NudgelessLaneChange": "0"})
  boot(tmp_path, p)
  assert p.values["LaneChangeTime"] == "1.0"
  assert p.values["MinimumLaneChangeSpeed"] == "20.0"
  assert p.values["NudgelessLaneChange"] == "0"


def test_manually_set_values_are_kept(tmp_path):
  for delay, speed, nudgeless in (("1.0", "20.0", "1"), ("0.5", "10", "0"), ("3.0", "55.0", "1"), ("2", "25", "0")):
    p = DeviceParams()
    p.values.update({"HasAcceptedTerms": "0", "LaneChangeTime": delay, "MinimumLaneChangeSpeed": speed,
                     "NudgelessLaneChange": nudgeless})
    boot(tmp_path, p)
    assert p.values["LaneChangeTime"] == delay
    assert p.values["MinimumLaneChangeSpeed"] == speed
    assert p.values["NudgelessLaneChange"] == nudgeless


def test_only_the_unset_key_is_written(tmp_path):
  p = DeviceParams()
  p.values.update({"HasAcceptedTerms": "0", "MinimumLaneChangeSpeed": "20.0"})
  boot(tmp_path, p)
  assert p.values["LaneChangeTime"] == "1.5"
  assert p.values["MinimumLaneChangeSpeed"] == "20.0"
  p = DeviceParams()
  p.values.update({"HasAcceptedTerms": "0", "LaneChangeTime": "1.0"})
  boot(tmp_path, p)
  assert p.values["LaneChangeTime"] == "1.0"
  assert p.values["MinimumLaneChangeSpeed"] == "35.0"


def test_unset_write_never_touches_automatic_lane_changes():
  assert "NudgelessLaneChange" not in dict(fresh.UNSET_LANE_CHANGE_DEFAULTS)
  p = DeviceParams()
  assert sorted(fresh.apply_unset_lane_change_defaults(p)) == ["LaneChangeTime", "MinimumLaneChangeSpeed"]
  assert "NudgelessLaneChange" not in p.values
  assert fresh.apply_unset_lane_change_defaults(p) == []


def test_runtime_unset_fallbacks_and_safety_floor():
  from openpilot.selfdrive.controls.lib import phase3_lanechange as plc
  assert plc.STOCK_MIN_SPEED == 20 * plc.MPH_TO_MS
  assert plc.DEFAULT_MIN_SPEED == 35 * plc.MPH_TO_MS
  src = (ROOT / "openpilot/selfdrive/controls/lib/phase3_lanechange.py").read_text()
  assert 'delay = number("LaneChangeTime", 1.5, 0, 5, 0)' in src
  assert "minimum_speed=max(STOCK_MIN_SPEED, minimum)" in src


def test_step_defaults_match_registry():
  from openpilot.selfdrive.ui.bogpilot import phase3_lanechange as ui
  assert ui.STEP_DEFAULTS["LaneChangeTime"] == BOGPILOT_PARAMS["LaneChangeTime"][2]
  assert ui.STEP_DEFAULTS["MinimumLaneChangeSpeed"] == BOGPILOT_PARAMS["MinimumLaneChangeSpeed"][2]


def test_startup_calls_the_unset_write_before_returning():
  src = (ROOT / "openpilot/system/manager/bogpilot_startup.py").read_text()
  body = src[src.index("def before_defaults"):src.index("def after_defaults")]
  assert "apply_unset_lane_change_defaults" in body
  assert lifecycle.before_defaults is not None
  assert re.search(r"apply_unset_lane_change_defaults", src)
