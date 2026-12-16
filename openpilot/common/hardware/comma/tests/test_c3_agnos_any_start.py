"""A comma 3 on any AGNOS that booted, earlier or newer than 18.4, installs the pinned comma 3 set (18.4 system, 12.8
abl and boot), with one recorded swap attempt. Every other
device is still refused.

Host tests against fake partitions, downloads and abctl. Nothing touches a real device."""
import os
import unittest

try:
  from . import test_c3_agnos_flash as base
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import test_c3_agnos_flash as base

agnos = base.agnos
EARLIER = ("9.1", "10.1", "12.6", "12.7")
NEWER = ("18.5", "19.9", "20", "20.5.1")


class EarlierDevice(base.FakeDevice):
  """A fake comma 3 whose running slot holds an earlier AGNOS: abl and boot are not the stock 12.8 pair."""

  def __init__(self, version="10.1", running="_a", model=b"comma tici\x00"):
    super().__init__(model=model, version=version, running=running)
    for name in ("abl", "boot"):
      self.write_part(f"{name}{running}", b"\x5a" * (len(self.images[name]) + 4096))


class TestEarlierStart(unittest.TestCase):
  def test_earlier_agnos_flashes_the_pinned_set_to_the_inactive_slot_once(self):
    for version in EARLIER:
      with EarlierDevice(version=version) as b:
        before_a = b.slot_bytes("_a")
        self.assertEqual(b.run("--swap"), 0, version)
        for name in base.NAMES:
          self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name], name)
        self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
        self.assertEqual(b.abctl.active_next, 1)
        self.assertEqual(b.abctl.count("--set_active"), 1)
        self.assertTrue(os.path.exists(b.marker))
        self.assertIn("preflight decision: flash", b.log_text())
        self.assertIn("swap attempt recorded", b.log_text())

  def test_newer_agnos_is_downgraded_to_the_pinned_set_once(self):
    for version in NEWER:
      with EarlierDevice(version=version) as b:
        before_a = b.slot_bytes("_a")
        self.assertEqual(b.run("--swap"), 0, version)
        for name in base.NAMES:
          self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name], name)
        self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
        self.assertEqual(b.abctl.active_next, 1)
        self.assertEqual(b.abctl.count("--set_active"), 1)
        self.assertTrue(os.path.exists(b.marker))
        self.assertIn("preflight decision: flash", b.log_text())

  def test_after_a_fallback_from_a_newer_agnos_nothing_flashes_again(self):
    with EarlierDevice(version="20.5.1") as b:
      self.assertEqual(b.run("--swap"), 0)
      b.downloads.clear()
      before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
      self.assertEqual(b.downloads, [])

  def test_running_slot_b_flashes_slot_a(self):
    with EarlierDevice(running="_b") as b:
      before_b = b.slot_bytes("_b")
      self.assertEqual(b.run("--swap"), 0)
      self.assertEqual(b.slot_bytes("_b"), before_b)
      self.assertEqual(b.abctl.active_next, 0)

  def test_stock_12_8_records_the_attempt_too(self):
    with base.FakeDevice() as b:
      self.assertEqual(b.run("--swap"), 0)
      self.assertTrue(os.path.exists(b.marker))

  def test_after_a_fallback_the_old_slot_does_not_flash_or_swap_again(self):
    for device in (EarlierDevice, base.FakeDevice):
      with device() as b:
        self.assertEqual(b.run("--swap"), 0)
        # the new slot did not boot: the device is back on _a, with the record left on /data
        b.downloads.clear()
        before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
        calls = len(b.abctl.calls)
        self.assertEqual(b.run("--swap"), 2)
        self.assertEqual(b.run(), 2)
        self.assertNotEqual(b.run("--verify"), 0, "never a reboot-worthy result after a recorded attempt")
        with self.assertRaises(agnos.c3.C3SafetyError):
          agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
        self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
        self.assertEqual(b.downloads, [])
        self.assertEqual([c[0] for c in b.abctl.calls[calls:] if c[0] in ("--set_active", "--set_unbootable")], [])

  def test_record_present_before_flash_writes_nothing(self):
    with EarlierDevice() as b:
      os.makedirs(os.path.dirname(b.marker))
      open(b.marker, "w").close()
      before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)
      self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_already_composed_comma_3_writes_nothing_and_ignores_a_record(self):
    with EarlierDevice(version="18.4") as b:
      for name in ("abl", "boot"):
        b.write_part(f"{name}_a", b.images[name] + b"\x00" * 4096)
      os.makedirs(os.path.dirname(b.marker))
      open(b.marker, "w").close()
      before = b.slot_bytes("_b")
      agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
      self.assertEqual(b.slot_bytes("_b"), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)


class TestOnlyAComma3(unittest.TestCase):
  def test_comma_3x_and_others_on_an_earlier_agnos_are_refused(self):
    for model in (b"comma tizi\x00", b"comma mici\x00", b"", b"comma tici2", b"Comma Tici"):
      for version in ("10.1", "12.8", "18.4", "19.9", "20.5.1"):
        with EarlierDevice(version=version, model=model) as b:
          before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
          self.assertEqual(b.run("--swap"), 2, (model, version))
          self.assertNotEqual(b.run("--verify"), 0)
          with self.assertRaises(agnos.c3.C3SafetyError):
            agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
          self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
          self.assertEqual(b.downloads, [])
          self.assertEqual(b.abctl.count("--set_unbootable"), 0)
          self.assertEqual(b.abctl.count("--set_active"), 0)
          self.assertFalse(os.path.exists(b.marker))

  def test_no_comma_3x_allowance_in_the_flash_path(self):
    self.assertFalse(hasattr(agnos.c3, "TIZI_TEST_BRANCH"))
    self.assertFalse(hasattr(agnos.c3, "require_supported"))
    self.assertEqual(agnos.c3.TICI_MODEL, "comma tici")


if __name__ == "__main__":
  unittest.main()
