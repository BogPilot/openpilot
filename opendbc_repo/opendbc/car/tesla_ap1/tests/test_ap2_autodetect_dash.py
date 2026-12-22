"""AP2 / AP2.5 auto-detection and AP1 dash takeover / regen parity.

Synthetic fingerprints only (Tinkla dicts and DBC lengths). No AP2 car or AP2 capture exists,
so nothing here proves behaviour on a real AP2 or AP2.5 car.
"""
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

from opendbc.car import car_helpers
from opendbc.car.tesla_ap1 import ic_lanes as L
from opendbc.car.tesla_ap1 import regen_aware, toggles
from opendbc.car.tesla_ap1.ap2_fingerprint import AP2_S_ONLY, detect_ap2_candidate
from opendbc.car.tesla_ap1.carstate import CarState
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
from opendbc.car.tesla_ap1.preap.detection import detect_preap_candidate
from opendbc.car.tesla_ap1.safety_flags import flags_for_candidate
from opendbc.car.tesla_ap1.tests.tinkla_modelx_data import (
  TINKLA_AP1_MODELX, TINKLA_AP2_MODELS, TINKLA_AP2_MODELX,
)
from opendbc.car.tesla_ap1.values import AP1_CHASSIS_SIGNATURE, CANBUS, CAR

S1, X1, P1 = CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX, CAR.TESLA_PREAP_MODELS
S2, X2 = CAR.TESLA_AP2_MODELS, CAR.TESLA_AP2_MODELX
MOBILEYE = {0x399: 8, 0x2B9: 8, 0x488: 4}
S_ONLY = {0x165: 8, 0x201: 5}
PT_BUS = {0x106: 8, 0x116: 6, 0x1F8: 8, 0x256: 8}
AP_PT_BUS = {0x2BF: 8}
CLUSTER = {"AutopilotStatus", "DAS_status2", "DAS_lanes"}


def with_pt(fp):
  fp = {b: dict(m) for b, m in fp.items()}
  fp[CANBUS.powertrain] = dict(PT_BUS)
  fp[CANBUS.autopilot_powertrain] = dict(AP_PT_BUS)
  return fp


def ap1_s():
  return {0: {**AP1_CHASSIS_SIGNATURE, **S_ONLY}, 2: dict(MOBILEYE)}


def ap1_x():
  return {0: dict(TINKLA_AP1_MODELX), 2: dict(MOBILEYE)}


def preap():
  return {0: {**AP1_CHASSIS_SIGNATURE, 0x552: 6}, 2: {0x552: 6}}


def ap2_s():
  return {0: dict(TINKLA_AP2_MODELS), 2: dict(MOBILEYE)}


def ap2_x():
  return {0: dict(TINKLA_AP2_MODELX), 2: dict(MOBILEYE)}


def startup(fp):
  """Same order as car_helpers.get_car: AP1 by CAN, then Pre-AP by CAN, then AP2."""
  c = detect_ap1_candidate(fp)
  if c is None:
    c = detect_preap_candidate(fp)
  if c is None:
    c = detect_ap2_candidate(fp)
  return c


# ---------------------------------------------------------------- detection order

@pytest.mark.parametrize("make,want", [
  (ap1_s, S1), (ap1_x, X1), (preap, P1),
  (ap2_s, S2),                                   # second panda missing at startup: AP2-S bus-0 markers
  (lambda: with_pt(ap2_s()), S2),                 # 2 pandas
  (ap2_x, X1),                                   # second panda missing at startup, AP2 X: bus-0 identical to AP1 X -> AP1 X (documented nuance)
  (lambda: with_pt(ap2_x()), X2),                 # 2 pandas: powertrain traffic tells AP2 X apart
  # zero regressions: a second panda on an AP1 car moves it to its AP2 twin, never to another car
  (lambda: with_pt(ap1_s()), S2), (lambda: with_pt(ap1_x()), X2),
  (lambda: with_pt(preap()), P1),                # Pre-AP still wins before AP2
])
def test_startup_detection(make, want):
  fp = make()
  assert startup(fp) == want
  live = car_helpers.legacy_tesla_can_platform(fp, [])
  assert live == str(want)


