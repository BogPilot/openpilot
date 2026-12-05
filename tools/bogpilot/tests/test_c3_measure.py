"""Tests for the comma 3 beta-test measurement script: pure helpers, sampling with a fake message source, report files."""
import datetime as dt
import json
from types import SimpleNamespace as NS

from tools.bogpilot import c3_measure as m


def test_fahrenheit():
  assert m.c_to_f(0) == 32.0 and m.c_to_f(100) == 212.0 and m.c_to_f(95) == 203.0


def test_eastern_time_both_ways(monkeypatch):
  winter = dt.datetime(2026, 12, 5, 13, 16, tzinfo=dt.timezone.utc)
  summer = dt.datetime(2026, 7, 4, 16, 0, tzinfo=dt.timezone.utc)
  assert m.et_stamp(winter) == "2026-12-05 08:16:00 EST"
  assert m.et_stamp(summer) == "2026-07-04 12:00:00 EDT"
  # the fallback rule (no zoneinfo data) gives the same answers, including the switch days
  import builtins
  real_import = builtins.__import__

  def no_zoneinfo(name, *a, **k):
    if name == "zoneinfo":
      raise ImportError
    return real_import(name, *a, **k)
  monkeypatch.setattr(builtins, "__import__", no_zoneinfo)
  assert m.et_stamp(winter) == "2026-12-05 08:16:00 EST"
  assert m.et_stamp(summer) == "2026-07-04 12:00:00 EDT"
  assert m.et_stamp(dt.datetime(2026, 3, 8, 6, 59, tzinfo=dt.timezone.utc)).endswith("01:59:00 EST")
  assert m.et_stamp(dt.datetime(2026, 3, 8, 7, 0, tzinfo=dt.timezone.utc)).endswith("03:00:00 EDT")
  assert m.et_stamp(dt.datetime(2026, 11, 1, 5, 59, tzinfo=dt.timezone.utc)).endswith("01:59:00 EDT")
  assert m.et_stamp(dt.datetime(2026, 11, 1, 6, 0, tzinfo=dt.timezone.utc)).endswith("01:00:00 EST")


def test_parsers():
  assert m.clean_model(b"comma tici\x00") == "comma tici"
  mem = m.parse_meminfo("MemTotal:  3800000 kB\nMemFree:  100000 kB\nMemAvailable:  1900000 kB\n")
  assert mem["available_percent"] == 50.0
  mounts = "/dev/nvme0n1p1 /data/media ext4 rw 0 0\n/dev/sda8 /data ext4 rw 0 0\n"
  assert m.nvme_mounts(mounts) == ["/dev/nvme0n1p1 /data/media ext4"]
  dmesg = "[1.0] arm-smmu 5040000.smmu: Unhandled context fault\n[2.0] arm-smmu probe ok\n[3.0] other fault\n"
  assert m.smmu_faults(dmesg) == 1
  assert m.percentile([], 50) is None and m.percentile([1, 2, 3, 4, 100], 50) == 3


