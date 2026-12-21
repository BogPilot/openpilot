"""AP2 / AP2.5 Model S and X: platforms, gate, params, controller.

Synthetic only. No AP2 car or capture exists, so every fingerprint here is built
from Tinkla's AP2 dicts and tesla_powertrain.dbc message lengths, and nothing
here proves behaviour on a car.
"""
from collections import deque
from types import SimpleNamespace

import pytest

from opendbc.car import structs
from opendbc.car.tesla_ap1 import toggles
from opendbc.car.tesla_ap1.ap2_gate import ap2_powertrain_present
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.modelx_fingerprint import detect_ap1_candidate
from opendbc.car.tesla_ap1.safety_flags import dashcam_only_for_candidate, flags_for_candidate
from opendbc.car.tesla_ap1.tests.ap1_harness import decode, make_controller, record_requests
from opendbc.car.tesla_ap1.tests.tinkla_modelx_data import TINKLA_AP1_MODELX, TINKLA_AP2_MODELS, TINKLA_AP2_MODELX
from opendbc.car.tesla_ap1.values import (
  CANBUS, CAR, CarControllerParams, TeslaAp1SafetyFlags, TeslaPlatform, is_ap1_family, is_ap2, is_model_x,
)
from opendbc.car.tesla_ap1.ap1_platform import classify_tesla_platform

S2 = CAR.TESLA_AP2_MODELS
X2 = CAR.TESLA_AP2_MODELX
S1 = CAR.TESLA_AP1_MODELS
X1 = CAR.TESLA_AP1_MODELX
MOBILEYE = {0x399: 8, 0x2B9: 8, 0x488: 4}
PT_BUS = {0x106: 8, 0x116: 6, 0x1F8: 8, 0x256: 8}
AP_PT_BUS = {0x2BF: 8}
CHASSIS_PARAM = int(TeslaAp1SafetyFlags.AP1)
LONG = int(TeslaAp1SafetyFlags.LONG_CONTROL)
PT_PARAM = int(TeslaAp1SafetyFlags.AP2_POWERTRAIN)


def _fp(bus0, with_pt=True):
  fp = {0: dict(bus0), 2: dict(MOBILEYE)}
  if with_pt:
    fp[CANBUS.powertrain] = dict(PT_BUS)
    fp[CANBUS.autopilot_powertrain] = dict(AP_PT_BUS)
  return fp


def _params(candidate, fp, docs=False):
  return CarInterface.get_params(candidate, fp, [], False, False, docs)


def test_platforms_and_specs():
  assert S2.config.specs.wheelbase == pytest.approx(2.959)
  assert X2.config.specs.wheelbase == pytest.approx(2.964)
  assert S2.config.specs.steerRatio == pytest.approx(15.0)
  assert X2.config.specs.steerRatio == pytest.approx(15.0)
  # AP2 has no rate table of its own: CarControllerParams is one class for the brand, the AP1 table.
  assert not hasattr(CarControllerParams, "AP2_ANGLE_RATE_LIMIT_UP")
  for candidate in (S2, X2):
    assert is_ap2(candidate) and is_ap1_family(candidate)
    assert is_ap2(str(candidate))
  assert is_model_x(X1) and is_model_x(X2) and not is_model_x(S1) and not is_model_x(S2)
  assert not is_ap2(S1) and not is_ap2(X1) and not is_ap2(None) and not is_ap2(True)


def test_platform_enum_maps_ap2_by_name_only():
  assert classify_tesla_platform(S2) == TeslaPlatform.ap2
  assert classify_tesla_platform(X2) == TeslaPlatform.ap2
  # A fingerprint dict never selects AP2.
  assert classify_tesla_platform(_fp(TINKLA_AP2_MODELS)) != TeslaPlatform.ap2


def test_ap2_markers_keep_ap2_s_out_of_ap1_detection():
  assert detect_ap1_candidate(_fp(TINKLA_AP2_MODELS)) is None
  assert detect_ap1_candidate(_fp(TINKLA_AP2_MODELX)) in (X1, None)
  assert detect_ap1_candidate(_fp(TINKLA_AP2_MODELX)) != X2


