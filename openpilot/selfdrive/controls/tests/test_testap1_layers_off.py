"""bogpilot-1.0-testap1: BogPilot's extra planner layers start OFF so the AP1 test drives near-stock openpilot 1.0 planning. Fresh
installs get the registry defaults; an upgraded legacy Tesla gets ONE forced write (marker TestAP1PlannerLayersOff1), after which the
driver's choices stay (this includes StopHold, the 0.35 s stop hold). The profile group (Acceleration / Deceleration Profile, Human-Like Acceleration, Adaptive Accel Near Lead)
only applies with AccelDecelProfiles on. Comfort regen, follow distances and panda safety are not touched here."""
import os

import pytest

from openpilot.common import bogpilot_ap1_profile as P
from openpilot.common.bogpilot_params import BOGPILOT_PARAMS
from openpilot.selfdrive.controls.lib import phase3_long_accel as LA

OFF = ("AP1ThrottleGate", "CurveSpeedController", "ForceStops", "AccelDecelProfiles", "StopHold")
LEGACY = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_PREAP_MODELS")
OTHER = ("TESLA_MODEL_3", "TOYOTA_RAV4", None)
HEADER = os.path.join(os.path.dirname(P.__file__), "params_keys_bogpilot.h")


class FakeParams:
  def __init__(self, **vals):
    self.vals = {k: v for k, v in vals.items() if v is not None}
    self.puts = []

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    assert block
    self.vals[key] = value
    self.puts.append(key)

  def invalidate(self):
    pass


@pytest.mark.parametrize("key", OFF)
def test_fresh_install_defaults_are_off(key):
  assert BOGPILOT_PARAMS[key][2] == "0"
  assert f'{{"{key}", {{PERSISTENT, BOOL, "0"}}}}' in open(HEADER).read()


def test_kept_layers_are_not_in_the_off_list():
  assert set(P.TESTAP1_LAYERS_OFF) == set(OFF)
  for kept in ("SpeedLimitController", "LongitudinalTune", "CustomPersonalities", "HumanFollowing", "ExperimentalMode", "LongitudinalPersonality"):
    assert kept not in P.TESTAP1_LAYERS_OFF


@pytest.mark.parametrize("car", LEGACY)
def test_upgrade_forces_the_layers_off_once(tmp_path, car):
  p = FakeParams(CarModel=car, AP1ThrottleGate="1", CurveSpeedController="1", ForceStops="1",
                 AccelDecelProfiles="1", StopHold="1")
  assert sorted(P.apply_testap1_planner_layers_off_once(p, bogpilot_dir=tmp_path, refresh=False)) == sorted(OFF)
  assert all(p.vals[k] == "0" for k in OFF)
  assert P.testap1_layers_off_marker_path(tmp_path).exists()
  p.vals["CurveSpeedController"] = "1"                 # the driver turns one back on: never forced again
  assert P.apply_testap1_planner_layers_off_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.vals["CurveSpeedController"] == "1"


@pytest.mark.parametrize("car", LEGACY)
def test_already_off_writes_nothing_but_sets_the_marker(tmp_path, car):
  p = FakeParams(CarModel=car, **{k: "0" for k in OFF})
  assert P.apply_testap1_planner_layers_off_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.puts == [] and P.testap1_layers_off_marker_path(tmp_path).exists()


@pytest.mark.parametrize("car", OTHER)
def test_other_cars_are_untouched(tmp_path, car):
  p = FakeParams(CarModel=car, CurveSpeedController="1")
  assert P.apply_testap1_planner_layers_off_once(p, bogpilot_dir=tmp_path, refresh=False) == []
  assert p.vals["CurveSpeedController"] == "1" and not P.testap1_layers_off_marker_path(tmp_path).exists()


def test_startup_runs_it_last():
  src = open(os.path.join(os.path.dirname(P.__file__), "..", "system", "manager", "bogpilot_startup.py")).read()
  assert src.index("apply_testap1_slc_on_once") > src.index("apply_testap1_planner_layers_off_once") > src.index("merge_ap1x_long_into_disable")


class Store:
  def __init__(self, **vals):
    self.vals = vals

  def toggle_bool(self, key):
    return bool(int(self.vals.get(key, BOGPILOT_PARAMS[key][2])))

  def toggle_int(self, key):
    return int(self.vals.get(key, BOGPILOT_PARAMS[key][2]))

  def get_bool(self, key, default=False):
    return bool(int(self.vals.get(key, default)))


@pytest.mark.parametrize("car", LEGACY)
def test_profiles_need_the_master_switch(car):
  assert LA.Profiles.read(Store(LongitudinalTune="1"), car) is None                       # default: off, no limits, no lead cap
  on = LA.Profiles.read(Store(LongitudinalTune="1", AccelDecelProfiles="1"), car)
  assert on is not None and on.acceleration == int(BOGPILOT_PARAMS["AccelerationProfile"][2])
  assert LA.Profiles.read(Store(LongitudinalTune="0", AccelDecelProfiles="1"), car) is None   # Longitudinal Tuning still gates it
