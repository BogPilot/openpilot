"""One stuck thermal zone on AP1 must not read as an overheat.

A 13 s read stall on the gpu0-usr zone froze every temperature (one reader for all zones) and, with the strict stale rule
AP1 had, published thermalStatus overheated after 10 s while the device was at 64 to 69 C: a soft disable engaged. Now each
zone has its own reader (bg_reads.ZoneThermalReads) and AP1 gets the "nap" rule Pre-AP already had: stale temperatures fail
hot only if the reading is warm or after THERMAL_FAIL_HOT_S more of staleness. A real hot reading, or a zone (or every
zone) silent that long, still fails hot. Part 1 runs anywhere; part 2 (hardwared end to end) needs msgq."""
import threading
import time

import pytest

from openpilot.cereal import log
from openpilot.common.hardware.base import ThermalConfig
import openpilot.system.hardware.bg_reads as bg

ThermalStatus = log.DeviceState.ThermalStatus
WARM_C = 88.0  # tici overheated band entry (hardwared THERMAL_BANDS)
OK_TOP_C = 96.0  # tici ok band top: the band logic alone leaves ok only above this


class FakeParams:
  def __init__(self, **values):
    self.values = values

  def get(self, key, *a, **kw):
    return self.values.get(key)


class Zone:
  def __init__(self, name, temp, block=None):
    self.name = name
    self.temp = temp
    self.block = block

  def read(self):
    if self.block is not None:
      self.block()
    return self.temp


class Clock:
  def __init__(self):
    self.t = 100.0

  def __call__(self):
    return self.t


def device(temp=66.0):
  cpu = [Zone(f"cpu{i}-silver-usr", temp) for i in range(4)]
  gpu = [Zone("gpu0-usr", temp), Zone("gpu1-usr", temp)]
  cfg = ThermalConfig(cpu=cpu, gpu=gpu, memory=Zone("ddr-usr", 59.0), pmic=[Zone("pm8998_tz", 57.0)])
  return cfg, {z.name: z for z in cpu + gpu + [cfg.memory] + cfg.pmic}


class Sim:
  """hardwared\x27s 2 Hz thermal path with every zone reader stepped by hand (no threads, injected clock)."""

  def __init__(self, policy, temp=66.0):
    self.clk = Clock()
    self.cfg, self.zones = device(temp)
    self.reads = bg.ZoneThermalReads(self.cfg, clock=self.clk)
    self.age = bg.ThermalStaleness(clock=self.clk)
    self.strict = policy == "strict"
    self.silent: set[str] = set()
    self.out = []

  def step(self, dt=0.5):
    self.clk.t += dt
    for key, reader in self.reads._readers.items():
      if self.reads._names[key] not in self.silent and "*" not in self.silent:
        reader.run_once()
    temps, have = self.reads.snapshot("temps", {})
    stale = self.age.update(self.reads.age_s("temps"))
    hottest = max(max(v) if isinstance(v, list) else v for v in temps.values()) if have else 0.0
    band = ThermalStatus.overheated if hottest > OK_TOP_C else ThermalStatus.ok
    status = bg.fail_hot_thermal_status(band, stale, self.age.stale_s, hottest, WARM_C, ThermalStatus.ok,
                                        ThermalStatus.overheated, strict=self.strict)
    self.out.append({"t": self.clk.t, "temps": temps, "stale": stale, "status": status,
                     "stale_zones": self.reads.log_stale_zones()})
    return self.out[-1]

  def run(self, seconds):
    for _ in range(int(round(seconds / 0.5))):
      self.step()


AP1 = [FakeParams(CarModel=b"TESLA_AP1_MODELS"), FakeParams(CarModel=b"TESLA_AP1_MODELX")]


@pytest.mark.parametrize("params", AP1)
def test_ap1_default_policy_is_nap(params):
  assert bg.STALE_THERMAL_POLICY is None and bg.stale_thermal_policy(params) == "nap"


