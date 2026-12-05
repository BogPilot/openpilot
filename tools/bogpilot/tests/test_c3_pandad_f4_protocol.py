"""selfdrive/pandad/panda_f4.h: the comma 3 internal panda (F4) protocol constants, the v16 health / v5 CAN health
structs and the fail-closed identity gate. Values agreed with the firmware side: versions [16, 4, 5], health 58 bytes,
CAN health 64 bytes, board type dos = 6; the firmware's own test pins the same numbers."""
import hashlib
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
HDR = ROOT / "openpilot/selfdrive/pandad/panda_f4.h"
CXX = shutil.which("clang++") or shutil.which("g++")

# sha256 of release-tici@551d0884 panda/board/health.h from "#define HEALTH_PACKET_VERSION 16" to "} can_health_t;"
RT_STRUCTS_SHA256 = "3840bdb920a2b878bd5e5a432ac0d85fd52aee2ade17037d090b413606e68dc8"
# release-tici@551d0884 panda/python/__init__.py HEALTH_STRUCT / CAN_HEALTH_STRUCT (an independent second source)
RT_HEALTH_FMT = "<IIIIIIIIBBBBBHBBBHfBBHBHHB"
RT_CAN_HEALTH_FMT = "<BIBBBBBBBBIIIIIIIHHBBBIIII"
HEALTH_FIELDS = ["uptime_pkt", "voltage_pkt", "current_pkt", "safety_tx_blocked_pkt", "safety_rx_invalid_pkt",
                 "tx_buffer_overflow_pkt", "rx_buffer_overflow_pkt", "faults_pkt", "ignition_line_pkt", "ignition_can_pkt",
                 "controls_allowed_pkt", "car_harness_status_pkt", "safety_mode_pkt", "safety_param_pkt", "fault_status_pkt",
                 "power_save_enabled_pkt", "heartbeat_lost_pkt", "alternative_experience_pkt", "interrupt_load_pkt", "fan_power",
                 "safety_rx_checks_invalid_pkt", "spi_error_count_pkt", "fan_stall_count", "sbu1_voltage_mV", "sbu2_voltage_mV",
                 "som_reset_triggered"]
CAN_HEALTH_FIELDS = ["bus_off", "bus_off_cnt", "error_warning", "error_passive", "last_error", "last_stored_error",
                     "last_data_error", "last_data_stored_error", "receive_error_cnt", "transmit_error_cnt", "total_error_cnt",
                     "total_tx_lost_cnt", "total_rx_lost_cnt", "total_tx_cnt", "total_rx_cnt", "total_fwd_cnt",
                     "total_tx_checksum_error_cnt", "can_speed", "can_data_speed", "canfd_enabled", "brs_enabled", "canfd_non_iso",
                     "irq0_call_rate", "irq1_call_rate", "irq2_call_rate", "can_core_reset_cnt"]

NONE, NOT_APPLICATION, HW_TYPE_UNREADABLE, NOT_F4, HW_TYPE, VERSIONS_UNREADABLE, VERSIONS = range(7)


def _defines():
  return dict(re.findall(r"^#define (\w+) (0x[0-9a-fA-F]+|\d+)U?\b", HDR.read_text(), re.M))


def _offsets(fmt):
  out, pos = [], 0
  for ch in fmt[1:]:
    out.append(pos)
    pos += struct.calcsize("<" + ch)
  return out, pos


def _compile(out, src, *incs):
  cmd = [CXX, "-std=c++17", "-Wall", "-Werror", *[f"-I{i}" for i in incs], str(src), "-o", str(out)]
  p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
  assert p.returncode == 0, p.stderr
  return out


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
  if CXX is None:
    pytest.skip("no host C++ compiler")
  return _compile(tmp_path_factory.mktemp("f4") / "f4", HERE / "c3_panda_f4_test.cc", ROOT / "openpilot")


def _run(exe, *args):
  return subprocess.run([str(exe), *map(str, args)], capture_output=True, text=True, timeout=30, check=True).stdout


@pytest.fixture(scope="module")
def layout(exe):
  return dict(l.split("=", 1) for l in _run(exe, "sizes").splitlines())


def test_agreed_constants():
  d = _defines()
  assert int(d["HEALTH_PACKET_VERSION"]) == 16  # not 17
  assert int(d["CAN_PACKET_VERSION"]) == 4  # integer on F4, no H7 hash
  assert int(d["CAN_HEALTH_PACKET_VERSION"]) == 5
  assert int(d["HW_TYPE_DOS"]) == 6
  assert int(d["HEALTH_PACKET_SIZE"]) == 58 and int(d["CAN_HEALTH_PACKET_SIZE"]) == 64
  assert int(d["F4_VERSIONS_SIZE"]) == 3 and int(d["F4_CAN_DATA_LEN_MAX"]) == 8
  assert int(d["PANDA_USB_VID"], 16) == 0x3801
  assert int(d["PANDA_USB_PID_APP"], 16) == 0xDDCC and int(d["PANDA_USB_PID_BOOTSTUB"], 16) == 0xDDEE
  assert "CAN_PACKET_VERSION_HASH" not in HDR.read_text()


def test_structs_are_release_tici_byte_for_byte():
  src = HDR.read_text()
  s, e = src.index("#define HEALTH_PACKET_VERSION 16"), src.index("} can_health_t;") + len("} can_health_t;")
  assert hashlib.sha256(src[s:e].encode()).hexdigest() == RT_STRUCTS_SHA256