def test_order_ap1_before_preap_before_ap2():
  # AP1 chassis + Mobileye is never Pre-AP; Pre-AP has no Mobileye, so AP2 (which needs it) never takes it.
  assert detect_ap1_candidate(preap()) is None
  assert detect_preap_candidate(preap()) == P1
  assert detect_ap2_candidate(preap()) is None
  assert detect_ap1_candidate(ap2_s()) is None and detect_preap_candidate(ap2_s()) is None
  assert detect_ap2_candidate(ap2_s()) == S2
  # AP2 needs the AP1/AP2 chassis + Autopilot signature.
  assert detect_ap2_candidate({0: dict(AP2_S_ONLY)}) is None
  assert detect_ap2_candidate({}) is None and detect_ap2_candidate(None) is None


def _get_car(fp, override=None):
  CPS = car_helpers.CarParams.FingerprintSource
  with mock.patch.object(car_helpers, "fingerprint", return_value=(None, fp, "", [], CPS.can, True)):
    return car_helpers.get_car(lambda *a, **k: [], lambda *a, **k: None, lambda *_: None, False, False, None,
                               fingerprint_override=override).CP


@pytest.mark.parametrize("make,want", [
  (ap1_s, S1), (ap1_x, X1), (preap, P1), (ap2_s, S2), (lambda: with_pt(ap2_x()), X2), (ap2_x, X1),
])
def test_get_car_detects(make, want):
  cp = _get_car(make())
  assert str(cp.carFingerprint) == str(want)
  assert cp.fingerprintSource == car_helpers.CarParams.FingerprintSource.can


# ---------------------------------------------------------------- detection wins over Car Selection

@pytest.mark.parametrize("make,saved,want", [
  (ap1_s, S2, S1), (ap1_s, X2, S1), (ap1_s, P1, S1),
  (ap1_x, X2, X1), (ap1_x, S2, X1),
  (preap, S2, P1), (preap, S1, P1),
  (ap2_s, S1, S2), (ap2_s, X1, S2),
  (lambda: with_pt(ap2_x()), X1, X2),
])
def test_positive_detection_wins_over_saved_choice(make, saved, want):
  from openpilot.selfdrive.ui.bogpilot import phase2_car_selection as sel

  class P:
    def __init__(self):
      self.v = {sel.MODEL_KEY: str(saved), sel.FORCE_KEY: True}
    def get(self, k):
      return self.v.get(k)
    def get_bool(self, k):
      return bool(self.v.get(k, False))

  p = P()
  cp = _get_car(make(), override=lambda d: sel.selected_fingerprint(p, d))
  assert str(cp.carFingerprint) == str(want)
  assert cp.fingerprintSource == car_helpers.CarParams.FingerprintSource.can


def test_saved_choice_is_fallback_when_nothing_detected():
  from openpilot.selfdrive.ui.bogpilot import phase2_car_selection as sel

  class P:
    def __init__(self, saved):
      self.v = {sel.MODEL_KEY: str(saved)}
    def get(self, k):
      return self.v.get(k)
    def get_bool(self, k):
      return False

  unknown = {0: {0x123: 8}, 2: {}}
  assert startup(unknown) is None
  for saved in (S2, X2, S1, X1):
    cp = _get_car(unknown, override=lambda d, s=saved: sel.selected_fingerprint(P(s), d))
    assert str(cp.carFingerprint) == str(saved)
    assert cp.fingerprintSource == car_helpers.CarParams.FingerprintSource.fixed


# ---------------------------------------------------------------- dash takeover

def _parser_names(cp):
  parsers = CarState.get_can_parsers(cp)
  names = set()
  for p in parsers.values():
    names |= set(getattr(p, "vl", {}).keys()) if hasattr(p, "vl") else set()
    names |= set(getattr(p, "message_states", {}).keys()) and set()
  return parsers


def _subscribed(cp):
  out = set()
  for p in CarState.get_can_parsers(cp).values():
    for attr in ("message_states", "vl"):
      d = getattr(p, attr, None)
      if isinstance(d, dict):
        out |= set(d.keys())
  return out