class FakeSM:
  """Delivers one round of messages per update() call; the clock moves 0.05 s per update."""

  def __init__(self, clock, ui_after=0):
    self.clock, self.n, self.ui_after = clock, 0, ui_after
    self.updated = {s: False for s in m.SERVICES}
    self.msgs = {}

  def update(self, timeout_ms):
    self.clock[0] += 0.05
    self.n += 1
    for s in m.SERVICES:
      self.updated[s] = False
    if self.n > self.ui_after:
      self.updated["uiDebug"] = True
      self.msgs["uiDebug"] = NS(frameTimeMillis=40.0 + (self.n % 3))
    if self.n % 2 == 0:
      self.updated["modelV2"] = True
      self.msgs["modelV2"] = NS(frameDropPerc=1.5, modelExecutionTime=0.030)
      self.updated["narrowRoadCameraState"] = True
      self.msgs["narrowRoadCameraState"] = NS(frameId=self.n // 2)
    if self.n % 10 == 0:
      self.updated["deviceState"] = True
      self.msgs["deviceState"] = NS(cpuTempC=[60.0, 62.0], gpuTempC=[95.5], memoryUsagePercent=55, started=True,
                                    thermalZones=[NS(name="gpu0", temp=95.5)])

  def __getitem__(self, svc):
    return self.msgs[svc]


def test_sampling_and_summary(monkeypatch):
  clock = [1000.0]
  sm = FakeSM(clock, ui_after=20)
  monkeypatch.setattr(m, "_read", lambda p, binary=False: "123.45 99.0" if p == "/proc/uptime" else "")
  samples, window, boot_to_ui = m.sample_stack(10.0, 30.0, sm=sm, clock=lambda: clock[0])
  assert boot_to_ui == 123.45
  s = m.summarize(samples, window)
  assert 19 <= s["ui"]["fps"] <= 21                   # one uiDebug per 0.05 s
  assert 9 <= s["model"]["rate_hz"] <= 11
  assert s["model"]["execution_time_ms_p50"] == 30.0 and s["model"]["frame_drop_perc_max"] == 1.5
  assert 9 <= s["camera_fps"]["narrowRoadCameraState"] <= 11
  assert s["camera_fps"]["cabinCameraState"] is None
  assert s["thermal_f"]["gpu_max"] == 203.9 and s["thermal_f"]["gpu_at_or_over_throttle"] is True
  assert s["thermal_f"]["cpu_max"] == 143.6 and s["thermal_f"]["zones_max"] == {"gpu0": 203.9}
  assert s["memory_usage_percent_max"] == 55 and s["onroad_seen"] is True


def test_no_ui_within_wait_gives_no_boot_time(monkeypatch):
  clock = [0.0]
  sm = FakeSM(clock, ui_after=10 ** 9)
  _, _, boot_to_ui = m.sample_stack(1.0, 2.0, sm=sm, clock=lambda: clock[0])
  assert boot_to_ui is None


def test_main_writes_only_its_report(tmp_path, monkeypatch):
  facts = {"model": "comma tici", "agnos_version": "18.4", "kernel": "#1 SMP", "boot_slot": "_a", "uptime_s": 50.0,
           "memory_kb": {"available_percent": 40.0}, "nvme_mounts": [], "arm_smmu_faults": 0, "agnos_c3_logs": []}
  monkeypatch.setattr(m, "system_facts", lambda: facts)
  out = tmp_path / "out"
  assert m.main(["--no-stack", "--out", str(out)]) == 0
  files = sorted(p.name for p in out.iterdir())
  assert len(files) == 2 and files[0].endswith("_ET.json") and files[1].endswith("_ET.txt")
  data = json.loads((out / files[0]).read_text())
  assert data["system"] == facts and data["stack"] is None
  assert data["time_et"].endswith(("EST", "EDT"))
  assert "model: comma tici" in (out / files[1]).read_text()


def test_stack_failure_is_reported_not_fatal(tmp_path, monkeypatch):
  monkeypatch.setattr(m, "system_facts", lambda: {"model": "x", "agnos_version": "", "kernel": "", "boot_slot": "",
                                                   "uptime_s": None, "memory_kb": {}, "nvme_mounts": [],
                                                   "arm_smmu_faults": 0, "agnos_c3_logs": []})

  def boom(*a, **k):
    raise RuntimeError("no messaging here")
  monkeypatch.setattr(m, "sample_stack", boom)
  assert m.main(["--seconds", "1", "--out", str(tmp_path)]) == 0
  data = json.loads(next(tmp_path.glob("*.json")).read_text())
  assert "no messaging here" in data["stack_error"]


def test_system_facts_runs_read_only_on_any_host():
  f = m.system_facts()
  assert set(f) == {"model", "agnos_version", "kernel", "boot_slot", "uptime_s", "memory_kb", "nvme_mounts",
                    "arm_smmu_faults", "agnos_c3_logs"}
