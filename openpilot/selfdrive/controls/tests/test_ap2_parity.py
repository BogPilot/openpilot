"""AP2 / AP2.5 Model S and Model X parity with AP1: radar lead-fusion rules (radar priority, stopped lead gate), the Speed Limit
Controller page and standstill tap-speed rows, the Model X steering actuator delay, Human-Like Lane Changes default, the
hardwared stale-thermal policy, the AP1 alert-volume defaults, the tuning help starting values, and the xLong log field.
A one-panda AP2 car (no openpilot longitudinal) stays gated wherever openpilot longitudinal is required.

BogPilot 1.0: AP2 / AP2.5 are not platforms in this tree yet, so the AP2 cars are named by their platform name strings."""
from types import SimpleNamespace as NS

import pytest

S2, X2 = "TESLA_AP2_MODELS", "TESLA_AP2_MODELX"
AP2 = (S2, X2)


def cp(fp, long=True, dashcam=False, radar=True):
  return NS(carFingerprint=fp, openpilotLongitudinalControl=long, dashcamOnly=dashcam, radarUnavailable=not radar,
            enableBsm=False, brand="tesla_ap1")


# ---- 1. radar priority, stopped lead gate and the other radar lead-fusion rules ------------------------------------------

@pytest.mark.parametrize("fp", AP2)
@pytest.mark.parametrize("op_long,on", [(True, True), (False, False)])
def test_fusion_rules_on_ap2_with_op_long_only(tmp_path, fp, op_long, on):
  from openpilot.selfdrive.controls import radard
  from openpilot.selfdrive.controls.lib import radar_priority as rp
  from openpilot.selfdrive.controls.lib import stopped_lead_gate as slg
  from openpilot.selfdrive.controls.lib.preap_radar_fusion import fusion_rules_platform
  absent = tmp_path / "absent"
  assert fusion_rules_platform(fp, op_long) is on
  assert slg.stopped_lead_gate_enabled(fp, op_long, path=absent) is on
  assert radard.radar_lead_lock_enabled(fp, op_long, path=absent) is on
  assert rp.radar_priority_enabled(fp, op_long, path=str(absent)) is on


# ---- 2. Speed Limit Controller page and standstill tap-speed rows --------------------------------------------------------

@pytest.mark.parametrize("fp", AP2)
def test_slc_page_and_tap_rows_on_ap2_with_op_long_only(fp):
  from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake_mounts as M
  assert M.slc_supported(cp(fp)) is True and M.slc_page_supported(cp(fp)) is True
  assert M.slc_supported(cp(fp, long=False)) is False and M.slc_page_supported(cp(fp, long=False)) is False
  assert M.slc_supported(cp(fp, dashcam=True)) is False and M.slc_page_supported(cp(fp, dashcam=True)) is False
  # AP1 unchanged
  assert M.slc_page_supported(cp("TESLA_AP1_MODELS", long=False)) is True
  assert M.slc_supported(cp("TESLA_AP1_MODELX", long=False)) is False


def test_slc_rows_unknown_car_unchanged():
  from openpilot.selfdrive.ui.bogpilot import phase3_gas_brake_mounts as M
  assert M.slc_supported(None) is None and M.slc_page_supported(None) is None


# ---- 3. AP2 Model X steering actuator delay -------------------------------------------------------------------------------

def test_ap2_model_x_steer_delay_matches_ap1_model_x():
  from opendbc.car.tesla_ap1.interface import CarInterface as CI
  from opendbc.car.tesla_ap1.values import CAR

  # AP2 / AP2.5 are not platforms on BogPilot 1.0 yet: check the interface source names the AP2 / AP2.5 Model X for 0.15 s.
  import inspect
  src = inspect.getsource(CI._get_params)
  assert 'str(CAR.TESLA_AP1_MODELX), "TESLA_AP2_MODELX"' in src
  want = {"TESLA_AP1_MODELS": 0.25, "TESLA_AP1_MODELX": 0.15, "TESLA_PREAP_MODELS": 0.1}
  for name, delay in want.items():
    assert CI.get_non_essential_params(getattr(CAR, name)).steerActuatorDelay == pytest.approx(delay), name


# ---- 4. Human-Like Lane Changes default -----------------------------------------------------------------------------------

@pytest.mark.parametrize("fp", AP2)
def test_human_lane_changes_default_on_for_ap2(fp):
  from openpilot.selfdrive.controls.lib import phase3_lanechange as L
  assert fp in L.HUMAN_LANE_CHANGES_DEFAULT_ON_FPS
  assert L.human_lane_changes_default_on(cp(fp))
  assert L.human_lane_changes_default_on(cp(fp, long=False))   # the default rule; read_settings still needs op long