@pytest.mark.parametrize("ap2,ap1,fp", [(S2, S1, ap2_s), (X2, X1, ap2_x)])
def test_carstate_subscribes_ap1_dash_frames(ap2, ap1, fp):
  a = _subscribed(CarInterface.get_params(ap1, fp(), [], False, False, False))
  b = _subscribed(CarInterface.get_params(ap2, fp(), [], False, False, False))
  need = CLUSTER | {"UI_driverAssistMapData", "UI_gpsVehicleSpeed", "MCU_locationStatus", "UI_driverAssistRoadSign", "GTW_ESP1"}
  assert need <= a
  assert need <= b


def _controller(candidate, long, configs):
  from opendbc.car.tesla_ap1.carcontroller import CarController
  from opendbc.car.tesla_ap1.values import DBC
  CP = SimpleNamespace(carFingerprint=candidate, openpilotLongitudinalControl=long,
                       safetyConfigs=[SimpleNamespace(safetyParam=p) for p in configs])
  return CarController(DBC[candidate], CP)


@pytest.mark.parametrize("ap2,ap1", [(S2, S1), (X2, X1)])
def test_cluster_and_ic_lanes_on_like_ap1(ap2, ap1):
  a = _controller(ap1, True, [9])
  b = _controller(ap2, True, [9, 521])
  assert a.cluster is not None and b.cluster is not None
  assert a.ic_lanes is not None and b.ic_lanes is not None
  assert type(a.ic_lanes) is type(b.ic_lanes)
  assert L.ic_lanes_mode(ap2, stored="1") == L.ic_lanes_mode(ap1, stored="1") == L.MODE_LANES
  assert toggles.enable_ic_integration(ap2, stored="") == toggles.enable_ic_integration(ap1, stored="") is True


def _model(center, width=3.3, n=33):
  from types import SimpleNamespace as NS
  xs = np.linspace(0.0, 100.0, n)
  line = lambda f: NS(x=list(xs), y=[f(x) for x in xs])
  lines = [line(lambda x, k=k: center(x) + k * width) for k in (-1.5, -0.5, 0.5, 1.5)]
  return NS(laneLines=lines, laneLineProbs=[0.9] * 4, position=NS(x=list(xs[1:]), y=[center(x) for x in xs[1:]]))


def test_ic_lane_fit_is_bogpilot_unscaled_not_tinkla_half():
  import numpy as np  # noqa: F401
  globals()["np"] = np
  # Lane center 0.3 m right, curving right: y = 0.3 + 0.0005 x^2. BogPilot AP1 fit keeps C2 = 0.0005 (plain meters).
  # Tinkla's IC_LANE_SCALE = 0.5 would send C2 * 4 = 0.002.
  m = _model(lambda x: 0.3 + 0.0005 * x * x)
  p, src = L.corrected_lane_poly(m, 0.0)
  assert src == L.SRC_LANES
  assert p.c0 == pytest.approx(0.3, abs=1e-3)
  assert p.c2 == pytest.approx(0.0005, abs=1e-6)
  assert p.c2 != pytest.approx(0.002, abs=1e-6)
  for ap2, ap1 in ((S2, S1), (X2, X1)):
    a, b = L.IcLanes(ap1), L.IcLanes(ap2)
    a.poll()
    b.poll()
    assert a.on and b.on
    assert b.poly(m, 0.0) == a.poly(m, 0.0)


@pytest.mark.parametrize("ap2,ap1", [(S2, S1), (X2, X1)])
def test_blind_spot_source_wired_like_ap1(ap2, ap1):
  from opendbc.car.tesla_ap1.values import bsm_wired
  assert bsm_wired(SimpleNamespace(carFingerprint=ap2, brand="tesla_ap1"))
  assert bsm_wired(SimpleNamespace(carFingerprint=ap2, brand="tesla_ap1")) == \
    bsm_wired(SimpleNamespace(carFingerprint=ap1, brand="tesla_ap1"))


# ---------------------------------------------------------------- standstill, Auto Height, longitudinal gate

def test_standstill_and_height_bits_only_on_chassis_config():
  STANDSTILL = 16
  for cand, fp in ((S2, with_pt(ap2_s())), (X2, with_pt(ap2_x()))):
    chassis, pt = flags_for_candidate(cand, fp, standstill=True, ride_height=True, ride_height_drive=True,
                                      ride_height_very_low=(cand == X2))
    assert chassis & STANDSTILL
    assert chassis & 1024 and chassis & 2048
    assert pt == 521                       # powertrain panda never carries standstill / Auto Height bits
    if cand == X2:
      assert chassis & 4096
  # second panda missing at startup: no longitudinal, no second config
  assert len(flags_for_candidate(S2, ap2_s(), standstill=True)) == 1


