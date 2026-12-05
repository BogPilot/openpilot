"""Host side of the comma 3 internal panda (F4, hw type 6 only): identity, firmware check, health, flash.

Flash sequence, request numbers and the signature check follow comma's release-tici panda python/__init__.py (MIT).
Differences: one board only, connect() is read-only and refuses anything but hw type 6 (and, in the app, packet
versions other than [16, 4, 5]), and flash() re-checks the identity and the local image before every write.
"""
from __future__ import annotations

import struct
import time

from . import constants, firmware
from .constants import (ACCEPTED_HW_TYPE, FLASH_ENDPOINT, FLASH_STEP, FLASHER_MAGIC, HEALTH_FIELDS,
                        HEALTH_FORMAT, HEALTH_SIZE, PACKET_VERSIONS, REQ_ENTER_BOOT, REQ_ERASE_SECTOR,
                        REQ_FLASHER_ECHO, REQ_HEALTH, REQ_HW_TYPE, REQ_PACKET_VERSIONS, REQ_RESET, REQ_SIGNATURE_1,
                        REQ_SIGNATURE_2, REQ_UNLOCK_FLASH, REQ_VERSION, REQUEST_IN, SIGNATURE_LEN, USB_PID_APP,
                        USB_PID_BOOTSTUB)
from .usb import usb_connect, usb_list


class PandaRefused(RuntimeError):
  """The connected device is not the comma 3 internal panda this tree supports. Nothing was written to it."""
  def __init__(self, msg: str, hw_type: int | None = None):
    super().__init__(msg)
    self.hw_type = hw_type


class PandaFirmwareMismatch(PandaRefused):
  """hw type 6 (the comma 3 internal panda) running an app with other packet versions: refused for use, but it is
  the right board, so it may be reflashed with the panda_tici image."""


