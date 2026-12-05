"""Source fidelity of the AR0231 sensor files copied from comma release-tici (MIT, commit 551d0884). The register tables
are comma's, byte for byte; nothing here may drift without the hashes below being re-derived from release-tici."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CAM = ROOT / "openpilot/system/camerad"

# release-tici@551d0884 system/camerad/sensors/ar0231_registers.h
RT_REGISTERS_SHA256 = "c12605d85214225ac9cf078f2909fc9aba19d331cc8d181d8ef5596fd48f015a"


def sha256(path):
  return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_register_table_is_release_tici_byte_for_byte():
  assert sha256(CAM / "sensors/ar0231_registers.h") == RT_REGISTERS_SHA256


def test_register_table_shape():
  src = (CAM / "sensors/ar0231_registers.h").read_text()
  assert re.search(r"start_reg_array_ar0231\[\] = \{\{0x301A, 0x91C\}\};", src)
  assert re.search(r"stop_reg_array_ar0231\[\] = \{\{0x301A, 0x918\}\};", src)
  init = src[src.index("init_array_ar0231[]"):]
  rows = re.findall(r"^\s*\{0x([0-9A-Fa-f]{4}),\s*0x([0-9A-Fa-f]+)\}", init, re.M)
  assert len(rows) == 75
  assert rows[0] == ("301A", "0018")  # RESET_REGISTER first
