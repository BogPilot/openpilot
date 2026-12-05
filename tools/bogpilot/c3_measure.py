#!/usr/bin/env python3
"""comma 3 beta-test measurement: read-only facts and a short sample of the running stack, for the tester to send back.

Run on the comma 3 over SSH, with openpilot running:
  python3 /data/openpilot/tools/bogpilot/c3_measure.py --seconds 120
For the boot time, start it as soon as SSH is up after a power-on, with --wait-ui 300.

It reads files under /sys, /proc, /VERSION and /data/log, runs `abctl --boot_slot` and `dmesg` without sudo, and
listens to openpilot messages (deviceState, uiDebug, modelV2, camera states). It writes nothing but its own report
(JSON and text) in --out. It reads no parameters, no VIN, no GPS and no logs of drives. Times are US Eastern (ET),
temperatures are in degrees Fahrenheit.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

GPU_THROTTLE_F = 203.0  # stock comma 3 (AGNOS 12.8) GPU throttle point noted for the beta test
SERVICES = ("deviceState", "uiDebug", "modelV2", "narrowRoadCameraState", "wideRoadCameraState", "cabinCameraState")


# ---------- pure helpers (host-tested) ----------

def c_to_f(c: float) -> float:
  return round(c * 9.0 / 5.0 + 32.0, 1)


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
  d = dt.date(year, month, 1)
  first = d + dt.timedelta(days=(6 - d.weekday()) % 7)
  return first + dt.timedelta(weeks=n - 1)


def eastern(utc: dt.datetime) -> tuple[dt.datetime, str]:
  """US Eastern time for a UTC time. Uses zoneinfo when present, else the US rule (DST from the second Sunday in March
  02:00 local to the first Sunday in November 02:00 local)."""
  utc = utc.replace(tzinfo=dt.timezone.utc) if utc.tzinfo is None else utc.astimezone(dt.timezone.utc)
  try:
    from zoneinfo import ZoneInfo  # Python 3.9+
    local = utc.astimezone(ZoneInfo("America/New_York"))
    return local, local.tzname() or "ET"
  except Exception:
    pass
  y = utc.year
  dst_start = dt.datetime.combine(_nth_sunday(y, 3, 2), dt.time(7, 0), dt.timezone.utc)   # 02:00 EST
  dst_end = dt.datetime.combine(_nth_sunday(y, 11, 1), dt.time(6, 0), dt.timezone.utc)    # 02:00 EDT
  if dst_start <= utc < dst_end:
    return utc.astimezone(dt.timezone(dt.timedelta(hours=-4))), "EDT"
  return utc.astimezone(dt.timezone(dt.timedelta(hours=-5))), "EST"


def et_stamp(utc: dt.datetime) -> str:
  local, name = eastern(utc)
  return local.strftime("%Y-%m-%d %H:%M:%S ") + name


def clean_model(raw: bytes) -> str:
  return raw.replace(b"\x00", b"").decode(errors="replace").strip()


def parse_meminfo(text: str) -> dict:
  out = {}
  for line in text.splitlines():
    m = re.match(r"^(MemTotal|MemAvailable|MemFree|SwapTotal|SwapFree):\s+(\d+) kB", line)
    if m:
      out[m.group(1)] = int(m.group(2))
  if "MemTotal" in out and "MemAvailable" in out and out["MemTotal"]:
    out["available_percent"] = round(100.0 * out["MemAvailable"] / out["MemTotal"], 1)
  return out


def nvme_mounts(mounts_text: str) -> list[str]:
  return [" ".join(line.split()[:3]) for line in mounts_text.splitlines() if line.startswith("/dev/nvme")]


def smmu_faults(dmesg_text: str) -> int:
  return sum(1 for line in dmesg_text.splitlines() if "arm-smmu" in line and re.search(r"fault|Unhandled", line, re.I))


def percentile(values: list[float], p: float) -> float | None:
  if not values:
    return None
  s = sorted(values)
  k = max(0, min(len(s) - 1, int(round(p / 100.0 * (len(s) - 1)))))
  return round(s[k], 2)


def rate(count: int, seconds: float) -> float | None:
  return round(count / seconds, 2) if seconds > 0 else None


def summarize(samples: dict, seconds: float) -> dict:
  """samples: service -> list of dicts with the fields below (as read from the messages)."""
  out: dict = {"window_s": round(seconds, 1)}
  ui = samples.get("uiDebug", [])
  ft = [s["frameTimeMillis"] for s in ui]
  out["ui"] = {"fps": rate(len(ui), seconds), "frame_time_ms_p50": percentile(ft, 50), "frame_time_ms_p95": percentile(ft, 95),
               "frame_time_ms_max": round(max(ft), 2) if ft else None}
  mv = samples.get("modelV2", [])
  out["model"] = {"rate_hz": rate(len(mv), seconds),
                  "frame_drop_perc_max": round(max(s["frameDropPerc"] for s in mv), 2) if mv else None,
                  "execution_time_ms_p50": percentile([s["modelExecutionTime"] * 1000 for s in mv], 50),
                  "execution_time_ms_p95": percentile([s["modelExecutionTime"] * 1000 for s in mv], 95)}
  cams = {}
  for svc in ("narrowRoadCameraState", "wideRoadCameraState", "cabinCameraState"):
    ss = samples.get(svc, [])
    if len(ss) >= 2 and ss[-1]["t"] > ss[0]["t"]:
      cams[svc] = round((ss[-1]["frameId"] - ss[0]["frameId"]) / (ss[-1]["t"] - ss[0]["t"]), 2)
    else:
      cams[svc] = None
  out["camera_fps"] = cams
  ds = samples.get("deviceState", [])
  cpu = [t for s in ds for t in s.get("cpuTempC", [])]
  gpu = [t for s in ds for t in s.get("gpuTempC", [])]
  zones: dict = {}
  for s in ds:
    for name, temp in s.get("thermalZones", []):
      zones[name] = max(zones.get(name, -1e9), temp)
  gpu_max_f = c_to_f(max(gpu)) if gpu else None
  out["thermal_f"] = {"cpu_max": c_to_f(max(cpu)) if cpu else None, "gpu_max": gpu_max_f,
                      "zones_max": {k: c_to_f(v) for k, v in sorted(zones.items())},
                      "gpu_at_or_over_throttle": (gpu_max_f is not None and gpu_max_f >= GPU_THROTTLE_F)}
  mem = [s["memoryUsagePercent"] for s in ds if "memoryUsagePercent" in s]
  out["memory_usage_percent_max"] = max(mem) if mem else None
  out["onroad_seen"] = any(s.get("started") for s in ds)
  return out


# ---------- device reads (read-only) ----------

def _read(path: str, binary: bool = False):
  try:
    return Path(path).read_bytes() if binary else Path(path).read_text(errors="replace")
  except OSError as e:
    return None if binary else f"unreadable: {e.strerror}"


def _cmd(args: list[str]) -> str:
  try:
    r = subprocess.run(args, capture_output=True, text=True, timeout=10, check=False)
    return (r.stdout or r.stderr).strip() or f"exit {r.returncode}"
  except (OSError, subprocess.TimeoutExpired) as e:
    return f"not run: {e}"


def system_facts() -> dict:
  raw = _read("/sys/firmware/devicetree/base/model", binary=True)
  dmesg = _cmd(["dmesg"])
  uptime = _read("/proc/uptime")
  logs = sorted(p.name for p in Path("/data/log").glob("agnos_c3*")) if Path("/data/log").is_dir() else []
  return {
    "model": clean_model(raw) if raw is not None else "unreadable",
    "agnos_version": _read("/VERSION").strip(),
    "kernel": os.uname().version,
    "boot_slot": _cmd(["abctl", "--boot_slot"]),
    "uptime_s": float(uptime.split()[0]) if uptime and uptime[0].isdigit() else None,
    "memory_kb": parse_meminfo(_read("/proc/meminfo")),
    "nvme_mounts": nvme_mounts(_read("/proc/mounts")),
    "arm_smmu_faults": smmu_faults(dmesg) if not dmesg.startswith("not run") else dmesg,
    "agnos_c3_logs": logs,
  }


def _sample(m, svc: str, t: float) -> dict:
  """The fields this report uses from one message of `svc` (m is the message's struct, e.g. sm['uiDebug'])."""
  if svc == "uiDebug":
    return {"frameTimeMillis": m.frameTimeMillis}
  if svc == "modelV2":
    return {"frameDropPerc": m.frameDropPerc, "modelExecutionTime": m.modelExecutionTime}
  if svc == "deviceState":
    return {"cpuTempC": list(m.cpuTempC), "gpuTempC": list(m.gpuTempC), "memoryUsagePercent": m.memoryUsagePercent,
            "thermalZones": [(z.name, z.temp) for z in m.thermalZones], "started": m.started}
  return {"frameId": m.frameId, "t": t}


def sample_stack(seconds: float, wait_ui: float, sm=None, clock=time.monotonic) -> tuple[dict, float, float | None]:
  """Collect samples for `seconds`. With wait_ui > 0, first wait up to wait_ui s for the first uiDebug message and
  return the uptime at that moment (boot to UI drawing)."""
  if sm is None:
    from openpilot.cereal import messaging
    sm = messaging.SubMaster(list(SERVICES))
  boot_to_ui = None
  if wait_ui > 0:
    end = clock() + wait_ui
    while clock() < end:
      sm.update(100)
      if sm.updated["uiDebug"]:
        up = _read("/proc/uptime")
        boot_to_ui = float(up.split()[0]) if up and up[0].isdigit() else None
        break
  samples: dict = {s: [] for s in SERVICES}
  start = clock()
  while clock() - start < seconds:
    sm.update(100)
    now = clock()
    for svc in SERVICES:
      if sm.updated[svc]:
        samples[svc].append(_sample(sm[svc], svc, now))
  return samples, clock() - start, boot_to_ui


def report_text(r: dict) -> str:
  s = r["stack"] or {}
  lines = [f"comma 3 measurement, {r['time_et']}", f"model: {r['system']['model']}  AGNOS: {r['system']['agnos_version']}",
           f"kernel: {r['system']['kernel']}", f"boot slot: {r['system']['boot_slot']}",
           f"NVMe mounted: {', '.join(r['system']['nvme_mounts']) or 'no'}", f"arm-smmu faults: {r['system']['arm_smmu_faults']}",
           f"memory available: {r['system']['memory_kb'].get('available_percent')} %"]
  if r.get("boot_to_ui_s") is not None:
    lines.append(f"boot to UI: {r['boot_to_ui_s']} s after kernel start")
  if s:
    lines += [f"UI: {s['ui']['fps']} FPS, frame time p50 {s['ui']['frame_time_ms_p50']} ms, p95 {s['ui']['frame_time_ms_p95']} ms",
              f"model: {s['model']['rate_hz']} Hz, frame drop max {s['model']['frame_drop_perc_max']} %, exec p50 "
              f"{s['model']['execution_time_ms_p50']} ms",
              f"cameras (fps): {s['camera_fps']}",
              f"CPU max {s['thermal_f']['cpu_max']} F, GPU max {s['thermal_f']['gpu_max']} F"
              + ("  (at or over the 203 F throttle point)" if s['thermal_f']['gpu_at_or_over_throttle'] else ""),
              f"memory usage max {s['memory_usage_percent_max']} %, onroad seen: {s['onroad_seen']}"]
  return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("--seconds", type=float, default=60.0, help="how long to sample the running stack")
  ap.add_argument("--wait-ui", type=float, default=0.0, help="first wait this long for the UI (boot time)")
  ap.add_argument("--no-stack", action="store_true", help="only the system facts, no message sampling")
  ap.add_argument("--out", type=Path, default=Path("/data/log"))
  args = ap.parse_args(argv)
  now = dt.datetime.now(dt.timezone.utc)
  r: dict = {"time_et": et_stamp(now), "system": system_facts(), "stack": None, "boot_to_ui_s": None}
  if not args.no_stack:
    try:
      samples, window, boot_to_ui = sample_stack(args.seconds, args.wait_ui)
      r["stack"] = summarize(samples, window)
      r["boot_to_ui_s"] = boot_to_ui
    except Exception as e:  # report what we have rather than nothing
      r["stack_error"] = repr(e)
  local, _ = eastern(now)
  base = args.out / f"c3_measure_{local.strftime('%Y%m%d_%H%M%S')}_ET"
  args.out.mkdir(parents=True, exist_ok=True)
  base.with_suffix(".json").write_text(json.dumps(r, indent=2, sort_keys=True))
  base.with_suffix(".txt").write_text(report_text(r))
  sys.stdout.write(report_text(r))
  print(f"written: {base}.json and {base}.txt")
  return 0


if __name__ == "__main__":
  sys.exit(main())