class Panda:
  def __init__(self, serial: str | None = None, claim: bool = True, cli: bool = False):
    self._serial = serial
    self._handle = None
    self.bootstub = False
    self.hw_type = None
    self.connect(claim=claim)

  def __enter__(self):
    return self

  def __exit__(self, *args):
    self.close()

  def close(self):
    if self._handle is not None:
      try:
        self._handle.close()
      finally:
        self._handle = None

  # ---- identity (read only) ----
  def connect(self, claim: bool = True):
    self.close()
    handle, serial, pid = usb_connect(self._serial, claim=claim)
    if handle is None:
      raise Exception("failed to connect to panda")
    self._handle = handle
    self._serial = serial
    try:
      if pid not in (USB_PID_APP, USB_PID_BOOTSTUB):
        raise PandaRefused(f"unexpected USB product id {pid:#06x}")
      self.bootstub = pid == USB_PID_BOOTSTUB
      self.hw_type = self._read_hw_type()
      if self.hw_type != ACCEPTED_HW_TYPE:
        raise PandaRefused(f"hw type {self.hw_type} is not the comma 3 internal panda ({ACCEPTED_HW_TYPE})", self.hw_type)
      if not self.bootstub:
        versions = self.get_packets_versions()
        if versions != PACKET_VERSIONS:
          raise PandaFirmwareMismatch(f"packet versions {versions} != {PACKET_VERSIONS}", self.hw_type)
    except Exception:
      self.close()
      raise

  def _read_hw_type(self) -> int | None:
    ret = self._handle.control_read(REQUEST_IN, REQ_HW_TYPE, 0, 0, 0x40)
    return ret[0] if len(ret) == 1 else None

  def require_comma3_panda(self):
    """Re-read the identity from the device; raise PandaRefused unless it is still F4 hw type 6."""
    hw_type = self._read_hw_type()
    if hw_type != ACCEPTED_HW_TYPE:
      raise PandaRefused(f"hw type {hw_type} is not the comma 3 internal panda ({ACCEPTED_HW_TYPE})", hw_type)

  def get_packets_versions(self) -> tuple:
    dat = self._handle.control_read(REQUEST_IN, REQ_PACKET_VERSIONS, 0, 0, 3)
    return tuple(dat) if len(dat) == 3 else (0, 0, 0)

  def get_type(self) -> bytes:
    return bytes([self.hw_type])

  def get_mcu_type(self) -> str:
    return "F4"

  def is_internal(self) -> bool:
    return self.hw_type == ACCEPTED_HW_TYPE

  def get_version(self) -> str:
    return self._handle.control_read(REQUEST_IN, REQ_VERSION, 0, 0, 0x40).decode('utf8', 'replace')

  def get_signature(self) -> bytes:
    part_1 = self._handle.control_read(REQUEST_IN, REQ_SIGNATURE_1, 0, 0, 0x40)
    part_2 = self._handle.control_read(REQUEST_IN, REQ_SIGNATURE_2, 0, 0, 0x40)
    sig = bytes(part_1) + bytes(part_2)
    if len(sig) != SIGNATURE_LEN:
      raise RuntimeError(f"signature read returned {len(sig)} bytes")
    return sig

  def up_to_date(self, fn: str | None = None, version_fn: str | None = None) -> bool:
    """The app is running the local panda_tici image: same 128-byte signature (the tail of panda.bin.signed, as
    pandad's C++ up_to_date() compares) and the same build_identity_f4 version string."""
    if self.bootstub:
      return False
    try:
      expected_sig = firmware.read_signature(fn)
      expected_version = firmware.read_version(version_fn)
    except (OSError, UnicodeDecodeError, firmware.FirmwareError):
      return False
    return self.get_signature() == expected_sig and self.get_version() == expected_version

  def health(self) -> dict:
    dat = self._handle.control_read(REQUEST_IN, REQ_HEALTH, 0, 0, 0x40)
    if len(dat) != HEALTH_SIZE:
      raise RuntimeError(f"health packet is {len(dat)} bytes, expected {HEALTH_SIZE}")
    return dict(zip(HEALTH_FIELDS, struct.unpack(HEALTH_FORMAT, dat)))

  # ---- reset / flash (writes) ----
  def reset(self, enter_bootstub: bool = False, reconnect: bool = True):
    self.require_comma3_panda()
    if enter_bootstub:
      self._handle.control_write(REQUEST_IN, REQ_ENTER_BOOT, 1, 0, b'', expect_disconnect=True)
    else:
      self._handle.control_write(REQUEST_IN, REQ_RESET, 0, 0, b'', expect_disconnect=True)
    self.close()
    if reconnect:
      self.reconnect()

  def reconnect(self, timeout_s: float = 15.0):
    self.close()
    end = time.monotonic() + timeout_s
    while True:
      try:
        self.connect(claim=False)
        return
      except PandaRefused:
        raise
      except Exception:
        if time.monotonic() > end:
          raise Exception("reconnect failed") from None
      time.sleep(0.1)

  def flasher_present(self) -> bool:
    fr = self._handle.control_read(REQUEST_IN, REQ_FLASHER_ECHO, 0, 0, 0xc)
    return bytes(fr[4:8]) == FLASHER_MAGIC

  def flash(self, fn: str | None = None, code: bytes | None = None, reconnect: bool = True):
    """Flash the local panda_tici app through the bootstub. Refuses (PandaRefused / FirmwareError) before any write
    unless the device is hw type 6 and the image fits the app sectors."""
    self.require_comma3_panda()
    if code is None:
      with open(fn or constants.APP_IMAGE, 'rb') as f:
        code = f.read()
    problems = firmware.app_problems(code)
    if problems:
      raise firmware.FirmwareError('; '.join(problems))
    if not self.bootstub and self.get_signature() == firmware.signature_of(code):
      return
    if not self.bootstub:
      self.reset(enter_bootstub=True)
    if not self.bootstub:
      raise RuntimeError("panda did not enter its bootstub")
    self.require_comma3_panda()
    if not self.flasher_present():
      raise RuntimeError("bootstub flasher not present")
    last_sector = firmware.app_last_sector(len(code))

    self._handle.control_write(REQUEST_IN, REQ_UNLOCK_FLASH, 0, 0, b'')
    for i in range(1, last_sector + 1):
      self._handle.control_write(REQUEST_IN, REQ_ERASE_SECTOR, i, 0, b'')
    for i in range(0, len(code), FLASH_STEP):
      self._handle.bulk_write(FLASH_ENDPOINT, code[i:i + FLASH_STEP])
    self._handle.control_write(REQUEST_IN, REQ_RESET, 0, 0, b'', expect_disconnect=True)
    self.close()
    if reconnect:
      self.reconnect()

  # ---- discovery ----
  @classmethod
  def list(cls) -> list:
    return usb_list()

  @classmethod
  def wait_for_panda(cls, serial: str | None, timeout: float | None) -> bool:
    t0 = time.monotonic()
    while True:
      serials = cls.list()
      if (serial is None and serials) or (serial is not None and serial in serials):
        return True
      if timeout is not None and time.monotonic() - t0 > timeout:
        return False
      time.sleep(0.1)

  @staticmethod
  def wait_for_dfu(dfu_serial: str | None, timeout: float | None = None) -> bool:
    from .dfu import PandaDFU
    t0 = time.monotonic()
    while True:
      serials = PandaDFU.list()
      if (dfu_serial is None and serials) or (dfu_serial is not None and dfu_serial in serials):
        return True
      if timeout is not None and time.monotonic() - t0 > timeout:
        return False
      time.sleep(0.1)
