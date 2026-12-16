"""Host compile of the C++ comma 3 identity gate (comma/device_id.h and comma/hardware.h), with stand-in
common/util.h and common/hardware/base.h headers. Runs the real hardware.h on a machine with no devicetree."""
import re
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
HW_H = ROOT / "openpilot/common/hardware/comma/hardware.h"
CXX = shutil.which("clang++") or shutil.which("g++")

pytestmark = pytest.mark.skipif(CXX is None, reason="no host C++ compiler")


def _build(tmp_path, *flags):
  exe = tmp_path / ("c3_test_" + "_".join(f.strip("-") for f in flags))
  cmd = [CXX, "-std=c++20", "-Wall", "-Wextra", "-Werror", *flags, f"-I{HERE / 'c3_stub'}", f"-I{ROOT / 'openpilot'}",
         str(HERE / "c3_device_id_test.cc"), "-o", str(exe)]
  p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
  assert p.returncode == 0, p.stderr
  return exe


FLAG_SETS = [(), ("-O2", "-DNDEBUG"), ("-DC3_TIZI_TEST_BRANCH=0",), ("-O2", "-DNDEBUG", "-DC3_TIZI_TEST_BRANCH=0")]
FLAG_IDS = ["debug", "ndebug", "debug-tizi-off", "ndebug-tizi-off"]


@pytest.mark.parametrize("flags", FLAG_SETS, ids=FLAG_IDS)
def test_model_matrix(tmp_path, flags):
  p = subprocess.run([_build(tmp_path, *flags), "matrix"], capture_output=True, text=True, timeout=60)
  assert p.returncode == 0, p.stdout
  assert "matrix ok" in p.stdout
  assert f"tizi flag {0 if '-DC3_TIZI_TEST_BRANCH=0' in flags else 1}" in p.stdout


@pytest.mark.parametrize("flags", FLAG_SETS, ids=FLAG_IDS)
def test_hardware_h_aborts_without_a_comma_3_devicetree(tmp_path, flags):
  if Path("/sys/firmware/devicetree/base/model").exists():
    pytest.skip("host has a devicetree")
  p = subprocess.run([_build(tmp_path, *flags), "hardware"], capture_output=True, text=True, timeout=60)
  assert p.returncode == -signal.SIGABRT, (p.returncode, p.stdout)
  assert "name empty" in p.stdout and "NOT REFUSED" not in p.stdout
  assert "unsupported hardware" in p.stderr


def test_device_map_is_tici_plus_tizi_behind_the_test_branch_flag():
  src = HW_H.read_text()
  body = src[src.index("device_map = {"):]
  body = body[:body.index("};")]
  entries = re.findall(r'\{"([a-z0-9]+)",\s*cereal::InitData::DeviceType::([A-Z]+)\}', body)
  assert entries == [("tici", "TICI"), ("tizi", "TIZI")]
  guarded = body[body.index("#if C3_TIZI_TEST_BRANCH"):body.index("#endif")]
  assert '{"tizi", cereal::InitData::DeviceType::TIZI}' in guarded and '"tici"' not in guarded
  assert "DeviceType::MICI" not in src
  assert "assert(" not in src  # an assert is a no-op in an NDEBUG build


def test_hardware_h_uses_the_shared_identity_check():
  src = HW_H.read_text()
  assert "c3::name_from_model" in src and "c3::refuse_and_abort" in src
  assert "/AGNOS" not in src and "/TICI" not in src