def test_incident_13s_gpu0_stall_cool_device_is_not_an_overheat():
  # the drive: 64-69 C everywhere, gpu0-usr read stuck 13.05 s
  sim = Sim(bg.stale_thermal_policy(AP1[0]), temp=66.0)
  sim.run(5.0)
  sim.silent = {"gpu0-usr"}
  for i in range(int(13.05 / 0.5) + 1):
    if i == 10:                       # the answering zones warm a little during the stall: 66 -> 69 C
      for name, z in sim.zones.items():
        if name != "gpu0-usr" and name.startswith(("cpu", "gpu")):
          z.temp = 69.0
    sim.step()
  sim.silent = set()
  sim.run(5.0)
  assert any(m["stale"] for m in sim.out), "a 13 s zone stall must still mark the temperatures stale (fan 100 %)"
  assert all(m["status"] == ThermalStatus.ok for m in sim.out), [m["status"] for m in sim.out]
  stale = [m for m in sim.out if m["stale"]]
  assert all(m["stale_zones"] == ["gpu0-usr"] for m in stale)
  # the zones that still answer kept publishing fresh values while gpu0 held its last real one
  late = stale[-1]["temps"]
  assert late["cpuTempC"] == [69.0] * 4 and late["gpuTempC"] == [66.0, 69.0]


def test_incident_with_the_old_strict_rule_was_an_overheat():
  # the same stall under the rule AP1 had before: overheated for ~3 s, i.e. selfdrived\x27s soft disable
  sim = Sim("strict", temp=66.0)
  sim.run(5.0)
  sim.silent = {"gpu0-usr"}
  sim.run(13.0)
  over = sum(m["status"] >= ThermalStatus.overheated for m in sim.out) * 0.5
  assert 2.0 <= over <= 3.5


def test_real_hot_reading_from_an_answering_zone_fails_hot_at_once():
  sim = Sim("nap", temp=66.0)
  sim.run(5.0)
  sim.silent = {"gpu0-usr"}
  sim.run(10.5)
  assert sim.out[-1]["stale"] and sim.out[-1]["status"] == ThermalStatus.ok
  sim.zones["cpu2-silver-usr"].temp = 92.0    # a live zone is really hot while gpu0 is stuck
  assert sim.step()["status"] >= ThermalStatus.overheated


def test_warm_held_reading_fails_hot_as_soon_as_stale():
  sim = Sim("nap", temp=90.0)
  sim.run(5.0)
  sim.silent = {"gpu0-usr"}
  for z in sim.zones.values():
    if z.name != "gpu0-usr":
      z.temp = 60.0                           # the others cool, the stuck zone held its warm 90 C
  sim.run(9.5)
  assert not sim.out[-1]["stale"] and all(m["status"] == ThermalStatus.ok for m in sim.out)
  sim.run(1.0)
  assert sim.out[-1]["stale"] and sim.out[-1]["status"] >= ThermalStatus.overheated


def first_overheated(sim, since):
  return next((m["t"] - since for m in sim.out if m["status"] >= ThermalStatus.overheated), None)


def test_one_zone_silent_for_the_fail_hot_time_fails_hot():
  sim = Sim("nap", temp=60.0)
  sim.run(5.0)
  t0 = sim.clk.t
  sim.silent = {"gpu0-usr"}
  sim.run(80.0)
  t = first_overheated(sim, t0)
  assert t is not None and bg.THERMAL_STALE_S + bg.THERMAL_FAIL_HOT_S <= t <= bg.THERMAL_STALE_S + bg.THERMAL_FAIL_HOT_S + 1.0
  assert all(m["status"] >= ThermalStatus.overheated for m in sim.out if m["t"] - t0 >= t)


def test_total_silence_fails_hot():
  sim = Sim("nap", temp=60.0)
  sim.run(5.0)
  t0 = sim.clk.t
  sim.silent = {"*"}
  sim.run(80.0)
  t = first_overheated(sim, t0)
  assert t is not None and bg.THERMAL_STALE_S + bg.THERMAL_FAIL_HOT_S <= t <= bg.THERMAL_STALE_S + bg.THERMAL_FAIL_HOT_S + 1.0
  assert sorted(sim.out[-1]["stale_zones"]) == sorted(sim.zones)


def test_strict_cars_unchanged_one_stale_zone_fails_hot_at_10_s():
  sim = Sim(bg.stale_thermal_policy(FakeParams(CarModel=b"TOYOTA_COROLLA_TSS2")), temp=60.0)
  sim.run(5.0)
  t0 = sim.clk.t
  sim.silent = {"gpu0-usr"}
  sim.run(15.0)
  t = first_overheated(sim, t0)
  assert t is not None and bg.THERMAL_STALE_S <= t <= bg.THERMAL_STALE_S + 1.0