def test_gate_needs_every_powertrain_message_at_its_length():
  assert ap2_powertrain_present(_fp({}, with_pt=True))
  assert not ap2_powertrain_present(_fp({}, with_pt=False))
  for addr in PT_BUS:
    fp = _fp({})
    del fp[CANBUS.powertrain][addr]
    assert not ap2_powertrain_present(fp), hex(addr)
    fp = _fp({})
    fp[CANBUS.powertrain][addr] = 3
    assert not ap2_powertrain_present(fp), hex(addr)
  fp = _fp({})
  del fp[CANBUS.autopilot_powertrain]
  assert not ap2_powertrain_present(fp)
  fp = _fp({})
  fp[CANBUS.autopilot_powertrain][0x2BF] = 6
  assert not ap2_powertrain_present(fp)
  # Chassis traffic on bus 0 or 2 is not powertrain traffic.
  fp = _fp({})
  fp[0].update(PT_BUS)
  del fp[CANBUS.powertrain]
  assert not ap2_powertrain_present(fp)
  for bad in (None, [], "x", 3, {4: "nope"}, {4: {True: 8}}):
    assert ap2_powertrain_present(bad) is False


def test_flags_with_and_without_second_panda():
  for candidate in (S2, X2):
    assert flags_for_candidate(candidate, _fp({}, with_pt=False)) == (CHASSIS_PARAM,)
    assert flags_for_candidate(candidate, None) == (CHASSIS_PARAM,)
    chassis, pt = flags_for_candidate(candidate, _fp({}))
    assert chassis == CHASSIS_PARAM | LONG == 9
    assert pt == CHASSIS_PARAM | LONG | PT_PARAM == 521
    assert not dashcam_only_for_candidate(candidate)


def test_params_lateral_only_without_second_panda():
  for candidate, bus0 in ((S2, TINKLA_AP2_MODELS), (X2, TINKLA_AP1_MODELX)):
    cp = _params(candidate, _fp(bus0, with_pt=False))
    assert cp.brand == "tesla_ap1"
    assert cp.dashcamOnly is False
    assert cp.openpilotLongitudinalControl is False
    assert len(cp.safetyConfigs) == 1 and cp.safetyConfigs[0].safetyParam == 8
    assert cp.steerControlType == structs.CarParams.SteerControlType.angle
    # Model X (AP1 and AP2 / AP2.5) 0.15 s, Model S 0.25 s
    assert cp.steerActuatorDelay == pytest.approx(0.15 if candidate == X2 else 0.25)
    assert cp.steerLimitTimer == pytest.approx(1.0)
    assert cp.radarUnavailable is False


def test_params_longitudinal_with_second_panda():
  for candidate, bus0 in ((S2, TINKLA_AP2_MODELS), (X2, TINKLA_AP1_MODELX)):
    cp = _params(candidate, _fp(bus0))
    assert cp.dashcamOnly is False
    assert cp.openpilotLongitudinalControl is True
    # 9 | STANDSTILL (16) = 25: standstill engage is on by default on AP2 as on AP1 when openpilot longitudinal is on.
    assert [c.safetyParam for c in cp.safetyConfigs] == [25, 521]
    assert all(str(c.safetyModel) == "tesla" for c in cp.safetyConfigs)
    # Model X (AP1 and AP2 / AP2.5) 0.15 s, Model S 0.25 s
    assert cp.steerActuatorDelay == pytest.approx(0.15 if candidate == X2 else 0.25)


def test_params_long_off_when_user_disables_it(monkeypatch):
  import opendbc.car.tesla_ap1.interface as iface
  monkeypatch.setattr(iface, "disable_openpilot_long", lambda: True)
  cp = _params(S2, _fp(TINKLA_AP2_MODELS))
  assert cp.openpilotLongitudinalControl is False
  assert [c.safetyParam for c in cp.safetyConfigs] == [8]


