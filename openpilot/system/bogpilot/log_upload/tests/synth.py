"""Test-only synthetic rlogs. SYNTHETIC VIN / dongle only; never a real identifier."""
from __future__ import annotations

import os
from pathlib import Path

SYN_VIN = "1BP" + "SYNTH" + "0" * 8 + "1"   # obviously synthetic, matches the VIN pattern (joined at runtime)
SYN_LAT = "12." + "3456789"            # synthetic coordinates (joined at runtime)
SYN_LON = "-98." + "7654321"
SYN_ERRLOG_TS = "-".join(["2000", "01", "01"]) + "--" + "-".join(["00", "00", "00"])   # synthetic error-log stamp
SYN_CRASH_TS = "-".join(["2000", "01", "01"]) + "--" + "-".join(["00", "00", "01"])
SYN_DONGLE = "".join("%x" % i for i in range(16))   # synthetic 16-hex id (joined at runtime)


def build_rlog(n_can: int = 200, vin: str = SYN_VIN, dongle: str = SYN_DONGLE) -> bytes:
  from openpilot.cereal import log
  evs = []
  e = log.Event.new_message(logMonoTime=1)
  init = e.init("initData")
  init.dongleId = dongle
  init.version = "0.11.2"
  p = init.init("params").init("entries", 2)
  p[0].key, p[0].value = "DongleId", dongle.encode()
  p[1].key, p[1].value = "IsMetric", b"0"
  evs.append(e)
  e = log.Event.new_message(logMonoTime=2)
  cp = e.init("carParams")
  cp.carVin = vin
  cp.carFingerprint = "TESLA_PREAP_MODELS"
  evs.append(e)
  e = log.Event.new_message(logMonoTime=3)
  g = e.init("gpsLocationExternal")
  g.latitude, g.longitude = float(SYN_LAT), float(SYN_LON)
  evs.append(e)
  e = log.Event.new_message(logMonoTime=4)
  e.logMessage = f'{{"msg": "fingerprinted car vin {vin}"}}'
  evs.append(e)
  import random
  rnd = random.Random(7)
  for i in range(n_can):
    e = log.Event.new_message(logMonoTime=10 + i)
    c = e.init("can", 2)
    c[0].address, c[0].dat, c[0].src = 0x101, bytes(rnd.getrandbits(8) for _ in range(8)), 0
    c[1].address, c[1].dat, c[1].src = 0x508, (b"\x00" + vin[:7].encode()), 0   # VIN page: must be removed
    evs.append(e)
  return b"".join(x.to_bytes() for x in evs)


def write_segment(root: Path, route: str, seg: int, n_can: int = 200, mtime: float | None = None, lock: bool = False) -> Path:
  import zstandard as zstd
  d = root / f"{route}--{seg}"
  d.mkdir(parents=True, exist_ok=True)
  f = d / "rlog.zst"
  f.write_bytes(zstd.ZstdCompressor(level=3).compress(build_rlog(n_can)))
  if mtime is not None:
    os.utime(f, (mtime, mtime))
  if lock:
    (d / "rlog.lock").write_bytes(b"")
  return d