def test_longitudinal_still_gated_on_second_panda():
  for cand, fp in ((S2, ap2_s()), (X2, ap2_x())):
    cp = CarInterface.get_params(cand, fp, [], False, False, False)
    assert cp.openpilotLongitudinalControl is False
    assert len(cp.safetyConfigs) == 1
  for cand, fp in ((S2, with_pt(ap2_s())), (X2, with_pt(ap2_x()))):
    cp = CarInterface.get_params(cand, fp, [], False, False, False)
    assert cp.openpilotLongitudinalControl is True
    assert len(cp.safetyConfigs) == 2


def test_auto_height_reads_chassis_panda_param_on_two_panda_ap2():
  from opendbc.car.tesla_ap1 import ride_height
  for cand in (S2, X2):
    ctl = _controller(cand, True, [9 | 1024, 521])
    assert ctl.lower_on_park is not None
    # the chassis config (index 0) carries the Park bit; the powertrain config does not
    assert ride_height.tx_supported(ctl.CP.safetyConfigs[0].safetyParam)
    assert not ride_height.tx_supported(ctl.CP.safetyConfigs[-1].safetyParam)


# ---------------------------------------------------------------- regen / decel parity

@pytest.mark.parametrize("ap2,ap1", [(S2, S1), (X2, X1)])
def test_regen_parity(ap2, ap1):
  assert regen_aware.regen_aware_enabled(ap2, stored="") == regen_aware.regen_aware_enabled(ap1, stored="") is True
  assert regen_aware.regen_aware_enabled(ap2, stored="0") is False
  assert regen_aware.regen_car(ap2) == regen_aware.regen_car(ap1)
  from opendbc.car.tesla_ap1 import regen_brake, trims
  assert regen_brake.regen_comfort_brake_enabled(ap2, stored="") == regen_brake.regen_comfort_brake_enabled(ap1, stored="")
  assert trims.chassis_of(ap2) == trims.chassis_of(ap1)
  assert trims.BASE_MASS_KG[str(ap2)] == trims.BASE_MASS_KG[str(ap1)]


def test_regen_x_uses_model_x_car():
  assert regen_aware.regen_car(X2) == regen_aware.regen_car(X1)
  assert regen_aware.regen_car(X2) != regen_aware.regen_car(S1)
  assert regen_aware.regen_car(S2) == regen_aware.regen_car(S1)


def test_decel_defaults_follow_ap1():
  from openpilot.common import bogpilot_ap1_profile as P
  assert {str(S2), str(X2)} <= set(P.LEGACY_TESLA_PLATFORMS)
  assert {str(S2), str(X2)} <= set(P.AP1_PROFILE_CAR_MODELS)
  from openpilot.selfdrive.controls.lib import phase3_long_accel as LA
  assert LA.profiles_default_on(S2) and LA.profiles_default_on(X2)
  assert LA.profiles_default_on(S1) and LA.profiles_default_on(X1)


@pytest.mark.parametrize("ap2,ap1", [(S2, S1), (X2, X1)])
def test_planner_regen_parity(ap2, ap1):
  from openpilot.selfdrive.controls.lib.ap1_planning import Ap1Planning
  def cp(fp):
    return SimpleNamespace(carFingerprint=fp, openpilotLongitudinalControl=True)
  a, b = Ap1Planning(cp(ap1), 0.05), Ap1Planning(cp(ap2), 0.05)
  assert a.regen_enabled == b.regen_enabled is True
  assert a.active == b.active is True


# ---------------------------------------------------------------- zero regressions

def test_ap1_and_preap_detection_unchanged_without_second_panda():
  assert detect_ap1_candidate(ap1_s()) == S1
  assert detect_ap1_candidate(ap1_x()) == X1
  assert startup(preap()) == P1
  for cand, fp in ((S1, ap1_s()), (X1, ap1_x())):
    cp = CarInterface.get_params(cand, fp, [], False, False, False)
    assert len(cp.safetyConfigs) == 1
    assert str(cp.carFingerprint) == str(cand)