def test_params_dashcam_without_chassis_signature():
  cp = _params(S2, {})
  assert cp.dashcamOnly is True
  assert cp.openpilotLongitudinalControl is False
  assert str(cp.safetyConfigs[0].safetyModel) == "noOutput"
  # The second panda cannot make a car without the chassis signature drivable.
  cp = _params(S2, {CANBUS.powertrain: dict(PT_BUS), CANBUS.autopilot_powertrain: dict(AP_PT_BUS)})
  assert cp.dashcamOnly is True and cp.openpilotLongitudinalControl is False


def test_manual_x2_with_model_s_only_messages_stays_dashcam():
  s_like = _fp(TINKLA_AP2_MODELS)
  assert _params(X2, s_like).dashcamOnly is True


def _cs():
  return SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=1.0, vEgo=10.0, gasPressed=False, standstill=False),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE",
    acc_state=4, das_control_counters=deque([1]), msg_stw_actn_req={}, cluster_stock={},
    stock_steer_counters=[3], stock_ap_active=False,
  )


def _step(controller, long_active=True):
  CC = structs.CarControl()
  CC.enabled = True
  CC.latActive = True
  CC.longActive = long_active
  CC.actuators.accel = 0.4
  CC.actuators.steeringAngleDeg = 4.0
  reqs = record_requests(controller)
  _out, can = controller.update(CC, _cs(), 10_000_000)
  return reqs, can


def _controller(candidate, long, configs):
  from opendbc.car.tesla_ap1.carcontroller import CarController
  from opendbc.car.tesla_ap1.values import DBC
  CP = SimpleNamespace(carFingerprint=candidate, openpilotLongitudinalControl=long,
                       safetyConfigs=[SimpleNamespace(safetyParam=p) for p in configs])
  ctl = CarController(DBC[candidate], CP)
  update = ctl.update
  ctl.update = lambda CC, CS, now: update(CC.as_reader() if hasattr(CC, "as_reader") else CC, CS, now)
  return ctl


def test_controller_sends_das_control_on_both_buses_with_second_panda():
  for candidate in (S2, X2):
    ctl = _controller(candidate, True, [9, 521])
    assert ctl.ap1_steer_ramp is not None and ctl.ap1_steer_sync is not None
    assert ctl.cluster is not None and ctl.ic_lanes is not None   # AP1 dash takeover on AP2 / AP2.5
    assert ctl.ap1_accel_smoother is not None and ctl.ap1_jerk_limit is not None
    _reqs, can = _step(ctl)
    das = [(f[0], f[2]) for f in can if f[0] in (0x2B9, 0x2BF)]
    assert (0x2B9, CANBUS.chassis) in das
    assert (0x2BF, CANBUS.powertrain) in das
    assert all(src in (CANBUS.chassis, CANBUS.powertrain) for _a, src in das)
    # Both copies carry the same values and the same counter.
    by_addr = {f[0]: decode(f[0], f[1])[1] for f in can if f[0] in (0x2B9, 0x2BF)}
    assert by_addr[0x2B9] == by_addr[0x2BF]


def test_controller_without_second_panda_is_lateral_only():
  for candidate in (S2, X2):
    ctl = _controller(candidate, False, [8])
    assert ctl.ap1_accel_smoother is None and ctl.ap1_jerk_limit is None
    _reqs, can = _step(ctl)
    assert not [f for f in can if f[0] in (0x2B9, 0x2BF)]
    assert [f for f in can if f[0] == 0x488]


def test_second_panda_config_alone_does_not_enable_powertrain_frames():
  # openpilot long off in CarParams: no DAS_control on either bus, even with two configs.
  ctl = _controller(S2, False, [9, 521])
  _reqs, can = _step(ctl)
  assert not [f for f in can if f[0] in (0x2B9, 0x2BF)]


def test_steering_is_identical_to_ap1_model_s():
  ap2 = _controller(S2, True, [9, 521])
  ap1 = _controller(S1, True, [9])
  ap1.cluster = None
  _r, can2 = _step(ap2)
  _r, can1 = _step(ap1)
  s2 = [(f[0], f[1], f[2]) for f in can2 if f[0] == 0x488]
  s1 = [(f[0], f[1], f[2]) for f in can1 if f[0] == 0x488]
  assert s2 and s2 == s1


