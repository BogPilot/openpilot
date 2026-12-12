"""Could the device on the USB-C cable be the Chestnut GPU accessory?

Stock modeld counts any connected USB-C cable as the accessory while the large-model files are on the device, because the
cable is detected before the accessory enumerates. A phone, computer or other USB device on that cable then made modeld wait
for an accessory that never comes (and cycle onroad once), and made the driving model selector refuse the chosen model.

chestnut_cable() keeps the stock early detection for an empty-looking cable and rules out a cable whose far end is clearly
something else:
  1. the comma is the USB device on it (USB PD data role "ufp"): the far end is a host, such as a phone or computer
  2. or a USB device that is not the accessory (or its bootloader) has enumerated on the USB-C port's controller
When the data role cannot be read, only rule 2 applies. Read once when modeld starts; nothing is polled.
"""
from pathlib import Path

from openpilot.common.hardware.usb import PRIMARY_USB_CONTROLLER, cable_connected, controller, is_chestnut_usb_id, read, \
  read_int, usb_devices

DATA_ROLE_PATH = Path("/sys/class/usbpd/usbpd0/current_dr")
ROOT_HUB_VENDOR = 0x1D6B


def other_device_on_cable() -> bool:
  """True when the far end of the USB-C cable is known not to be the Chestnut accessory."""
  if read(DATA_ROLE_PATH) == "ufp":
    return True
  for device in usb_devices():
    ctrl = controller(device)
    if ctrl is None or ctrl.name != PRIMARY_USB_CONTROLLER:
      continue
    vendor_id, product_id = read_int(device / "idVendor", 16), read_int(device / "idProduct", 16)
    if vendor_id == ROOT_HUB_VENDOR or is_chestnut_usb_id(vendor_id, product_id, include_bootloader=True):
      continue
    return True
  return False


def chestnut_cable() -> bool:
  """A USB-C cable is connected and nothing on it rules out the Chestnut accessory."""
  return cable_connected() and not other_device_on_cable()
