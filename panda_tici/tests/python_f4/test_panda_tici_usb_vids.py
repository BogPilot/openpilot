"""USB discovery in panda_tici/python/usb.py: the Python flasher finds the comma 3 internal panda under the current
vendor id (0x3801) and under the older one (0xbbaa), for the app (0xddcc) and the bootstub (0xddee), so a panda on
older firmware is seen and reflashed at once instead of being treated as missing. Other vendors and products are
ignored. usb1 is replaced by a fake device list, so no USB library or hardware is needed."""
import sys
import types
import unittest
from unittest import mock

from panda_tici.python import constants
from panda_tici.python import usb


class FakeHandle:
  def __init__(self, serial):
    self.serial = serial

  def setAutoDetachKernelDriver(self, on):
    pass

  def claimInterface(self, n):
    pass

  def close(self):
    pass


class FakeDevice:
  def __init__(self, vid, pid, serial):
    self.vid, self.pid, self.serial = vid, pid, serial

  def getVendorID(self):
    return self.vid

  def getProductID(self):
    return self.pid

  def getSerialNumber(self):
    return self.serial

  def open(self):
    return FakeHandle(self.serial)


class FakeContext:
  devices = []

  def open(self):
    pass

  def close(self):
    pass

  def __enter__(self):
    return self

  def __exit__(self, *a):
    return False

  def getDeviceList(self, skip_on_error=False):
    return list(self.devices)


def fake_usb1(devices):
  mod = types.ModuleType('usb1')
  mod.USBContext = FakeContext
  FakeContext.devices = devices
  return mod


class UsbVidDiscoveryTest(unittest.TestCase):
  def setUp(self):
    self.devices = [
      FakeDevice(0x3801, 0xDDCC, 'CUR-APP'),
      FakeDevice(0xBBAA, 0xDDCC, 'OLD-APP'),
      FakeDevice(0x3801, 0xDDEE, 'CUR-BOOT'),
      FakeDevice(0xBBAA, 0xDDEE, 'OLD-BOOT'),
      FakeDevice(0x0483, 0xDF11, 'DFU'),
      FakeDevice(0x1234, 0xDDCC, 'OTHER-VENDOR'),
      FakeDevice(0xBBAA, 0xDDED, 'OLD-OTHER-PID'),
    ]

  def patched(self):
    return mock.patch.dict(sys.modules, {'usb1': fake_usb1(self.devices)})

  def test_constants(self):
    self.assertEqual(constants.USB_VID, 0x3801)
    self.assertEqual(tuple(constants.USB_VIDS), (0x3801, 0xBBAA))

  def test_list_finds_current_and_legacy_vendor_ids(self):
    with self.patched():
      self.assertEqual(usb.usb_list(), ['CUR-APP', 'OLD-APP', 'CUR-BOOT', 'OLD-BOOT'])

  def test_connect_opens_a_legacy_vendor_id_panda(self):
    for serial, pid in (('OLD-APP', 0xDDCC), ('OLD-BOOT', 0xDDEE), ('CUR-APP', 0xDDCC)):
      with self.patched():
        handle, got, got_pid = usb.usb_connect(serial)
      self.assertIsNotNone(handle, serial)
      self.assertEqual((got, got_pid), (serial, pid))
      handle.close()

  def test_other_devices_are_not_pandas(self):
    for serial in ('DFU', 'OTHER-VENDOR', 'OLD-OTHER-PID'):
      with self.patched():
        self.assertEqual(usb.usb_connect(serial), (None, None, None), serial)

  def test_legacy_panda_alone_is_found_without_a_serial(self):
    self.devices = [FakeDevice(0xBBAA, 0xDDCC, 'OLD-APP')]
    with self.patched():
      handle, got, pid = usb.usb_connect(None)
    self.assertEqual((got, pid), ('OLD-APP', 0xDDCC))
    handle.close()


if __name__ == '__main__':
  unittest.main()