def test_ap1_model_s_still_chassis_only():
  ctl = _controller(S1, True, [9])
  ctl.cluster = None
  _r, can = _step(ctl)
  assert [f[0] for f in can if f[0] in (0x2B9, 0x2BF)] == [0x2B9]


def test_no_openpilot_long_file_toggle_path_is_unused_by_ap2():
  # Standstill engage is on by default on AP2 / AP2.5 as on AP1 (only takes effect with openpilot longitudinal).
  assert toggles.ap1_standstill_engage(S2) is True
  assert toggles.ap1_standstill_engage(X2) is True


def test_controller_frames_pass_each_panda_safety_mode():
  from opendbc.safety.tests.libsafety import libsafety_py
  lib = libsafety_py.libsafety
  chassis_param, pt_param = flags_for_candidate(S2, _fp({}))
  ctl = _controller(S2, True, [chassis_param, pt_param])
  _r, can = _step(ctl)
  chassis = [f for f in can if f[2] < CANBUS.powertrain]
  powertrain = [f for f in can if f[2] >= CANBUS.powertrain]
  assert chassis and powertrain

  def send(param, frames, offset):
    assert lib.set_safety_hooks(10, param) == 0
    lib.init_tests()
    lib.set_timer(1000)
    lib.set_controls_allowed(True)
    return {(f[0], f[2]): bool(lib.safety_tx_hook(libsafety_py.make_CANPacket(f[0], f[2] - offset, bytes(f[1])))) for f in frames}

  # Frames for each bus group pass the panda that owns that bus group, and nothing else is in the group.
  assert all(send(chassis_param, chassis, 0).values())
  assert {addr for addr, _bus in send(pt_param, powertrain, CANBUS.powertrain)} == {0x2BF}
  assert all(send(pt_param, powertrain, CANBUS.powertrain).values())
  # The powertrain panda refuses the chassis group and the chassis panda refuses the powertrain frame.
  assert not any(send(pt_param, chassis, 0).values())
  assert not any(send(chassis_param, powertrain, CANBUS.powertrain).values())


def test_ap2_radar_is_the_ap1_radar_on_the_ap1_radar_bus():
  # From Tinkla's code only (AP2 Model S radar handled like AP1); not verified on an AP2 or AP2.5 car log.
  from opendbc.car import Bus
  from opendbc.car.tesla_ap1.radar_interface import RadarInterface, get_radar_can_parser
  from opendbc.car.tesla_ap1.values import DBC
  for candidate, bus0 in ((S2, TINKLA_AP2_MODELS), (X2, TINKLA_AP1_MODELX)):
    for with_pt in (False, True):
      cp = _params(candidate, _fp(bus0, with_pt=with_pt))
      assert cp.radarUnavailable is False
      assert DBC[candidate][Bus.radar] == DBC[S1][Bus.radar] == "tesla_radar_bosch_generated"
      parser = get_radar_can_parser(cp)
      assert parser is not None and parser.bus == CANBUS.radar == 1
      ri = RadarInterface(cp)
      assert ri.preap is False


def test_ap1_and_preap_radar_unchanged(monkeypatch, tmp_path):
  from pathlib import Path
  from opendbc.car.tesla_ap1.preap import params as pp
  from opendbc.car.tesla_ap1.radar_interface import get_radar_can_parser
  from opendbc.car.tesla_ap1.values import AP1_CHASSIS_SIGNATURE
  ap1_s_fp = {0: dict(AP1_CHASSIS_SIGNATURE), 2: dict(MOBILEYE)}
  for candidate, fp in ((S1, ap1_s_fp), (X1, _fp(TINKLA_AP1_MODELX, with_pt=False))):
    cp = _params(candidate, fp)
    assert cp.radarUnavailable is False
    assert get_radar_can_parser(cp).bus == CANBUS.radar
  # Pre-AP: radar only with the Bosch radar retrofit setting, off by default.
  monkeypatch.setattr(pp, "_params_dir", Path(tmp_path))
  cp = _params(CAR.TESLA_PREAP_MODELS, {})
  assert cp.radarUnavailable is True
  assert get_radar_can_parser(cp) is None
