"""Black panda (STM32F4) support in the panda Python library. No hardware: a fake handle records every request."""
import os
import re

import pytest

from panda import Panda, PandaDFU, McuType, BASEDIR
from panda.python.constants import F4Config, H7Config, MCU_TYPE_BY_IDCODE


class FakeHandle:
  def __init__(self, hw_type):
    self.hw_type = hw_type
    self.writes = []
    self.bulk = []

  def controlRead(self, request_type, request, value, index, length, timeout=0):
    if request == 0xc1:
      return self.hw_type
    if request == 0xb0:
      return b"\x00" * 4 + b"\xde\xad\xd0\x0d" + b"\x00" * 4
    raise AssertionError(f"unexpected read 0x{request:02x}")

  def controlWrite(self, request_type, request, value, index, data, timeout=0, expect_disconnect=False):
    self.writes.append((request, value))

  def bulkWrite(self, endpoint, data, timeout=0):
    self.bulk.append(len(data))


def fake_panda(hw_type):
  p = Panda.__new__(Panda)
  p._handle = FakeHandle(hw_type)
  return p


def read(path):
  with open(os.path.join(BASEDIR, path)) as f:
    return f.read()


def test_black_panda_is_a_supported_f4_and_never_internal():
  assert Panda.HW_TYPE_BLACK == b"\x03"
  assert Panda.F4_DEVICES == [Panda.HW_TYPE_BLACK]
  assert Panda.HW_TYPE_BLACK in Panda.SUPPORTED_DEVICES
  assert Panda.HW_TYPE_BLACK not in Panda.INTERNAL_DEVICES
  assert fake_panda(Panda.HW_TYPE_BLACK).get_mcu_type() == McuType.F4
  assert fake_panda(Panda.HW_TYPE_TRES).get_mcu_type() == McuType.H7
  for other in (b"\x01", b"\x02", b"\x05", b"\x06"):   # white, grey, uno, dos stay unsupported
    assert other not in Panda.SUPPORTED_DEVICES
    with pytest.raises(ValueError):
      fake_panda(other).get_mcu_type()


def test_f4_config_matches_the_firmware_build():
  assert McuType.F4.config is F4Config and MCU_TYPE_BY_IDCODE[0x463] == McuType.F4
  assert F4Config.app_fn == "panda.bin.signed" and F4Config.bootstub_fn == "bootstub.panda.bin"
  assert F4Config.bootstub_address == 0x8000000 and F4Config.app_address == 0x8004000
  assert F4Config.sector_address(1) == F4Config.app_address
  assert F4Config.sector_count == len(F4Config.sector_sizes) == 16
  cfg = read("board/stm32f4/stm32f4_config.h")
  assert re.search(r"#define MCU_IDCODE 0x463U", cfg)
  assert re.search(r"#define DEVICE_SERIAL_NUMBER_ADDRESS 0x1FFF79C0U", cfg)
  assert "#define APP_START_ADDRESS 0x8004000U" in read("board/flasher.h")
  assert '"APP_START_ADDRESS": "0x8004000"' in read("SConscript")
  assert 'build_project("panda", base_project_f4' in read("SConscript")
  # H7 untouched
  assert H7Config.app_fn == "panda_h7.bin.signed" and H7Config.app_address == 0x8020000


def test_f4_flash_writes_only_app_sectors_in_small_steps():
  h = FakeHandle(Panda.HW_TYPE_BLACK)
  code = b"\x00" * 80000
  Panda.flash_static(h, code, mcu_type=McuType.F4)
  erased = [v for r, v in h.writes if r == 0xb2]
  assert erased == [1, 2, 3, 4]          # 16+16+16+64 KB covers 80,000 bytes; sector 0 (bootstub) never erased
  assert 0 not in erased
  # openpilot 1.0 fills the rest of the erased app sectors (FLASH_SM_6), so the write covers those sectors
  erased_size = sum(F4Config.sector_sizes[1:5])
  assert set(h.bulk) == {0x10} and sum(h.bulk) == erased_size and erased_size >= len(code)


def test_h7_flash_is_unchanged():
  h = FakeHandle(Panda.HW_TYPE_TRES)
  Panda.flash_static(h, b"\x00" * 90000, mcu_type=McuType.H7)
  assert [v for r, v in h.writes if r == 0xb2] == [1]
  assert max(h.bulk) == 0x200


def test_default_firmware_file_follows_the_mcu(monkeypatch):
  seen = []
  monkeypatch.setattr(Panda, "get_signature_from_firmware", staticmethod(lambda fn: seen.append(fn) or b"x" * 128))
  for hw, fn in ((Panda.HW_TYPE_BLACK, "panda.bin.signed"), (Panda.HW_TYPE_TRES, "panda_h7.bin.signed")):
    p = fake_panda(hw)
    monkeypatch.setattr(p, "get_signature", lambda: b"x" * 128)
    assert p.up_to_date()
    assert os.path.basename(seen[-1]) == fn


def test_f4_dfu_serial():
  st = "0102030405060708090a0b0c"
  assert PandaDFU.st_serial_to_dfu_serial(st, McuType.F4) != PandaDFU.st_serial_to_dfu_serial(st, McuType.H7)
  assert PandaDFU.st_serial_to_dfu_serial(st, McuType.F4) == "100E0C140807"

