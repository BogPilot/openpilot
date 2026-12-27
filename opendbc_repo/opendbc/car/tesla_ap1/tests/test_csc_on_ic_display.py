"""CSC on IC: the Tesla IC set digit (0x389 DAS_accSpeedLimit) with the nested CSC on IC switch.

On (default, file absent): the digit is hudControl.setSpeed, exactly as before. Off: the digit shows the display set
without the CSC curve drop that card.py hands over as the controller. Only the cluster frames change; the
actuator outputs of the same step are identical.
"""
from collections import deque
from types import SimpleNamespace

import pytest

from opendbc.car import structs
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.tesla_ap1 import cluster as c
from opendbc.car.tesla_ap1 import ic_lanes, toggles
from opendbc.car.tesla_ap1.tests.ap1_harness import make_controller
from opendbc.car.tesla_ap1.values import CAR

NS = 1_000_000_000
STOCK = {
  c.AUTOPILOT_STATUS: bytes.fromhex("020909000000a050"),
  c.DAS_STATUS2: bytes.fromhex("7d004400308000fd"),
  c.DAS_LANES: bytes.fromhex("4157657b7c7e0a30"),
}
CURVE_MS = 45 * CV.MPH_TO_MS    # hud set speed while CSC shows the curve speed
SET_KPH = 65 * CV.MPH_TO_MS / CV.KPH_TO_MS   # the display set without the CSC drop


@pytest.fixture(autouse=True)
def _files(tmp_path, monkeypatch):
  monkeypatch.setattr(toggles, "_ic_integration_path", tmp_path / "EnableICIntegration")
  monkeypatch.setattr(toggles, "_csc_on_ic_path", tmp_path / "CSCOnIC")
  monkeypatch.setattr(ic_lanes, "_iclanes_path", tmp_path / "ICLanes")
  return tmp_path


def _cs():
  stock = {addr: c.unpack(addr, dat) for addr, dat in STOCK.items()}
  return SimpleNamespace(
    out=SimpleNamespace(steeringAngleDeg=0.0, vEgo=25.0, gasPressed=False, standstill=False),
    steer_warning="EAC_ERROR_IDLE", hands_on_level=0, eac_fault=False, eac_status="EAC_ACTIVE",
    acc_state=4, das_control_counters=deque([1]), msg_stw_actn_req={}, stock_steer_counters=[3],
    stock_ap_active=False, cluster_stock=stock)


def _cc():
  CC = structs.CarControl()
  CC.enabled = True
  CC.latActive = True
  CC.longActive = True
  CC.actuators.curvature = 0.0005
  CC.hudControl.setSpeed = CURVE_MS
  return CC


def _cluster(can):
  return {addr: bytes(dat) for addr, dat, bus in can if bus == c.CLUSTER_BUS and addr in STOCK}


def _digit(can):
  return c.unpack(c.DAS_STATUS2, _cluster(can)[c.DAS_STATUS2])["DAS_accSpeedLimit"]


def _non_cluster(can):
  return [(addr, bytes(dat), bus) for addr, dat, bus in can if not (bus == c.CLUSTER_BUS and addr in STOCK)]


@pytest.mark.parametrize("fp", [CAR.TESLA_AP1_MODELS, CAR.TESLA_AP1_MODELX])
def test_default_on_keeps_csc_curve_speed_on_ic(fp, _files):
  assert not (_files / "CSCOnIC").exists()
  ctl = make_controller(long=True, fingerprint=fp)
  ctl.ic_set_no_csc_kph = SET_KPH
  _, can = ctl.update(_cc(), _cs(), NS)
  assert _digit(can) == pytest.approx(45, abs=0.4)


def test_explicit_on_keeps_csc_curve_speed_on_ic(_files):
  (_files / "CSCOnIC").write_text("1")
  ctl = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  ctl.ic_set_no_csc_kph = SET_KPH
  _, can = ctl.update(_cc(), _cs(), NS)
  assert _digit(can) == pytest.approx(45, abs=0.4)


def test_off_shows_set_without_csc_drop_and_leaves_actuators_alone(_files):
  ctl_on = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  ctl_on.ic_set_no_csc_kph = SET_KPH
  act_on, can_on = ctl_on.update(_cc(), _cs(), NS)
  (_files / "CSCOnIC").write_text("0")
  ctl_off = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  ctl_off.ic_set_no_csc_kph = SET_KPH
  act_off, can_off = ctl_off.update(_cc(), _cs(), NS)
  assert _digit(can_on) == pytest.approx(45, abs=0.4)
  assert _digit(can_off) == pytest.approx(65, abs=0.4)
  assert _non_cluster(can_off) == _non_cluster(can_on)
  assert act_off.accel == act_on.accel and act_off.steeringAngleDeg == act_on.steeringAngleDeg
  # every other cluster frame is unchanged
  for addr in (c.AUTOPILOT_STATUS, c.DAS_LANES):
    assert _cluster(can_off)[addr] == _cluster(can_on)[addr]


def test_off_without_card_value_falls_back_to_hud_set(_files):
  (_files / "CSCOnIC").write_text("0")
  ctl = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  _, can = ctl.update(_cc(), _cs(), NS)
  assert _digit(can) == pytest.approx(45, abs=0.4)


def test_cluster_integration_off_still_sends_nothing(_files):
  (_files / "EnableICIntegration").write_text("0")
  (_files / "CSCOnIC").write_text("0")
  ctl = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  ctl.ic_set_no_csc_kph = SET_KPH
  _, can = ctl.update(_cc(), _cs(), NS)
  assert _cluster(can) == {}


def test_toggle_is_reread_within_a_second(_files):
  ctl = make_controller(long=True, fingerprint=CAR.TESLA_AP1_MODELS)
  ctl.ic_set_no_csc_kph = SET_KPH
  _, can = ctl.update(_cc(), _cs(), NS)
  assert _digit(can) == pytest.approx(45, abs=0.4)
  (_files / "CSCOnIC").write_text("0")
  for i in range(101):
    _, can = ctl.update(_cc(), _cs(), NS + i)
  assert _digit(can) == pytest.approx(65, abs=0.4)
