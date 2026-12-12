"""A phone or other USB device on the USB-C cable is never taken for the Chestnut GPU accessory; an empty-looking cable still
is (stock early detection), and so is the accessory itself or its bootloader."""
import pytest

from openpilot.common import bogpilot_usb as B
from openpilot.common.hardware import usb


@pytest.fixture
def sysfs(tmp_path, monkeypatch):
  devices = tmp_path / "bus/usb/devices"
  devices.mkdir(parents=True)
  cc = tmp_path / "typec_cc_orientation"
  role = tmp_path / "current_dr"
  monkeypatch.setattr(usb, "USB_DEVICES_PATH", devices)
  monkeypatch.setattr(usb, "TYPEC_CC_ORIENTATION_PATH", cc)
  monkeypatch.setattr(B, "DATA_ROLE_PATH", role)

  def add(name, vendor, product, ctrl=usb.PRIMARY_USB_CONTROLLER):
    real = tmp_path / "platform/soc" / ctrl / "xhci-hcd/usb1" / name
    real.mkdir(parents=True)
    (real / "idVendor").write_text(f"{vendor:04x}\n")
    (real / "idProduct").write_text(f"{product:04x}\n")
    (devices / name).symlink_to(real)

  def cable(on=True, data_role=None):
    cc.write_text("1\n" if on else "0\n")
    if data_role is not None:
      role.write_text(data_role + "\n")

  add("usb1", B.ROOT_HUB_VENDOR, 0x0003)
  return add, cable


def test_no_cable_is_never_the_accessory(sysfs):
  _add, cable = sysfs
  cable(False)
  assert not B.chestnut_cable()


def test_empty_looking_cable_keeps_the_stock_early_detection(sysfs):
  _add, cable = sysfs
  cable(True)
  assert B.chestnut_cable()
  cable(True, "dfp")
  assert B.chestnut_cable()


def test_phone_as_the_host_is_not_the_accessory(sysfs):
  _add, cable = sysfs
  cable(True, "ufp")
  assert not B.chestnut_cable()


def test_phone_enumerated_as_a_device_is_not_the_accessory(sysfs):
  add, cable = sysfs
  cable(True, "dfp")
  add("1-1", 0x05AC, 0x12A8)
  assert not B.chestnut_cable()


@pytest.mark.parametrize("ids", usb.CHESTNUT_USB_IDS + usb.CHESTNUT_ROM_USB_IDS)
def test_the_accessory_or_its_bootloader_still_counts(sysfs, ids):
  add, cable = sysfs
  cable(True, "dfp")
  add("1-1", *ids)
  assert B.chestnut_cable()


def test_devices_on_another_controller_are_ignored(sysfs):
  add, cable = sysfs
  cable(True)
  add("2-1", 0x05AC, 0x12A8, ctrl="other.ssusb")
  assert B.chestnut_cable()


def test_modeld_and_the_model_selector_use_the_same_check():
  from pathlib import Path
  root = Path(B.__file__).resolve().parents[1]
  modeld = (root / "selfdrive/modeld/modeld.py").read_text()
  launcher = (root / "common/bogpilot_models/launcher.py").read_text()
  assert "chestnut_present() or (chestnut_cable() and not jetlink_adapter.link_on())" in modeld and "cable_connected()" not in modeld
  assert "m.chestnut_present() or (m.chestnut_cable() and not jetlink_mode)" in launcher and "cable_connected()" not in launcher
