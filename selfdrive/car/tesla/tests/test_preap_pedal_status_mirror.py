"""The Comma Pedal row (Settings > Vehicle Controls) follows the CAN stream even when the Pre-AP CarController never runs.

PedalDetected is written by PreApCarState (display only, change only). Before that, only PreApCarController wrote it, so with the
openpilot toggle off, passive/dashcam, or controlsd not up the row said "Not detected" with a live pedal. Live presence is the car
message carState.bogpilot.preapPedalDetected; no heartbeat file is written.
Synthetic frames from the DBC packer only; the clock is faked so the 0.5 s IDX timeout is real.
"""
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import CANDefine
from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.selfdrive.car.tesla.preap import calib, params
from openpilot.selfdrive.car.tesla.preap import carstate as cs_mod
from openpilot.selfdrive.car.tesla.preap.carstate import PreApCarState
from openpilot.selfdrive.car.tesla.preap.params import PreApParamKeys
from openpilot.selfdrive.car.tesla.values import CAR, DBC

STEP_S = 0.01   # card.py rate


class _Clock:
  """Wall clock (time.time) and monotonic clock (time.monotonic) advance together; the wall clock can also jump."""
  def __init__(self):
    self.t = 1_700_000_000.0
    self.m = 500_000.0

  def time(self):
    return self.t

  def monotonic(self):
    return self.m



def _live(car, alive=True):
  """What the Comma Pedal row sees: the car message the CarState publishes."""
  return calib.pedal_live_from_car_state(alive, SimpleNamespace(preapPedalDetected=bool(car.cs.preap_pedal_detected)))


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
  monkeypatch.setattr(params, "_params_dir", tmp_path)
  clk = _Clock()
  monkeypatch.setattr(cs_mod, "time", SimpleNamespace(time=clk.time, monotonic=clk.monotonic))
  return clk


class _Car:
  def __init__(self, clk, ibooster=False):
    if ibooster:
      params.set_bool(PreApParamKeys.HAS_IBOOSTER, True)
    self.clk = clk
    self.ibooster = ibooster
    CP = SimpleNamespace(carFingerprint=CAR.TESLA_PREAP_MODELS, openpilotLongitudinalControl=True)
    self.cs = PreApCarState(CP)
    self.parsers = PreApCarState.get_can_parsers(CP)
    dbc = DBC[CAR.TESLA_PREAP_MODELS][Bus.chassis]
    self.pk = CANPacker(dbc)
    dv = CANDefine(dbc).dv
    park = next(k for k, v in dv["DI_torque2"]["DI_gear"].items() if v == "DI_GEAR_P")
    self.base = {"DI_torque2": {"DI_gear": park}, "BrakeMessage": {"driverBrakeStatus": 1}, "SDM1": {}, "DI_state": {},
                 "EPAS_sysStatus": {}, "ESP_B": {}, "DI_torque1": {}, "STW_ANGLHP_STAT": {}, "GTW_carState": {}, "STW_ACTN_RQ": {}}
    self.idx = 0
    self.nanos = 0
    self.i = 0

  def run(self, steps, pedal_bus=2, idx_moves=True):
    for _ in range(steps):
      self.clk.t += STEP_S
      self.clk.m += STEP_S
      self.nanos += int(STEP_S * 1e9)
      frames = []
      for n, v in self.base.items():
        a, dat, _ = self.pk.make_can_msg(n, 0, v)
        frames.append((a, dat, 0))
      if self.ibooster and self.i % 2 == 0:
        a, dat, _ = self.pk.make_can_msg("ECU_BrakeStatus", 0, {"BrakeOK": 1, "Status": 0, "BrakePedalPosition": 3.0})
        frames.append((a, dat, 0))
      if pedal_bus is not None and self.i % 2 == 0:
        if idx_moves:
          self.idx = (self.idx + 1) % 16
        a, dat, _ = self.pk.make_can_msg("GAS_SENSOR", pedal_bus, {"INTERCEPTOR_GAS": 0.0, "INTERCEPTOR_GAS2": 0.1015936256 * (self.idx % 2), "STATE": 0, "IDX": self.idx})
        frames.append((a, dat, pedal_bus))
      for p in self.parsers.values():
        p.update([(self.nanos, frames)])
      self.cs.op_enabled = False
      self.cs.update(self.parsers)   # CarState only: no CarController anywhere in this file
      self.i += 1


