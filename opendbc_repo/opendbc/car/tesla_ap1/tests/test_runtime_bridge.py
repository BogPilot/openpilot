"""Synthetic tests for AP1 bridges, using each target's stock car schema."""
from types import SimpleNamespace as NS
import numpy as np
import pytest
from openpilot.selfdrive.controls.lib.ap1_planning import Ap1Planning, lead_present
from openpilot.selfdrive.car import ap1_runtime as runtime

AP1 = "TESLA_AP1_MODELS"


class Params:
  def __init__(self, **values):
    self.values = values
  def get(self, key):
    # Unknown key is expected on an un-rebuilt tici params store.
    return self.values.get(key, b"0")


def car():
  return NS(bogpilot=NS(ap1StalkFollowS=1.45, ap1MotorTorqueNm=-30.0, ap1MotorRpm=3000.0, ap1AmbientTempC=20.0),
            vEgo=10.0, canValid=True, gasPressed=False, brakePressed=False, steeringAngleDeg=0.0,
            standstill=False, gearShifter="drive", cruiseState=NS(available=True, enabled=False))


def sm():
  return {"carState": car(), "radarState": NS(leadOne=NS(present=True, dRel=40.0, vLead=0.0)),
          "selfdriveState": NS(experimentalMode=False),
          "modelV2": NS(position=NS(x=[]), velocity=NS(x=[]))}


def planner(fp=AP1, long=True):
  return Ap1Planning(NS(carFingerprint=fp, openpilotLongitudinalControl=long), 0.05)


def test_default_regen_helpers_on_ap1_only(monkeypatch):
  import opendbc.car.tesla_ap1.regen_brake as rb
  import opendbc.car.tesla_ap1.regen_aware as ra
  # Avoid any machine-local toggle files; use explicit unset semantics.
  monkeypatch.setattr(rb, "_read_regen_comfort_file", lambda: "")
  monkeypatch.setattr("openpilot.selfdrive.controls.lib.ap1_planning.regen_aware_enabled", lambda fp: fp == AP1)
  p = planner()
  assert p.regen_enabled
  for fp in ("TESLA_MODEL_3", "TESLA_MODEL_Y", "PREAP"):
    p = planner(fp)
    assert not p.regen_enabled
  assert not planner(long=False).active


def test_follow_detents_are_ap1_only_and_require_enabled():
  cs = car()
  assert planner().t_follow(cs, True) == 1.45
  assert planner().t_follow(cs, False) is None
  assert planner("TESLA_MODEL_3").t_follow(cs, True) is None
  cs.bogpilot.ap1StalkFollowS = float("nan")
  assert planner().t_follow(cs, True) is None
  cs.bogpilot.ap1StalkFollowS = 1.0
  cs.vEgo = 0
  assert planner().t_follow(cs, True) == 0.5


def test_regen_request_is_add_only_and_resets_on_driver_override():
  p, state = planner(), sm()
  for _ in range(40):
    a_reg = p.regen_request(state, 10.0, 1.45, -0.1, True)
    assert a_reg is None or a_reg < 0.0
  assert p.regen_request(state, 10.0, 1.45, -0.1, True) is not None
  state['carState'].gasPressed = True
  assert p.regen_request(state, 10.0, 1.45, 0.2, True) is None
  assert not p.lead_regen.active and p.lead_regen.last_output is None
  state['carState'].gasPressed = False
  assert p.regen_request(state, 10.0, 1.45, 0.2, False) is None


def test_regen_stop_ignores_model_without_experimental_mode():
  p, state = planner(), sm()
  state['radarState'].leadOne.present = False
  state['modelV2'] = NS(position=NS(x=[0, 10, 20]), velocity=NS(x=[10, 5, 0]))
  assert p.regen_request(state, 10.0, 1.45, 0.2, True) is None
  state['selfdriveState'].experimentalMode = True
  assert (p.regen_request(state, 10.0, 1.45, 0.2, True) or 0.0) < 0.0


def test_both_radar_schema_spellings():
  assert lead_present(NS(status=True)) and lead_present(NS(present=True))
  assert not lead_present(NS(status=False))


def test_release_has_no_aol_runtime_core_or_bit_request():
  assert not hasattr(runtime, "aol_bit")
  assert not hasattr(runtime, "Ap1Lateral")
  assert not hasattr(runtime, "apply_ap1_alternative_experience")


def test_ap1_volume_defaults_use_audible_profile_and_preserve_choices():
  class Store:
    def __init__(self):
      self.values = {"PromptVolume": "60"}
    def raw(self, key):
      return self.values.get(key)
    def put(self, key, value):
      self.values[key] = value
  store = Store()
  profile = {"AlertVolumeControl": "0", "EngageVolume": "101", "DisengageVolume": "101", "PromptVolume": "101"}
  changed = runtime.apply_ap1_volume_defaults(NS(carFingerprint=AP1), None, store, profile)
  assert set(changed) == {"AlertVolumeControl", "EngageVolume", "DisengageVolume"}
  assert store.values["PromptVolume"] == "60"
  assert store.values["AlertVolumeControl"] == "0"
  assert store.values["EngageVolume"] == store.values["DisengageVolume"] == "101"
  assert runtime.apply_ap1_volume_defaults(NS(carFingerprint=AP1), None, store, profile) == []
  assert runtime.apply_ap1_volume_defaults(NS(carFingerprint="TESLA_MODEL_3"), None) == []
