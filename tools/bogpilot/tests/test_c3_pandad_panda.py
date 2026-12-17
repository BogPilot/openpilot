"""selfdrive/pandad/panda.cc on the comma 3, built on the host against freshly generated cereal headers, with a fake
comms handle in place of USB: the identity gate runs before anything is sent, refusals send nothing (so the panda
stays in SILENT), health replies must be the exact v16 / v5 sizes, no CAN FD request is ever sent, frames longer than
8 bytes are dropped, the CAN wire format matches the F4 contract, and the safety mode requests are unchanged."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PANDAD = ROOT / "openpilot/selfdrive/pandad"
CXX = shutil.which("clang++") or shutil.which("g++")
CAPNP = shutil.which("capnp")
PREFIX = next((p for p in (Path("/opt/homebrew"), Path("/usr/local"), Path("/usr"))
               if (p / "include/capnp/message.h").is_file() and (p / "include/libusb-1.0/libusb.h").is_file()), None)

pytestmark = pytest.mark.skipif(CXX is None or CAPNP is None or PREFIX is None, reason="needs clang++, capnp and libusb headers")


def _sh(cmd, cwd=None):
  p = subprocess.run(cmd, capture_output=True, text=True, timeout=900, cwd=cwd)
  assert p.returncode == 0, (cmd, p.stderr[-4000:])
  return p.stdout


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
  work = tmp_path_factory.mktemp("pandad")
  gen = work / "gen/openpilot/cereal/gen/cpp"
  gen.mkdir(parents=True)
  car = ROOT / "opendbc_repo/opendbc/car"
  cereal = ROOT / "openpilot/cereal"
  _sh([CAPNP, "compile", f"-I{PREFIX / 'include'}", f"--import-path={cereal}", f"--import-path={car}",
       f"--src-prefix={cereal}", f"--src-prefix={car}", f"-oc++:{gen}",
       str(cereal / "log.capnp"), str(cereal / "deprecated.capnp"), str(cereal / "custom.capnp"), str(car / "car.capnp")])
  incs = [HERE / "c3_pandad_stub", work / "gen", gen, ROOT / "openpilot", ROOT, ROOT / "opendbc_repo", PREFIX / "include"]
  flags = ["-std=c++20", "-w", *[f"-I{i}" for i in incs]]
  objs = []
  for src in [*sorted(gen.glob("*.c++")), PANDAD / "panda.cc", PANDAD / "panda_comms_usb.cc", HERE / "c3_pandad_panda_test.cc"]:
    obj = work / (src.name + ".o")
    _sh([CXX, *flags, "-x", "c++", "-c", str(src), "-o", str(obj)])
    objs.append(str(obj))
  out = work / "panda_test"
  _sh([CXX, *objs, f"-L{PREFIX / 'lib'}", "-lcapnp", "-lkj", "-lusb-1.0", "-o", str(out)])
  return out


def run(exe, *args):
  out = subprocess.run([str(exe), *map(str, args)], capture_output=True, text=True, timeout=30, check=True).stdout
  res = {}
  for line in out.splitlines():
    k, v = line.split("=", 1)
    res.setdefault(k, []).append(v)
  return {k: (v[0] if len(v) == 1 else v) for k, v in res.items()}


def calls(r):
  return [c for c in r["calls"].split(",") if c]


GOOD = (0xDDCC, 1, 6, 3, 16, 4, 5)


def test_accepts_the_comma3_internal_panda(exe):
  r = run(exe, "gate", *GOOD)
  assert r["result"] == "ok" and r["hw_type"] == "6"
  # identity reads first, then the comms reset; no safety mode, no CAN
  assert calls(r) == ["rc1", "rdd", "wc0"]


REFUSALS = {
  "bootstub pid": (0xDDEE, 1, 6, 3, 16, 4, 5),
  "other pid": (0x1234, 1, 6, 3, 16, 4, 5),
  "hw unknown 0": (0xDDCC, 1, 0, 3, 16, 4, 5),
  "hw red panda 7": (0xDDCC, 1, 7, 3, 16, 4, 5),
  "hw red panda v2 8": (0xDDCC, 1, 8, 3, 16, 4, 5),
  "hw tres 9": (0xDDCC, 1, 9, 3, 16, 4, 5),
  "hw cuatro 10": (0xDDCC, 1, 10, 3, 16, 4, 5),
  "hw white 1": (0xDDCC, 1, 1, 3, 16, 4, 5),
  "hw black 3": (0xDDCC, 1, 3, 3, 16, 4, 5),
  "hw uno 5": (0xDDCC, 1, 5, 3, 16, 4, 5),
  "hw 255": (0xDDCC, 1, 255, 3, 16, 4, 5),
  "hw read error": (0xDDCC, -1, 6, 3, 16, 4, 5),
  "hw empty": (0xDDCC, 0, 6, 3, 16, 4, 5),
  "hw two bytes": (0xDDCC, 2, 6, 3, 16, 4, 5),
  "versions read error": (0xDDCC, 1, 6, -1),
  "versions empty": (0xDDCC, 1, 6, 0),
  "versions short": (0xDDCC, 1, 6, 2, 16, 4),
  "versions h7 layout": (0xDDCC, 1, 6, 8, 17, 0, 0, 0),
  "health 17": (0xDDCC, 1, 6, 3, 17, 4, 5),
  "can packet 5": (0xDDCC, 1, 6, 3, 16, 5, 5),
  "can health 4": (0xDDCC, 1, 6, 3, 16, 4, 4),
  "all zero": (0xDDCC, 1, 6, 3, 0, 0, 0),
}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_refusal_sends_nothing(exe, case):
  r = run(exe, "gate", *REFUSALS[case])
  assert r["result"] == "refused", case
  assert r["what"].startswith("panda refused: ")
  # only the two identity reads: no write at all (no 0xdc safety mode, no 0xc0, no heartbeat) and no bulk transfer
  assert all(c[0] == "r" for c in calls(r)), calls(r)
  assert set(calls(r)) <= {"rc1", "rdd"}


@pytest.mark.parametrize("n, ok", [(58, True), (57, False), (0, False), (-1, False)])
def test_health_reply_must_be_58_bytes(exe, n, ok):
  r = run(exe, "health", n)
  assert r["wlen"] == "58"
  assert r["has"] == ("1" if ok else "0")
  if ok:  # whole struct copied: byte k holds k+1
    assert r["uptime"] == str(0x04030201) and r["safety_mode"] == str(37) and r["safety_param"] == str(0x2726)
    assert r["som_reset"] == str(58)


@pytest.mark.parametrize("n, ok", [(64, True), (63, False), (58, False), (0, False), (-1, False)])
def test_can_health_reply_must_be_64_bytes(exe, n, ok):
  r = run(exe, "can_health", n)
  assert r["wlen"] == "64"
  assert r["has"] == ("1" if ok else "0")
  if ok:
    assert r["bus_off"] == "1" and r["can_core_reset_cnt"] == str(0x403F3E3D)
  assert calls(r)[0] == "rc2"


def test_ep0_control_reads_fit_full_speed_packet_without_zlp_hang(exe):
  r = run(exe, "ep0_audit")
  assert r["ok"] == "1"
  reads = r["read"] if isinstance(r["read"], list) else [r["read"]]
  by_req = {}
  for entry in reads:
    req, wlen = entry.split(":")
    wlen_i = int(wlen)
    assert wlen_i <= 64, f"EP0 control_read 0x{req} requests wLength={wlen_i} > 64"
    by_req[req] = wlen_i
  assert by_req["d2"] == 58
  assert by_req["c2"] == 64
  assert by_req["d3"] == 64 and by_req["d4"] == 64


def test_ep0_zlp_guard_catches_overread(exe):
  proc = subprocess.run([str(exe), "ep0_zlp_selftest"], capture_output=True, text=True)
  assert proc.returncode == 2
  assert "EP0 ZLP deadlock" in proc.stderr


def test_no_can_fd_request_is_ever_sent(exe):
  r = run(exe, "canfd")
  sent = calls(r)
  assert not {"we8", "wf9", "wfc"} & set(sent)
  assert sent == ["wde"]  # the classic bitrate request still goes out


def test_serial_log_uses_the_f4_request(exe):
  assert calls(run(exe, "serial"))[0] == "re0"


def test_safety_and_heartbeat_requests_unchanged(exe):
  r = run(exe, "safety")
  assert r["call"] == ["wdc:10:32", "wdc:19:0", "wf3:1:0"]  # tesla 10 + param, no_output 19, heartbeat engaged


def _frames(hexbytes):
  b = bytes.fromhex(hexbytes)
  dlc_to_len = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]
  out, pos = [], 0
  while pos < len(b):
    dlc, bus, fd = b[pos] >> 4, (b[pos] >> 1) & 7, b[pos] & 1
    word = int.from_bytes(b[pos + 1:pos + 5], "little")
    n = dlc_to_len[dlc]
    frame = b[pos:pos + 6 + n]
    x = 0
    for ch in frame:
      x ^= ch
    out.append(dict(dlc=dlc, bus=bus, fd=fd, addr=word >> 3, ext=(word >> 2) & 1, returned=(word >> 1) & 1,
                    rejected=word & 1, xor=x, data=frame[6:]))
    pos += 6 + n
  return out


def test_can_pack_matches_the_f4_wire_format(exe):
  r = run(exe, "pack")
  frames = _frames(r["bytes"])
  lens = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 64, 8]
  kept = [i for i, n in enumerate(lens) if n <= 8]  # 12- and 64-byte frames dropped
  assert len(frames) == len(kept)
  for f, i in zip(frames, kept):
    assert f["fd"] == 0 and f["returned"] == 0 and f["rejected"] == 0
    assert f["dlc"] == lens[i] and len(f["data"]) == lens[i]
    assert f["bus"] == i % 3
    assert f["addr"] == (0x1FFFFFFF if i == len(lens) - 1 else 0x100 + i)
    assert f["ext"] == (1 if f["addr"] >= 0x800 else 0)
    assert f["xor"] == 0  # byte 5 makes the frame XOR to zero
    assert f["data"] == bytes((i * 17 + j) & 0xFF for j in range(lens[i]))
  assert r["unpack_ok"] == "1" and r["left"] == "0"
  assert len(r["frame"]) == len(kept)
  assert "b03" in calls(r) or calls(r) == []  # pack alone does not write; nothing else is sent
