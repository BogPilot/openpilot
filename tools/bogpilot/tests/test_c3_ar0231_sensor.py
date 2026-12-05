"""Host compile of the AR0231 sensor class (sensors/ar0231.cc) against stand-in kernel and cereal headers. The expected
values below are the constants in comma release-tici@551d0884 system/camerad/sensors/ar0231.cc (MIT); the init register
array is read back from ar0231_registers.h, so the constructed sensor has to match both files."""
import hashlib
import math
import re
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
CAM = ROOT / "openpilot/system/camerad"
CXX = shutil.which("clang++") or shutil.which("g++")

# sha256 of release-tici@551d0884 ar0231.cc with its one `#include ".../sensor.h"` line removed
RT_AR0231_CC_BODY_SHA256 = "7902e5c7d560f30b4600156e34f22ea368ec0153da966660b181e27ef4698e34"

pytestmark = pytest.mark.skipif(CXX is None, reason="no host C++ compiler")


def _build(tmp_path, *flags):
  exe = tmp_path / ("ar0231_" + "_".join(f.strip("-") for f in flags))
  cmd = [CXX, "-std=c++20", "-Wall", *flags, f"-I{HERE / 'c3_camera_stub'}", f"-I{ROOT / 'openpilot'}",
         str(HERE / "c3_ar0231_test.cc"), str(CAM / "sensors/ar0231.cc"), "-o", str(exe)]
  p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
  assert p.returncode == 0, p.stderr
  return exe


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
  return _build(tmp_path_factory.mktemp("ar0231"))


def _run(exe, *args):
  p = subprocess.run([str(exe), *map(str, args)], capture_output=True, text=True, timeout=30)
  assert p.returncode == 0, p.stderr
  return p.stdout


@pytest.fixture(scope="module")
def dump(exe):
  out = subprocess.run([str(exe), "dump"], capture_output=True, text=True, timeout=30, check=True).stdout
  return dict(l.split("=", 1) for l in out.splitlines())


def _ints(v):
  return [int(x) for x in v.split(",") if x]


def test_cc_is_release_tici_apart_from_credit_and_includes():
  lines = (CAM / "sensors/ar0231.cc").read_text().splitlines(keepends=True)
  credit = [l for l in lines[:4]]
  assert all(l.startswith("//") for l in credit)
  rest = "".join(lines[4:])
  inc_new = '#include "system/camerad/sensors/ar0231.h"\n#include "system/camerad/sensors/ar0231_registers.h"\n'
  assert rest.count(inc_new) == 1
  assert hashlib.sha256(rest.replace(inc_new, "").encode()).hexdigest() == RT_AR0231_CC_BODY_SHA256