@pytest.mark.parametrize("ibooster", [False, True])
@pytest.mark.parametrize("bus", [0, 2])
def test_status_is_written_with_no_controller(_env, ibooster, bus):
  car = _Car(_env, ibooster)
  car.run(200, pedal_bus=bus)
  assert car.cs.preap_pedal_detected
  assert params.get_bool(PreApParamKeys.PEDAL_DETECTED)
  assert _live(car)


@pytest.mark.parametrize("ibooster", [False, True])
def test_no_pedal_or_a_stuck_counter_is_not_detected(_env, ibooster):
  car = _Car(_env, ibooster)
  car.run(200, pedal_bus=None)
  assert not params.get_bool(PreApParamKeys.PEDAL_DETECTED)
  assert not _live(car)
  car2 = _Car(_env, ibooster)
  car2.run(200, pedal_bus=2, idx_moves=False)   # IDX never changes after the first frame: times out
  assert not car2.cs.preap_pedal_detected
  assert not params.get_bool(PreApParamKeys.PEDAL_DETECTED)


def test_a_pedal_that_stops_goes_not_detected(_env):
  car = _Car(_env)
  car.run(200, pedal_bus=2)
  assert params.get_bool(PreApParamKeys.PEDAL_DETECTED)
  car.run(200, pedal_bus=None)   # 2 s of silence: the 0.5 s IDX timeout clears it
  assert not car.cs.preap_pedal_detected
  assert not params.get_bool(PreApParamKeys.PEDAL_DETECTED)
  assert not _live(car)


def test_the_row_is_not_live_once_car_state_stops(_env):
  car = _Car(_env)
  car.run(200, pedal_bus=2)
  assert _live(car)
  assert not _live(car, alive=False)   # offroad or card down: PedalDetected may stay latched, the row does not say live
  assert not calib.pedal_live_from_car_state(True, None)


def test_no_heartbeat_file_and_pedal_detected_is_written_only_on_change(_env, monkeypatch):
  writes = []
  real_bool, real_float = cs_mod.set_bool, cs_mod.set_float
  monkeypatch.setattr(cs_mod, "set_bool", lambda k, v: (writes.append((k, v)), real_bool(k, v)))
  monkeypatch.setattr(cs_mod, "set_float", lambda k, v: (writes.append((k, v)), real_float(k, v)))
  car = _Car(_env)
  car.run(500, pedal_bus=2)    # 5 s heard
  car.run(200, pedal_bus=None)  # silence: times out
  car.run(300, pedal_bus=2)    # heard again
  detected = [v for k, v in writes if k == PreApParamKeys.PEDAL_DETECTED]
  assert detected == [False, True, False, True] or detected == [True, False, True]
  assert not [k for k, _ in writes if k in (PreApParamKeys.PEDAL_SEEN_TS, PreApParamKeys.PEDAL_SEEN_MONO)]
  assert not (params._params_dir / PreApParamKeys.PEDAL_SEEN_TS).exists()
  assert not (params._params_dir / PreApParamKeys.PEDAL_SEEN_MONO).exists()


def test_heartbeat_files_from_an_older_build_are_removed_at_car_start(_env):
  for key in (PreApParamKeys.PEDAL_SEEN_TS, PreApParamKeys.PEDAL_SEEN_MONO):
    (params._params_dir / key).write_text("123.0")
  _Car(_env)
  assert not (params._params_dir / PreApParamKeys.PEDAL_SEEN_TS).exists()
  assert not (params._params_dir / PreApParamKeys.PEDAL_SEEN_MONO).exists()


def test_a_read_only_params_dir_does_not_stop_carstate(_env, monkeypatch):
  def boom(*_a, **_k):
    raise OSError("read-only")
  monkeypatch.setattr(cs_mod, "set_bool", boom)
  car = _Car(_env)
  car.run(50, pedal_bus=2)
  assert car.cs.preap_pedal_detected


def test_the_controller_no_longer_writes_the_status(_env):
  from openpilot.selfdrive.car.tesla.preap.carcontroller import PreApCarController
  CP = SimpleNamespace(carFingerprint=CAR.TESLA_PREAP_MODELS, openpilotLongitudinalControl=True)
  cc = PreApCarController(DBC[CAR.TESLA_PREAP_MODELS], CP)
  assert cc._update_detection_and_calib(SimpleNamespace(preap_pedal_detected=True, preap_pedal_raw=0.8, di_gas=0.0)) is True
  assert not (params._params_dir / PreApParamKeys.PEDAL_DETECTED).exists()
  assert not (params._params_dir / PreApParamKeys.PEDAL_SEEN_TS).exists()
