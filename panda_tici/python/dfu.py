"""ST bootloader (DFU) recovery of the comma 3 internal panda. Follows comma's release-tici panda python/dfu.py
(MIT), F4 only.

The ST ROM cannot report the panda hw type, so before anything is erased the recovery requires all of:
  * the host is a comma 3 (its only F4 panda is the internal dos, and that is the panda its recovery GPIO drives),
  * if the panda was seen running before, it reported hw type 6,
  * exactly one ST DFU device is present, and its flash descriptor is the F413 layout,
  * the local bootstub and app images pass the size checks.
"""
from __future__ import annotations

from . import constants, firmware
from .constants import ACCEPTED_HW_TYPE, BOOTSTUB_ADDRESS, SECTOR_SIZES
from .panda import PandaRefused
from .usb import dfu_connect, dfu_list


def _default_host_is_comma3() -> bool:
  try:
    from openpilot.common.hardware.comma.device_id import is_tici  # noqa: PLC0415
  except Exception:
    return False
  return bool(is_tici())


class PandaDFU:
  def __init__(self, dfu_serial: str | None):
    self._handle, self._serial = dfu_connect(dfu_serial)
    if self._handle is None:
      raise Exception(f"failed to open DFU device {dfu_serial}")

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

  @staticmethod
  def list() -> list:
    return dfu_list()

  def recovery_problems(self, hw_type_seen: int | None = None, host_is_comma3=None, bootstub_code: bytes | None = None) -> list:
    problems = []
    host_check = host_is_comma3 if host_is_comma3 is not None else _default_host_is_comma3
    try:
      if not host_check():
        problems.append("host is not a comma 3")
    except Exception as e:
      problems.append(f"host identity check failed: {e}")
    if hw_type_seen is not None and hw_type_seen != ACCEPTED_HW_TYPE:
      problems.append(f"panda last reported hw type {hw_type_seen}, not {ACCEPTED_HW_TYPE}")
    devices = PandaDFU.list()
    if len(devices) != 1:
      problems.append(f"{len(devices)} ST DFU devices present, expected exactly 1")
    if not self._handle.is_f413():
      problems.append(f"DFU flash layout {self._handle.layout!r} is not the STM32F413")
    # the app must be flashable too, or a recovery would leave the panda with only a bootstub
    problems += firmware.image_problems()
    if bootstub_code is not None:
      problems += firmware.bootstub_problems(bootstub_code)
    return problems

  def recover(self, hw_type_seen: int | None = None, host_is_comma3=None):
    """Erase the F413 and write the panda_tici bootstub, then start it. Raises PandaRefused before any erase or
    write unless every check in recovery_problems() passes."""
    with open(constants.BOOTSTUB_IMAGE, 'rb') as f:
      code = f.read()
    problems = self.recovery_problems(hw_type_seen, host_is_comma3, code)
    if problems:
      raise PandaRefused("; ".join(problems))
    self._handle.clear_status()
    for i in range(len(SECTOR_SIZES)):
      self._handle.erase_sector(i)
    self._handle.program(BOOTSTUB_ADDRESS, code)
    self._handle.jump(BOOTSTUB_ADDRESS)
