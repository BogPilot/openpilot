#!/usr/bin/env python3
"""panda_tici python package: identity gate, firmware check, flash and DFU recovery, all against mocks."""
import re
import struct
import unittest
from pathlib import Path

from f4_fakes import REPO, VERSION, FakePanda, FakeST, connected, dfu_device, local_images
from panda_tici.python import FirmwareError, Panda, PandaFirmwareMismatch, PandaRefused, constants, firmware, flasher_problems

REFUSED_HW = (0, 1, 3, 5, 7, 8, 9, 10, 11, 255)


class TestIdentityGate(unittest.TestCase):
  def test_refuses_every_other_hw_type_without_writing(self):
    for hw in REFUSED_HW:
      for bootstub in (False, True):
        with self.subTest(hw=hw, bootstub=bootstub):
          f = FakePanda(hw_type=hw, bootstub=bootstub)
          with connected(f), self.assertRaises(PandaRefused) as cm:
            Panda()
          self.assertNotIsInstance(cm.exception, PandaFirmwareMismatch)
          self.assertEqual(cm.exception.hw_type, hw)
          self.assertEqual(f.control_writes, [])
          self.assertEqual(f.bulk_writes, [])
          self.assertTrue(f.closed)

  def test_refuses_malformed_hw_reply(self):
    for reply in (b'', b'\x06\x00', b'\xff\x00\xc1\x3e\xde\xad\xd0\x0d'):
      f = FakePanda(hw_reply=reply)
      with connected(f), self.assertRaises(PandaRefused):
        Panda()
      self.assertEqual(f.control_writes, [])

  def test_refuses_other_packet_versions(self):
    for versions in ((17, 4, 5), (16, 0, 5), (16, 4, 4), (16, 4), ()):
      f = FakePanda(versions=versions)
      with connected(f), self.assertRaises(PandaFirmwareMismatch) as cm:
        Panda()
      self.assertEqual(cm.exception.hw_type, 6)
      self.assertEqual(f.control_writes, [])

  def test_refuses_unknown_product_id(self):
    f = FakePanda()
    with mock_connect(f, 0xDDCF), self.assertRaises(PandaRefused):
      Panda()
    self.assertEqual(f.control_writes, [])

  def test_accepts_dos(self):
    with connected(FakePanda()):
      p = Panda()
    self.assertTrue(p.is_internal())
    self.assertEqual(p.get_type(), b'\x06')
    self.assertEqual(p.get_mcu_type(), 'F4')


def mock_connect(fake, pid):
  from unittest import mock
  from panda_tici.python import panda as panda_mod
  return mock.patch.object(panda_mod, 'usb_connect', return_value=(fake, 'S', pid))


