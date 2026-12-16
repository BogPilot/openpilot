"""AP1 Throttle Gate toggle (AP1ThrottleGate, default off) through the real planner: off (the default) keeps the stock 0/1
allowThrottle cut, on builds the gate, and switching it while running takes effect. Needs the native planner (runs on AGNOS)."""
import os
import tempfile
import pytest

try:
  from opendbc.car.tesla_ap1.throttle_gate import Ap1ThrottleCap
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  from openpilot.selfdrive.controls.tests.test_ap1_curve_speed_planner import SM, ap1_cp, msgs
except ImportError as e:   # dlopen of the native MPC / msgq libraries fails off-device
  pytest.skip(f"native planner unavailable: {e}", allow_module_level=True)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
  with tempfile.TemporaryDirectory() as d:
    monkeypatch.setenv("BOGPILOT_PARAMS_DIR", os.path.join(d, "bp"))
    yield d
  from openpilot.common.params import Params
  for k in ("AP1ThrottleGate", "LongitudinalTune"):   # leave the shared params as found for later tests
    Params().remove(k)


def _store(p):
  s = p.long_accel.store
  for k in ("AP1ThrottleGate", "LongitudinalTune"):
    s.remove(k)
  s.invalidate()
  return s


def step(p, prob):
  m = msgs(20.0, 30.0)
  m['modelV2'].meta.disengagePredictions.gasPressProbs = [1.0, float(prob), 1.0, 1.0, 1.0, 1.0]
  p.update(SM(m))


def test_default_off_keeps_the_stock_cut():
  p = LongitudinalPlanner(ap1_cp(), init_v=20.0)
  _store(p)
  p._throttle_gate_on = None
  p._update_throttle_gate()
  assert p.ap1_throttle_gate is None
  step(p, 0.9)
  step(p, 0.0)
  assert p.allow_throttle is False and p.throttle_cut == 0.0     # stock: a single "no throttle" frame cuts at once


def test_on_builds_the_gate_and_off_drops_it_while_running():
  p = LongitudinalPlanner(ap1_cp(), init_v=20.0)
  s = _store(p)
  s.put_bool("AP1ThrottleGate", True, block=True)
  s.invalidate()
  p._update_throttle_gate()
  assert isinstance(p.ap1_throttle_gate, Ap1ThrottleCap)
  step(p, 0.9)
  step(p, 0.0)
  assert p.allow_throttle is True and 0.0 < p.throttle_cut < 0.5     # gate: a single frame is a partial cut
  s.put_bool("AP1ThrottleGate", False, block=True)
  s.invalidate()
  p._update_throttle_gate()
  assert p.ap1_throttle_gate is None and p.throttle_cut == 0.0


def test_longitudinal_tuning_off_also_turns_it_off():
  p = LongitudinalPlanner(ap1_cp(), init_v=20.0)
  s = _store(p)
  s.put_bool("AP1ThrottleGate", True, block=True)
  s.put_bool("LongitudinalTune", False, block=True)
  s.invalidate()
  p._update_throttle_gate()
  assert p.ap1_throttle_gate is None