# ---- 5. hardwared stale-thermal policy ------------------------------------------------------------------------------------

def _persistent(fp):
  from opendbc.car.structs import car
  return car.CarParams.new_message(carFingerprint=fp).to_bytes()


class _Params:
  def __init__(self, **values):
    self.values = values

  def get(self, key, *a, **kw):
    return self.values.get(key)


@pytest.mark.parametrize("fp", AP2)
def test_ap2_gets_the_nap_stale_thermal_policy(fp):
  import openpilot.system.hardware.bg_reads as bg
  assert bg.STALE_THERMAL_POLICY is None
  assert bg.stale_thermal_policy(_Params(CarModel=fp.encode())) == "nap"
  assert bg.stale_thermal_policy(_Params(CarParamsPersistent=_persistent(fp))) == "nap"
  assert bg.stale_thermal_policy(_Params(CarModel=b"TESLA_AP1_MODELS", CarParamsPersistent=_persistent(fp))) == "nap"


def test_nap_fingerprints_cover_every_legacy_tesla():
  import openpilot.system.hardware.bg_reads as bg
  assert bg.NAP_FINGERPRINTS == {"TESLA_PREAP_MODELS", "TESLA_AP1_MODELS", "TESLA_AP1_MODELX", S2, X2}
  assert bg.stale_thermal_policy(_Params(CarModel=b"TOYOTA_COROLLA_TSS2")) == "strict"


# ---- 6. AP1 alert-volume defaults -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("fp", AP2)
def test_ap2_gets_the_ap1_alert_volume_defaults(fp):
  from openpilot.selfdrive.car import ap1_runtime as runtime

  class Store:
    def __init__(self):
      self.values = {"PromptVolume": "60"}

    def raw(self, key):
      return self.values.get(key)

    def put(self, key, value):
      self.values[key] = value

  profile = {"AlertVolumeControl": "0", "EngageVolume": "101", "DisengageVolume": "101", "PromptVolume": "101"}
  store = Store()
  changed = runtime.apply_ap1_volume_defaults(cp(fp), None, store, profile)
  assert set(changed) == {"AlertVolumeControl", "EngageVolume", "DisengageVolume"}
  assert store.values["PromptVolume"] == "60"                                   # a saved choice stays
  assert runtime.apply_ap1_volume_defaults(cp("TESLA_PREAP_MODELS"), None, Store(), profile) == []


# ---- 7. tuning help starting values ---------------------------------------------------------------------------------------

def test_start_values_for_ap2_match_the_car():
  from opendbc.car.tesla_ap1.interface import CarInterface as CI
  from opendbc.car.tesla_ap1.values import CAR
  from openpilot.selfdrive.ui.bogpilot import tesla_start_values as tsv
  
  for fp, name, steer, ap1 in ((S2, "AP2 Model S", 0.25, "TESLA_AP1_MODELS"), (X2, "AP2 Model X", 0.15, "TESLA_AP1_MODELX")):
    # AP2 / AP2.5 are not platforms on BogPilot 1.0 yet: the longitudinal delay is the AP1 one.
    car = CI.get_non_essential_params(ap1)
    assert tsv.start_text("SteerDelay", fp) == f"Starting value on this car ({name}): {round(steer + 0.2, 2):.2f} s."
    assert f"{car.longitudinalActuatorDelay:.2f} s" in tsv.start_text("LongitudinalActuatorDelay", fp)
    assert "15.0" in tsv.start_text("SteerRatio", fp)
    assert tsv.start_text("SteerRatio", fp) == f"Starting value on this car ({name}): 15.0."
    assert "Sport" in tsv.start_text("AccelerationProfile", fp)
    assert "Eco+" in tsv.start_text("DecelerationProfile", fp)
    assert tsv.tuning_start_text("PreApPedalAccelMax", fp) == f"Not used on this car ({name})."
  unknown = tsv.start_text("SteerDelay", None)
  for name in ("AP1 Model S", "AP1 Model X", "AP2 Model S", "AP2 Model X", "Pre-AP Model S"):
    assert name in unknown
  assert unknown.isascii()
  listed = tsv.tuning_start_text("AP1RiseJerk")
  assert "AP2 Model S" in listed and "AP2 Model X" in listed


# ---- 8. xLong log field ---------------------------------------------------------------------------------------------------

def test_ap2_model_x_logs_x_long():
  from openpilot.selfdrive.car import bogpilot_long_mode as LM
  assert LM.long_mode_fields(cp(X2, True))["xLong"] == "on"
  assert LM.long_mode_fields(cp(X2, False))["xLong"] == "off"
  assert "xLong" not in LM.long_mode_fields(cp(S2, True))
  assert LM.long_mode_fields(cp("TESLA_AP1_MODELX", True))["xLong"] == "on"
