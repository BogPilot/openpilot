"""libusb transport for the comma 3 internal panda and its ST bootloader. Follows comma's release-tici panda
python/usb.py and python/dfu.py (MIT); usb1 is imported only when a device is actually opened."""
from __future__ import annotations

import struct
import sys

from .constants import (DFU_BLOCK_SIZE, DFU_FLASH_LAYOUT, SECTOR_SIZES, BOOTSTUB_ADDRESS, ST_DFU_PID, ST_DFU_VID,
                        USB_PID_APP, USB_PID_BOOTSTUB, USB_VIDS)

TIMEOUT_MS = 15000


def _usb1():
  import usb1  # noqa: PLC0415 (device-only dependency)
  return usb1


class UsbHandle:
  """Vendor control and bulk transfers to the panda app or bootstub."""
  def __init__(self, libusb_handle):
    self._h = libusb_handle

  def close(self):
    self._h.close()

  def control_read(self, request_type, request, value, index, length, timeout=TIMEOUT_MS) -> bytes:
    return bytes(self._h.controlRead(request_type, request, value, index, length, timeout))

  def control_write(self, request_type, request, value, index, data=b'', timeout=TIMEOUT_MS, expect_disconnect=False):
    try:
      return self._h.controlWrite(request_type, request, value, index, data, timeout)
    except Exception:
      if not expect_disconnect:
        raise
      return None

  def bulk_write(self, endpoint, data, timeout=TIMEOUT_MS) -> int:
    return self._h.bulkWrite(endpoint, data, timeout)


def usb_connect(serial: str | None, claim: bool = True):
  """(handle, serial, pid) for the first comma panda app/bootstub with this serial, or (None, None, None).
  The caller closes `handle`; the context stays open for its lifetime (held by the handle)."""
  usb1 = _usb1()
  context = usb1.USBContext()
  context.open()
  for device in context.getDeviceList(skip_on_error=True):
    if device.getVendorID() not in USB_VIDS or device.getProductID() not in (USB_PID_APP, USB_PID_BOOTSTUB):
      continue
    try:
      this_serial = device.getSerialNumber()
    except Exception:
      continue
    if serial is not None and this_serial != serial:
      continue
    h = device.open()
    if sys.platform not in ('win32', 'cygwin', 'msys', 'darwin'):
      h.setAutoDetachKernelDriver(True)
    if claim:
      h.claimInterface(0)
    return _ContextHandle(h, context), this_serial, device.getProductID()
  context.close()
  return None, None, None


class _ContextHandle(UsbHandle):
  def __init__(self, libusb_handle, context):
    super().__init__(libusb_handle)
    self._context = context

  def close(self):
    try:
      super().close()
    finally:
      self._context.close()


def usb_list() -> list:
  serials = []
  try:
    with _usb1().USBContext() as context:
      for device in context.getDeviceList(skip_on_error=True):
        if device.getVendorID() in USB_VIDS and device.getProductID() in (USB_PID_APP, USB_PID_BOOTSTUB):
          try:
            serials.append(device.getSerialNumber())
          except Exception:
            pass
  except Exception:
    pass
  return serials


def dfu_list() -> list:
  serials = []
  try:
    with _usb1().USBContext() as context:
      for device in context.getDeviceList(skip_on_error=True):
        if device.getVendorID() == ST_DFU_VID and device.getProductID() == ST_DFU_PID:
          try:
            serials.append(device.open().getASCIIStringDescriptor(3))
          except Exception:
            pass
  except Exception:
    pass
  return serials


def flash_layout(descriptor: str | None) -> str | None:
  """'04*016Kg,01*064Kg,011*128Kg' from '@Internal Flash  /0x08000000/04*016Kg,01*064Kg,011*128Kg'."""
  if not descriptor or not descriptor.startswith('@Internal Flash'):
    return None
  parts = descriptor.split('/')
  try:
    if len(parts) < 3 or int(parts[-2].strip(), 16) != BOOTSTUB_ADDRESS:
      return None
  except ValueError:
    return None
  return parts[-1].strip()


class STBootloaderHandle:
  """ST ROM DFU on the F413 (comma release-tici STBootloaderUSBHandle, F4 only)."""
  DFU_DNLOAD = 1
  DFU_GETSTATUS = 3
  DFU_CLRSTATUS = 4
  DFU_ABORT = 6

  def __init__(self, libusb_handle, context=None):
    self._h = libusb_handle
    self._context = context
    self.layout = None
    for i in range(20):
      layout = flash_layout(libusb_handle.getStringDescriptor(i, 0))
      if layout is not None:
        self.layout = layout
        break

  def is_f413(self) -> bool:
    return self.layout == DFU_FLASH_LAYOUT

  def close(self):
    try:
      self._h.close()
    finally:
      if self._context is not None:
        self._context.close()

  def _status(self):
    while True:
      dat = self._h.controlRead(0x21, self.DFU_GETSTATUS, 0, 0, 6)
      if dat[1] == 0:
        break

  def clear_status(self):
    stat = self._h.controlRead(0x21, self.DFU_GETSTATUS, 0, 0, 6)
    if stat[4] == 0xa:
      self._h.controlRead(0x21, self.DFU_CLRSTATUS, 0, 0, 0)
    elif stat[4] == 0x9:
      self._h.controlWrite(0x21, self.DFU_ABORT, 0, 0, b'')
      self._status()

  def erase_sector(self, sector: int):
    address = BOOTSTUB_ADDRESS + sum(SECTOR_SIZES[:sector])
    self._h.controlWrite(0x21, self.DFU_DNLOAD, 0, 0, b'\x41' + struct.pack('<I', address))
    self._status()

  def program(self, address: int, dat: bytes):
    self._h.controlWrite(0x21, self.DFU_DNLOAD, 0, 0, b'\x21' + struct.pack('<I', address))
    self._status()
    bs = min(len(dat), DFU_BLOCK_SIZE)
    dat = bytes(dat) + b'\xff' * ((bs - len(dat)) % bs)
    for i in range(len(dat) // bs):
      self._h.controlWrite(0x21, self.DFU_DNLOAD, 2 + i, 0, dat[i * bs:(i + 1) * bs])
      self._status()

  def jump(self, address: int):
    self._h.controlWrite(0x21, self.DFU_DNLOAD, 0, 0, b'\x21' + struct.pack('<I', address))
    self._status()
    try:
      self._h.controlWrite(0x21, self.DFU_DNLOAD, 2, 0, b'')
      self._h.controlRead(0x21, self.DFU_GETSTATUS, 0, 0, 6)
    except Exception:
      pass


def dfu_connect(dfu_serial: str | None):
  """(STBootloaderHandle, serial) for the ST DFU device with this serial, or (None, None)."""
  usb1 = _usb1()
  context = usb1.USBContext()
  context.open()
  for device in context.getDeviceList(skip_on_error=True):
    if device.getVendorID() == ST_DFU_VID and device.getProductID() == ST_DFU_PID:
      try:
        this_serial = device.open().getASCIIStringDescriptor(3)
      except Exception:
        continue
      if dfu_serial is None or this_serial == dfu_serial:
        return STBootloaderHandle(device.open(), context), this_serial
  context.close()
  return None, None