def test_a_zone_that_never_reads_means_no_temperatures():
  sim = Sim("nap")
  sim.silent = {"gpu1-usr"}
  sim.run(3.0)
  temps, have = sim.reads.snapshot("temps", {})
  assert temps == {} and not have and sim.reads.age_s("temps") is None and not sim.reads.has_value("temps")
  sim.silent = set()
  sim.step()
  temps, have = sim.reads.snapshot("temps", {})
  assert have and temps == sim.cfg.get_msg()


def test_snapshot_matches_get_msg_layout():
  cfg, _ = device(50.0)
  clk = Clock()
  zr = bg.ZoneThermalReads(cfg, clock=clk)
  for r in zr._readers.values():
    r.run_once()
  assert zr.snapshot("temps", {}) == (cfg.get_msg(), True)
  assert zr.snapshot("other", "x") == ("x", False)


def test_real_threads_one_hung_zone_does_not_hold_the_others():
  release = threading.Event()
  cfg, zones = device(60.0)
  zones["gpu0-usr"].block = lambda: release.wait(30.0) if zones["gpu0-usr"].temp == 61.0 else None
  zr = bg.ZoneThermalReads(cfg, period_s=0.05)
  end = threading.Event()
  threads = zr.start(end)
  try:
    assert len(threads) == len(zones) == len({t.name for t in threads})
    deadline = time.monotonic() + 2.0
    while not zr.has_value("temps") and time.monotonic() < deadline:
      time.sleep(0.01)
    assert zr.has_value("temps")
    zones["gpu0-usr"].temp = 61.0             # its next read hangs
    time.sleep(0.3)
    for z in zones.values():
      if z.name != "gpu0-usr":
        z.temp = 62.0
    time.sleep(0.5)
    temps, have = zr.snapshot("temps", {})
    ages = zr.zone_ages()
    assert have and temps["cpuTempC"] == [62.0] * 4 and temps["gpuTempC"] == [60.0, 62.0]
    assert ages["gpu0-usr"] > 0.6 and all(a < 0.4 for n, a in ages.items() if n != "gpu0-usr")
    assert zr.age_s("temps") == pytest.approx(max(ages.values()), abs=0.1)
  finally:
    end.set()
    release.set()


# ---- part 2: the real hardware_thread (fake messaging, fake zones; needs msgq) ----

def test_hardwared_ap1_13s_gpu_zone_stall_stays_engageable(monkeypatch):
  pytest.importorskip("msgq")
  from openpilot.common.params import Params
  import openpilot.system.hardware.tests.test_hardwared_loop_rate as lr

  hang = lr.OneHang(hang_s=13.05)
  z = {"cpu": [lr.Zone("cpu0", 66.0), lr.Zone("cpu1", 66.0)], "gpu": [lr.Zone("gpu0-usr", 66.0, hang), lr.Zone("gpu1-usr", 66.0)],
       "memory": lr.Zone("ddr", 59.0), "pmic": [lr.Zone("pm", 57.0)]}
  params = Params()
  params.put("CarModel", "TESLA_AP1_MODELS")
  try:
    h = lr.Harness(monkeypatch, z)
    warmed = {"done": False}

    def during(h, t):
      if h.onroad_msgs() and not hang.armed and hang.started_at is None:
        hang.arm()
      if hang.started_at is not None and not warmed["done"] and time.monotonic() > hang.started_at + 5.0:
        for zone in z["cpu"]:
          zone.temp = 69.0
        warmed["done"] = True
    h.run(19.0, during=during)
    hang.release.set()
  finally:
    params.remove("CarModel")
  msgs = h.onroad_msgs()
  assert hang.started_at is not None and hang.ended_at is not None and hang.ended_at - hang.started_at >= 13.0
  s0, s1 = hang.started_at, hang.ended_at
  assert [kw["policy"] for _, name, kw in h.events if name == "hardwared stale thermal policy"] == ["nap"]
  # never an overheat: no soft disable from a stuck zone on a 66-69 C device
  assert msgs and all(m["thermalStatus"] == ThermalStatus.ok for m in msgs), [m["thermalStatus"] for m in msgs]
  stale = [m for m in msgs if s0 + 10.6 < m["t"] < s1 - 0.1]
  assert stale and all(m["fan"] == 100 for m in stale)
  # the answering zones kept publishing fresh temperatures during the stall
  assert any(m["cpuTempC"] == [69.0, 69.0] for m in msgs if s0 + 5.6 < m["t"] < s1 - 0.1)
  zs = [kw for _, name, kw in h.events if name == "hardwared thermal zones stale"]
  assert zs and zs[0]["zones"] == ["gpu0-usr"]
