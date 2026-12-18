"""Dashboard / engage speed limit worked out only when its inputs can have changed (carstate.py _speed_limit_due).

A CarState that works the limit out on every step (the old behaviour: _speed_limit_due forced True) and the real one
get the same random frame streams: arrivals at the real rates with jitter, drops longer than the 3 s freshness window,
base-map mux changes, unit changes and gaps between steps. Both must publish the same limits on every step.
"""
import random
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.car.tesla.compat097 import CANPacker
from openpilot.selfdrive.car.tesla.compat097 import Bus
from openpilot.common.conversions import Conversions as CV
from openpilot.selfdrive.car.tesla.carstate import CarState
from openpilot.selfdrive.car.tesla.preap.carstate import PreApCarState
from openpilot.selfdrive.car.tesla.values import CAR

PACKER = CANPacker("tesla_ap1_can")
MPH = CV.MPH_TO_MS


class EveryStep(CarState):
  """The previous behaviour: the limit chain runs on every step."""
  def _speed_limit_due(self, cp, cp_cam):
    return True


class PreApEveryStep(PreApCarState):
  """The previous behaviour: the limit work runs on every step."""
  def _speed_limit_due(self, cp):
    return True


class Rig:
  def __init__(self, state_cls, fingerprint, split=False):
    self.split = split   # a second, empty parser update() between the frames and the CarState read (clears vl_all)
    cp = SimpleNamespace(carFingerprint=fingerprint, openpilotLongitudinalControl=True)
    self.state, self.parsers = state_cls(cp), state_cls.get_can_parsers(cp)
    self.chassis, self.cam = self.parsers[Bus.chassis], self.parsers.get(Bus.cam)
    self.preap = isinstance(self.state, PreApCarState)
    self.runs = 0
    inner = self.state._update_speed_limit

    def counted(*args):
      self.runs += 1
      return inner(*args)
    self.state._update_speed_limit = counted

  def step(self, t, chassis, cam):
    self.chassis.update([(t, [(a, d, b) for a, d, b in chassis])])
    if self.split:
      self.chassis.update([(t + 1, [])])
    if self.cam is not None:
      self.cam.update([(t, [(a, d, b) for a, d, b in cam])])
      if self.split:
        self.cam.update([(t + 1, [])])
    out = self.state.update(self.parsers)
    if self.preap:
      return out.bogpilot.dashboardSpeedLimit, self.state.engage_limit_ms
    return out.bogpilot.dashboardSpeedLimit, self.state._sl_engage, self.state.dash_hold_ms, out.cruiseState.speed


def _stream(seed, n_steps):
  """(t_ns, [(msg, values)] chassis, [(msg, values)] cam) per step."""
  rnd = random.Random(seed)
  t = 1_000_000_000
  units = rnd.choice([0, 1])
  map_code, mpp, fused, vision, base, cls = 6, 25, 25, 25, 24.6, 3
  silent = {}   # message -> step it comes back
  counter = 0
  for i in range(n_steps):
    t += rnd.choice([10_000_000] * 30 + [9_000_000, 12_000_000, 25_000_000, 400_000_000])
    ch, cam = [], []
    # occasional drop of one source for 0.5 .. 5 s
    if rnd.random() < 0.002:
      silent[rnd.choice(["map", "gps", "sign", "fused"])] = i + rnd.randint(50, 500)
    on = lambda name: silent.get(name, -1) <= i
    if rnd.random() < 0.01:   # the world changes
      map_code = rnd.choice([0, 3, 6, 9, 12, 14, 26, 30, 31, 31, 6, 12])
      mpp = rnd.choice([0, 15, 25, 35, 55, 65, 155, 25, 55])
      fused = rnd.choice([0, 15, 25, 35, 55, 65, 155, 25, 55])
      vision = rnd.choice([0, 25, 25, 55, 35, 155, fused])
      base = rnd.choice([0.0, 0.0, 24.6, 24.6, 34.5, 54.0, 64.0])
      cls = rnd.choice([1, 3, 4, 6, 6])
      if rnd.random() < 0.1:
        units = 1 - units
    if i % 50 == rnd.randint(0, 3) and on("map"):
      ch.append(("UI_driverAssistMapData", {"UI_mapSpeedLimit": map_code, "UI_roadClass": cls}))
    if i % 100 == rnd.randint(0, 3) and on("gps"):
      ch.append(("UI_gpsVehicleSpeed", {"UI_mppSpeedLimit": mpp, "UI_mapSpeedLimitUnits": units}))
    if i % 10 == rnd.randint(0, 2) and on("sign"):
      counter = (counter + 1) % 16
      mux = rnd.choice([0, 1, 2, 3, 3, 3, 4, 5])
      vals = {"UI_roadSign": mux, "UI_roadSignCounter": counter}
      if mux == 3:
        vals["UI_baseMapSpeedLimitMPS"] = base * MPH
      ch.append(("UI_driverAssistRoadSign", vals))
    if i % 48 == rnd.randint(0, 3) and on("fused"):
      cam.append(("AutopilotStatus", {"DAS_fusedSpeedLimit": fused, "DAS_visionOnlySpeedLimit": vision}))
    yield t, ch, cam