def test_compiled_sizes_and_versions(layout):
  assert (layout["sizeof.health"], layout["sizeof.can_health"]) == ("58", "64")
  assert [layout[k] for k in ("HEALTH_PACKET_VERSION", "CAN_PACKET_VERSION", "CAN_HEALTH_PACKET_VERSION", "HW_TYPE_DOS")] == ["16", "4", "5", "6"]


def test_layout_matches_release_tici_python_structs(layout):
  for fmt, fields, prefix, size in ((RT_HEALTH_FMT, HEALTH_FIELDS, "health", 58), (RT_CAN_HEALTH_FMT, CAN_HEALTH_FIELDS, "can_health", 64)):
    offs, total = _offsets(fmt)
    assert total == size == struct.calcsize(fmt) and len(offs) == len(fields) == 26
    assert [int(layout[f"{prefix}.{f}"]) for f in fields] == offs


def _firmware_board():
  # The firmware tree, when present: in this tree after integration, or an exported copy named by C3_PANDA_TICI_BOARD.
  env = os.environ.get("C3_PANDA_TICI_BOARD")
  for p in ([Path(env)] if env else []) + [ROOT / "panda_tici/board"]:
    if (p / "health.h").is_file():
      return p
  return None


def test_layout_matches_the_firmware_header(tmp_path, layout):
  board = _firmware_board()
  if board is None:
    pytest.skip("firmware tree not in this checkout (set C3_PANDA_TICI_BOARD to an exported panda_tici/board)")
  src = tmp_path / "fw.cc"
  lines = ['#include <cstddef>', '#include <cstdint>', '#include <cstdio>', '#include "health.h"', 'int main() {',
           'std::printf("HEALTH_PACKET_VERSION=%d\\nCAN_HEALTH_PACKET_VERSION=%d\\n", HEALTH_PACKET_VERSION, CAN_HEALTH_PACKET_VERSION);',
           'std::printf("sizeof.health=%zu\\nsizeof.can_health=%zu\\n", sizeof(struct health_t), sizeof(can_health_t));']
  lines += [f'std::printf("health.{f}=%zu\\n", offsetof(struct health_t, {f}));' for f in HEALTH_FIELDS]
  lines += [f'std::printf("can_health.{f}=%zu\\n", offsetof(can_health_t, {f}));' for f in CAN_HEALTH_FIELDS]
  src.write_text("\n".join(lines + ["return 0; }", ""]))
  fw = dict(l.split("=", 1) for l in _run(_compile(tmp_path / "fw", src, board), ).splitlines())
  for k, v in fw.items():
    assert layout[k] == v, k


def test_gate_accepts_only_the_comma3_internal_panda(exe):
  assert _run(exe, "gate", 0xDDCC, 1, 6, 3, 16, 4, 5).split()[0] == str(NONE)


@pytest.mark.parametrize("pid", [0xDDEE, 0xDDCD, 0x0000, 0xFFFF, 0xDDCB])
def test_gate_refuses_other_usb_pids(exe, pid):
  assert int(_run(exe, "gate", pid, 1, 6, 3, 16, 4, 5).split()[0]) == NOT_APPLICATION


@pytest.mark.parametrize("hw_len", [0, 2, -1, 64])
def test_gate_refuses_unreadable_hw_type(exe, hw_len):
  assert int(_run(exe, "gate", 0xDDCC, hw_len, 6, 3, 16, 4, 5).split()[0]) == HW_TYPE_UNREADABLE


@pytest.mark.parametrize("hw", [0, 7, 8, 9, 10, 2, 4, 5, 11, 12, 0x7F, 0xFF])
def test_gate_refuses_unknown_and_h7_boards(exe, hw):
  assert int(_run(exe, "gate", 0xDDCC, 1, hw, 3, 16, 4, 5).split()[0]) == NOT_F4


@pytest.mark.parametrize("hw", [1, 3])
def test_gate_refuses_other_f4_boards(exe, hw):
  assert int(_run(exe, "gate", 0xDDCC, 1, hw, 3, 16, 4, 5).split()[0]) == HW_TYPE


@pytest.mark.parametrize("vlen", [0, 1, 2, 4, 8, -1])
def test_gate_refuses_unreadable_versions(exe, vlen):
  assert int(_run(exe, "gate", 0xDDCC, 1, 6, vlen, 16, 4, 5).split()[0]) == VERSIONS_UNREADABLE


@pytest.mark.parametrize("v", [(17, 4, 5), (15, 4, 5), (16, 5, 5), (16, 3, 5), (16, 4, 4), (16, 4, 6), (0, 0, 0), (17, 0, 0), (5, 4, 16)])
def test_gate_refuses_version_mismatch(exe, v):
  assert int(_run(exe, "gate", 0xDDCC, 1, 6, 3, *v).split()[0]) == VERSIONS


@pytest.mark.parametrize("n, ok", [(58, 1), (57, 0), (59, 0), (0, 0), (-1, 0), (64, 0), (56, 0)])
def test_health_reply_length(exe, n, ok):
  assert int(_run(exe, "len", "health", n)) == ok


@pytest.mark.parametrize("n, ok", [(64, 1), (63, 0), (65, 0), (58, 0), (0, 0), (-1, 0)])
def test_can_health_reply_length(exe, n, ok):
  assert int(_run(exe, "len", "can_health", n)) == ok


@pytest.mark.parametrize("n, ok", [(0, 1), (1, 1), (8, 1), (9, 0), (12, 0), (64, 0)])
def test_can_data_length(exe, n, ok):
  assert int(_run(exe, "len", "can_data", n)) == ok