class TestFirmwareCheck(unittest.TestCase):
  def test_up_to_date_needs_signature_and_version(self):
    with local_images():
      for sig, ver, expected in ((b'S' * 128, VERSION, True), (b'T' * 128, VERSION, False),
                                 (b'S' * 128, VERSION.replace('-c-', '-d-'), False)):
        with self.subTest(sig=sig[:1], ver=ver), connected(FakePanda(signature=sig, version=ver)):
          self.assertEqual(Panda().up_to_date(), expected)

  def test_bootstub_is_never_up_to_date(self):
    with local_images(), connected(FakePanda(bootstub=True)):
      self.assertFalse(Panda().up_to_date())

  def test_missing_or_bad_local_files_mean_out_of_date(self):
    for kw in ({'app_len': 0}, {'version': None}, {'version': 'not-a-version'}):
      with self.subTest(**{k: str(v) for k, v in kw.items()}), local_images(**kw), connected(FakePanda()):
        self.assertFalse(Panda().up_to_date())

  def test_version_format_matches_build_identity(self):
    import importlib.util
    spec = importlib.util.spec_from_file_location('bif4', REPO / 'panda_tici' / 'build_identity_f4.py')
    bif4 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bif4)
    version = bif4.firmware_version(REPO)
    self.assertTrue(firmware.valid_version(version), version)
    self.assertTrue(firmware.valid_version(bif4.firmware_version(REPO, 'DEV', 'RELEASE')))
    self.assertFalse(firmware.valid_version(version + 'x'))

  def test_health_matches_firmware_struct(self):
    text = (REPO / 'panda_tici' / 'board' / 'health.h').read_text()
    body = re.search(r'struct __attribute__\(\(packed\)\) health_t \{(.*?)\};', text, re.S).group(1)
    fields = re.findall(r'(uint8_t|uint16_t|uint32_t|float)\s+(\w+);', body)
    fmt = '<' + ''.join({'uint8_t': 'B', 'uint16_t': 'H', 'uint32_t': 'I', 'float': 'f'}[t] for t, _ in fields)
    self.assertEqual(fmt, constants.HEALTH_FORMAT)
    self.assertEqual([n.removesuffix('_pkt') if hasattr(n, 'removesuffix') else re.sub('_pkt$', '', n) for _, n in fields],
                     list(constants.HEALTH_FIELDS))
    self.assertEqual(struct.calcsize(fmt), constants.HEALTH_SIZE)

  def test_health_parse_and_length(self):
    raw = bytearray(constants.HEALTH_SIZE)
    raw[41] = 1  # heartbeat_lost
    with connected(FakePanda(health=bytes(raw))):
      self.assertEqual(Panda().health()['heartbeat_lost'], 1)
    for n in (57, 59, 64):
      with connected(FakePanda(health=bytes(n))), self.assertRaises(RuntimeError):
        Panda().health()


class TestFlash(unittest.TestCase):
  def test_flash_from_bootstub(self):
    app_len = 70000
    with local_images(app_len=app_len) as paths:
      code = Path(paths['panda.bin.signed']).read_bytes()
      boot, after = FakePanda(bootstub=True), FakePanda(signature=b'S' * 128)
      with connected(boot, after):
        Panda().flash()
    last = firmware.app_last_sector(len(code))
    self.assertEqual(last, 4)  # 0xC000 (sectors 1-3) < 70128 bytes <= 0x1C000 (sector 4)
    self.assertEqual(boot.control_writes, [(0xb1, 0)] + [(0xb2, i) for i in range(1, last + 1)] + [(0xd8, 0)])
    self.assertEqual(b''.join(d for _, d in boot.bulk_writes), code)
    self.assertTrue(all(ep == 2 and len(d) <= 0x10 for ep, d in boot.bulk_writes))

  def test_flash_from_app_goes_through_bootstub(self):
    with local_images():
      app, boot, after = FakePanda(signature=b'T' * 128), FakePanda(bootstub=True), FakePanda()
      with connected(app, boot, after):
        Panda().flash()
    self.assertEqual(app.control_writes, [(0xd1, 1)])
    self.assertEqual(app.flash_writes(), [])
    self.assertTrue(boot.flash_writes())

  def test_up_to_date_app_is_not_rewritten(self):
    with local_images():
      app = FakePanda()
      with connected(app):
        Panda().flash()
    self.assertEqual(app.control_writes, [])

  def test_flash_refused_if_identity_changes(self):
    with local_images():
      f = FakePanda(bootstub=True)
      with connected(f):
        p = Panda()
        f.hw_reply = b'\x07'
        with self.assertRaises(PandaRefused):
          p.flash()
    self.assertEqual(f.control_writes, [])
    self.assertEqual(f.bulk_writes, [])

  def test_flash_refused_if_bootstub_is_not_dos(self):
    for hw in REFUSED_HW:
      with self.subTest(hw=hw), local_images():
        app, boot = FakePanda(signature=b'T' * 128), FakePanda(hw_type=hw, bootstub=True)
        with connected(app, boot), self.assertRaises(PandaRefused):
          Panda().flash()
        self.assertEqual(boot.control_writes, [])
        self.assertEqual(boot.bulk_writes, [])
        self.assertEqual(app.flash_writes(), [])

  def test_flash_refused_for_oversized_or_tiny_image(self):
    for size in (constants.APP_MAX_BYTES, constants.APP_MAX_BYTES + 1, 100):
      with self.subTest(size=size):
        f = FakePanda(bootstub=True)
        with connected(f), self.assertRaises(FirmwareError):
          Panda().flash(code=b'\x00' * size)
        self.assertEqual(f.control_writes, [])
        self.assertEqual(f.bulk_writes, [])

  def test_largest_app_reaches_sector_6_only(self):
    self.assertEqual(firmware.app_last_sector(constants.APP_MAX_BYTES - 1), 6)
    self.assertEqual(firmware.app_last_sector(constants.APP_MAX_BYTES), 7)
    self.assertEqual(constants.APP_MAX_BYTES, 0x5C000)