CASES = [(EveryStep, CarState, CAR.TESLA_AP1_MODELS), (EveryStep, CarState, CAR.TESLA_AP1_MODELX),
         (PreApEveryStep, PreApCarState, CAR.TESLA_PREAP_MODELS)]


@pytest.mark.parametrize("old_cls,new_cls,fingerprint", CASES)
@pytest.mark.parametrize("seed,split", [(s, s % 3 == 2) for s in range(12)])
def test_limits_match_the_every_step_version(old_cls, new_cls, fingerprint, seed, split):
  ref, new = Rig(old_cls, fingerprint, split), Rig(new_cls, fingerprint, split)
  steps = 0
  seen = set()
  for t, ch, cam in _stream(seed, 4000):
    pk = lambda parser, msgs: [(a, d, b) for a, d, b in
                               (PACKER.make_can_msg(name, parser.bus, vals) for name, vals in msgs)]
    c, m = pk(ref.chassis, ch), (pk(ref.cam, cam) if ref.cam is not None else [])
    a = ref.step(t, c, m)
    b = new.step(t, c, m)
    assert a == b, (seed, steps, a, b)
    seen.add((round(a[0], 3), round(a[1], 3)))
    steps += 1
  assert ref.runs == steps
  assert len(seen) >= 4   # the limits really move (not a test of zeros)
  assert new.runs < steps * 0.4, new.runs   # the random streams are busier than the car; the real ratio is in the replay notes


@pytest.mark.parametrize("new_cls,fingerprint", [(CarState, CAR.TESLA_AP1_MODELS), (PreApCarState, CAR.TESLA_PREAP_MODELS)])
def test_idle_bus_runs_only_for_the_time_flips(new_cls, fingerprint):
  """No frame at all after the first: the chain reruns only when a window runs out, not every step."""
  new = Rig(new_cls, fingerprint)
  t = 1_000_000_000
  c = [PACKER.make_can_msg("UI_gpsVehicleSpeed", new.chassis.bus, {"UI_mppSpeedLimit": 25, "UI_mapSpeedLimitUnits": 0}),
       PACKER.make_can_msg("UI_driverAssistMapData", new.chassis.bus, {"UI_mapSpeedLimit": 6}),
       PACKER.make_can_msg("UI_driverAssistRoadSign", new.chassis.bus, {"UI_roadSign": 3, "UI_roadSignCounter": 1, "UI_baseMapSpeedLimitMPS": 24.6 * MPH})]
  new.step(t, [(a, d, b) for a, d, b in c], [])
  for _ in range(800):   # 8 s
    t += 10_000_000
    new.step(t, [], [])
  assert new.runs <= 8, new.runs