def test_identity_and_geometry(dump):
  assert (dump["image_sensor"], dump["num"]) == ("1", "1")  # cereal FrameData.ImageSensor.ar0231 @1
  assert dump["data_word"] == "1" and float(dump["pixel_size_mm"]) == pytest.approx(0.003)
  assert (dump["frame_width"], dump["frame_height"]) == ("1928", "1208")  # the size the existing warp pickles are built for
  assert dump["frame_stride"] == str(1928 * 12 // 8 + 4)
  assert dump["extra_height"] == "12"  # 2 register rows + 2 + 8 stats rows
  assert (dump["registers_offset"], dump["frame_offset"], dump["stats_offset"]) == ("0", "2", str(2 + 1208))
  assert dump["hdr_offset"] == "-1"  # untouched default


def test_probe_and_stream_settings(dump):
  assert (dump["probe_reg_addr"], dump["probe_expected_data"]) == ("3000", "354")
  assert (dump["bits_per_pixel"], dump["bayer_pattern"], dump["mipi_format"]) == ("12", "1", "4")
  assert (dump["frame_data_type"], dump["mclk_frequency"], dump["readout_time_ns"]) == ("12", "19200000", "22850000")


def test_exposure_and_gain_limits(dump):
  assert (dump["exposure_time_min"], dump["exposure_time_max"]) == ("2", str(0x0855))
  assert (dump["analog_gain_min_idx"], dump["analog_gain_rec_idx"], dump["analog_gain_max_idx"]) == ("1", "6", "13")
  assert dump["analog_gain_cost_delta"] == "0"
  assert float(dump["analog_gain_cost_low"]) == pytest.approx(0.1) and float(dump["analog_gain_cost_high"]) == pytest.approx(5.0)
  assert float(dump["dc_gain_factor"]) == pytest.approx(2.5)
  assert (dump["dc_gain_min_weight"], dump["dc_gain_max_weight"]) == ("0", "1")
  assert float(dump["dc_gain_on_grey"]) == pytest.approx(0.2) and float(dump["dc_gain_off_grey"]) == pytest.approx(0.3)
  assert float(dump["target_grey_factor"]) == pytest.approx(1.0)
  assert (dump["ev_scale"], dump["out_scale"]) == ("1.0000", "1")  # SensorInfo defaults, not set by AR0231


def test_analog_gain_table_and_ev_range(dump):
  expected = [1/8, 2/8, 2/7, 3/7, 3/6, 4/6, 4/5, 5/5, 5/4, 6/4, 6/3, 7/3, 7/2, 8/2]
  gains = [float(x) for x in dump["gains"].split(",")]
  assert gains == pytest.approx(expected, rel=1e-5)
  assert float(dump["min_ev"]) == pytest.approx(2 * expected[1], rel=1e-4)
  assert float(dump["max_ev"]) == pytest.approx(0x0855 * 2.5 * expected[13], rel=1e-4)


def test_isp_tables(dump):
  assert dump["black_level"] == "168"
  assert _ints(dump["ccm"]) == [0xaf, 0xff9, 0xfd8, 0xfbc, 0xbb, 0x9, 0xfb6, 0xfe0, 0xea]
  assert len(_ints(dump["linearization_lut"])) == 36
  assert _ints(dump["linearization_pts"]) == [0x07ff0bff, 0x17ff1bff, 0x23ff3fff, 0x3fff3fff]
  assert int(dump["vignetting_len"]) == 221 == len(_ints(dump["vignetting_lut"]))
  lut = _ints(dump["gamma_lut_rgb"])
  assert len(lut) == 64  # 65 points, prepare_gamma_lut() packs the slope in and drops the last
  low = [v & 0x3ff for v in lut]
  assert low[0] == 0 and low == sorted(low) and max(low) <= 1023
  assert all(((lut[i] >> 10) & 0x3ff) == low[i + 1] - low[i] for i in range(63))


def test_register_arrays_match_the_register_header(dump):
  src = (CAM / "sensors/ar0231_registers.h").read_text()
  init = src[src.index("init_array_ar0231[]"):]
  rows = re.findall(r"^\s*\{0x([0-9A-Fa-f]+),\s*0x([0-9A-Fa-f]+)\}", init, re.M)
  expected = ",".join(f"{int(a, 16):x}:{int(b, 16):x}" for a, b in rows)
  assert dump["init_reg_array"] == expected
  assert int(dump["init_reg_array_len"]) == len(rows) == 75
  assert dump["start_reg_array"] == "301a:91c"


@pytest.mark.parametrize("port, addr", [(0, 0x20), (1, 0x30), (2, 0x20)])
def test_slave_address_per_port(exe, port, addr):
  assert int(_run(exe, "slave", port)) == addr


@pytest.mark.parametrize("port", [-1, 3, 7])
def test_slave_address_rejects_unknown_ports(tmp_path, port):
  p = subprocess.run([str(_build(tmp_path)), "slave", str(port)], capture_output=True, text=True, timeout=30)
  assert p.returncode == -signal.SIGABRT


@pytest.mark.parametrize("t, g, dc", [(100, 6, 1), (2133, 13, 0), (2, 1, 1)])
def test_exposure_registers(exe, t, g, dc):
  out = _run(exe, "exposure", t, g, dc).strip()
  analog = 0xFF00 | (g << 4) | g
  assert out == f"regs=3366:{analog:x},3362:{dc:x},3012:{t:x}"


@pytest.mark.parametrize("desired, t, g, gain, gidx", [(100, 40, 6, 2.0, 4), (100, 40, 9, 2.0, 4), (30, 10, 1, 0.25, 1), (50, 60, 13, 4.0, 13)])
def test_exposure_score(exe, desired, t, g, gain, gidx):
  score = abs(desired - t * gain) * 10
  score += abs(g - 6) * (5.0 if g > 6 else 0.1)
  score += abs(g - gidx) * (score + 1.0) / 10.0
  assert float(_run(exe, "score", desired, t, g, gain, gidx)) == pytest.approx(score, rel=1e-4)