class TestRecover(unittest.TestCase):
  def run_recover(self, st, devices=('DFU0',), images=None, **kw):
    with local_images(**(images or {})), dfu_device(st, devices) as d:
      d.recover(**kw)

  def assert_refused(self, st, **kw):
    with self.assertRaises(PandaRefused):
      self.run_recover(st, **kw)
    self.assertEqual(st.calls, [])

  def test_recover_writes_bootstub(self):
    st = FakeST()
    self.run_recover(st, host_is_comma3=lambda: True)
    self.assertEqual(st.calls, [('clear_status',)] + [('erase', i) for i in range(16)] +
                     [('program', 0x08000000, 12000), ('jump', 0x08000000)])

  def test_refused_off_comma3_or_unknown_host(self):
    self.assert_refused(FakeST(), host_is_comma3=lambda: False)
    self.assert_refused(FakeST(), host_is_comma3=lambda: (_ for _ in ()).throw(OSError('x')))

  def test_default_host_check_fails_closed(self):
    # the device identity module is not importable on this host: refuse
    self.assert_refused(FakeST())

  def test_refused_if_panda_last_reported_other_hw(self):
    for hw in REFUSED_HW:
      with self.subTest(hw=hw):
        self.assert_refused(FakeST(), host_is_comma3=lambda: True, hw_type_seen=hw)

  def test_refused_for_h7_or_unknown_flash_layout(self):
    for layout in ('08*128Kg', None, '04*016Kg,01*064Kg,007*128Kg'):
      with self.subTest(layout=layout):
        self.assert_refused(FakeST(layout=layout), host_is_comma3=lambda: True)

  def test_refused_with_zero_or_several_dfu_devices(self):
    for devices in ((), ('A', 'B')):
      self.assert_refused(FakeST(), devices=devices, host_is_comma3=lambda: True)

  def test_refused_for_bad_images(self):
    for images in ({'bootstub_len': 0x4001}, {'app_len': 0}, {'version': None}):
      with self.subTest(images=str(images)):
        st = FakeST()
        with self.assertRaises((PandaRefused, OSError)):
          self.run_recover(st, images=images, host_is_comma3=lambda: True)
        self.assertEqual(st.calls, [])

  def test_flash_layout_parse(self):
    from panda_tici.python.usb import flash_layout
    self.assertEqual(flash_layout('@Internal Flash  /0x08000000/04*016Kg,01*064Kg,011*128Kg'), constants.DFU_FLASH_LAYOUT)
    self.assertIsNone(flash_layout('@Option Bytes  /0x1FFFC000/01*016 e'))
    self.assertIsNone(flash_layout('@Internal Flash  /0x08020000/04*016Kg'))
    self.assertIsNone(flash_layout(None))


class TestSelfCheck(unittest.TestCase):
  def test_clean_images_pass(self):
    with local_images():
      self.assertEqual(flasher_problems(), [])

  def test_problems_reported(self):
    for kw in ({'app_len': 0}, {'bootstub_len': 0}, {'version': None}, {'app_len': constants.APP_MAX_BYTES}):
      with self.subTest(**{k: str(v) for k, v in kw.items()}), local_images(**kw):
        self.assertTrue(flasher_problems())


if __name__ == '__main__':
  unittest.main()
