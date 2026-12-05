"""pandad's transport on the comma 3: USB to the internal panda (comma release-tici panda_comms.cc, MIT), SPI not built."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PANDAD = ROOT / "openpilot/selfdrive/pandad"
CXX = shutil.which("clang++") or shutil.which("g++")
USB_INC = next((p for p in (Path("/opt/homebrew/include"), Path("/usr/local/include"), Path("/usr/include"))
                if (p / "libusb-1.0/libusb.h").is_file()), None)


def test_usb_handle_compiles(tmp_path):
  if CXX is None or USB_INC is None:
    pytest.skip("no host compiler or libusb headers")
  cmd = [CXX, "-std=c++17", "-Wall", "-c", f"-I{HERE / 'c3_pandad_stub'}", f"-I{ROOT / 'openpilot'}", f"-I{USB_INC}",
         str(PANDAD / "panda_comms_usb.cc"), "-o", str(tmp_path / "usb.o")]
  p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
  assert p.returncode == 0, p.stderr


def test_usb_handle_opens_only_the_application_firmware():
  src = (PANDAD / "panda_comms_usb.cc").read_text()
  matches = re.findall(r"desc\.idVendor == (\w+) && desc\.idProduct == (\w+)", src)
  assert matches == [("PANDA_USB_VID", "PANDA_USB_PID_APP")] * 2  # constructor and list()
  assert "0xddee" not in src.lower() and "PANDA_USB_PID_BOOTSTUB" not in src
  assert "usb_pid = desc.idProduct;" in src


def test_panda_uses_usb_only():
  cc = (PANDAD / "panda.cc").read_text()
  assert "std::make_unique<PandaUsbHandle>(serial)" in cc
  assert "PandaSpiHandle" not in cc and "PandaSpiHandle" not in (PANDAD / "panda.h").read_text()
  assert "PandaUsbHandle::list()" in cc
  assert '#include "selfdrive/pandad/panda_comms_usb.h"' in (PANDAD / "panda.h").read_text()


def test_build_links_libusb_and_not_spi():
  scons = (PANDAD / "SConscript").read_text()
  assert "env.Library('panda', ['panda.cc', 'panda_comms_usb.cc'])" in scons
  assert "'usb-1.0'" in scons and "spi.cc" not in scons
  assert re.search(r'allowed_system_libs = \{[^}]*"usb-1\.0"', (ROOT / "SConstruct").read_text())


def test_endpoints_match_the_firmware_contract():
  # EP1 IN (0x81) CAN read, EP3 OUT CAN write, as in release-tici panda.cc
  cc = (PANDAD / "panda.cc").read_text()
  assert "handle->bulk_write(3, data, size, 5)" in cc
  assert "handle->bulk_read(0x81, &receive_buffer[receive_buffer_size], RECV_SIZE)" in cc
