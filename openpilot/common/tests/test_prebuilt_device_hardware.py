"""Committed device binaries must target comma hardware (/data/params), not PC mode.

Branches that ship a `prebuilt` marker never rebuild native binaries on the device, so the committed
binaries are what runs there. A binary built for PC mode keeps its params under ~/.comma instead of
/data/params, and settings written there are lost on reboot (fix tmpfs overlay on AGNOS). This test reads
the committed files directly, so it runs on any host.
"""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

# Device binaries that link the params / hardware code and store settings.
PARAMS_BINARIES = (
  "openpilot/common/libparams_c.so",
  "openpilot/selfdrive/pandad/pandad",
  "openpilot/system/camerad/camerad",
  "openpilot/system/loggerd/loggerd",
  "openpilot/system/loggerd/encoderd",
  "openpilot/system/loggerd/bootlog",
)


def tracked_elf_files():
  out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
  files = []
  for rel in out.decode().split("\0"):
    if not rel:
      continue
    p = ROOT / rel
    try:
      with open(p, "rb") as f:
        if f.read(4) == b"\x7fELF":
          files.append(rel)
    except (OSError, IsADirectoryError):
      continue
  return files


def read(rel):
  return (ROOT / rel).read_bytes()


@pytest.mark.parametrize("rel", PARAMS_BINARIES)
def test_device_binary_targets_comma_hardware(rel):
  if not (ROOT / rel).exists():
    pytest.skip(f"{rel} is not committed on this branch")
  data = read(rel)
  assert b"HardwareComma" in data, f"{rel} is not built for comma hardware"
  assert b"/data/params" in data, f"{rel} does not use /data/params"
  assert b"HardwarePC" not in data, f"{rel} is built for PC mode (fix tmpfs overlay on AGNOS)"
  assert b"/.comma" not in data, f"{rel} keeps params under ~/.comma (fix tmpfs overlay on AGNOS)"


def test_no_committed_binary_is_built_for_pc_mode():
  files = tracked_elf_files()
  if not files:
    pytest.skip("no committed ELF binaries (source build)")
  bad = sorted(rel for rel in files if b"HardwarePC" in read(rel))
  assert not bad, f"committed binaries built for PC mode instead of comma hardware: {bad}"
