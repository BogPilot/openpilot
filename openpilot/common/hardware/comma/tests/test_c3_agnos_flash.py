"""agnos.py on the comma 3 branch, end to end against fake partitions, downloads and abctl.

Each partition is a regular file under a temp by-partlabel dir; downloads are
served from memory as .xz; abctl is the scripted FakeAbctl. Nothing touches a
real device.
"""
import hashlib
import json
import lzma
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
  from . import c3_testutil
  from .fake_abctl import FakeAbctl, good, HALF_APPLIED
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil
  from fake_abctl import FakeAbctl, good, HALF_APPLIED

agnos = c3_testutil.load("agnos")
NAMES = agnos.c3_manifest.PINNED_ORDER
BLOCK = 4096


def sha(b):
  return hashlib.sha256(b).hexdigest()


def sparse_image(blocks):
  """Android sparse image: list of ('raw', bytes) / ('fill', 4-byte pattern, n_blocks)."""
  body, total = b"", 0
  for c in blocks:
    if c[0] == "raw":
      n = len(c[1]) // BLOCK
      body += struct.pack("<2H2I", 0xCAC1, 0, n, 12 + len(c[1])) + c[1]
    else:
      n = c[2]
      body += struct.pack("<2H2I", 0xCAC2, 0, n, 16) + c[1]
    total += n
  return struct.pack("<I4H4I", 0xed26ff3a, 1, 0, 28, 12, BLOCK, total, len(blocks), 0) + body


class FakeResponse:
  def __init__(self, data, fail_after=None):
    self.data, self.fail_after = data, fail_after

  def raise_for_status(self):
    pass

  def iter_content(self, chunk_size):
    sent = 0
    for i in range(0, len(self.data), 1000):
      if self.fail_after is not None and sent >= self.fail_after:
        raise RuntimeError("simulated power cut")
      yield self.data[i:i + 1000]
      sent += 1000


class FakeDevice:
  """A fake comma 3 running stock AGNOS 12.8 on slot _a."""

  def __init__(self, model=b"comma tici\x00", version="12.8", running="_a"):
    rnd = random.Random(1234)
    self.root = tempfile.mkdtemp(prefix="c3agnos_")
    self.parts = os.path.join(self.root, "by-partlabel")
    os.makedirs(self.parts)
    self.model = os.path.join(self.root, "model")
    with open(self.model, "wb") as f:
      f.write(model)
    self.version = os.path.join(self.root, "VERSION")
    with open(self.version, "w") as f:
      f.write(version + "\n")
    self.logs = os.path.join(self.root, "log")
    self.marker = os.path.join(self.root, "marker", "agnos_c3_swap_attempted")

    self.images, self.stream, self.rows = {}, {}, []
    for name in NAMES:
      if name == "system":
        raw1 = bytes(rnd.getrandbits(8) for _ in range(2 * BLOCK))
        stream = sparse_image([("raw", raw1), ("fill", b"\x00\x00\x00\x00", 2), ("fill", b"\x11\x22\x33\x44", 1)])
        img = raw1 + b"\x00" * (2 * BLOCK) + b"\x11\x22\x33\x44" * (BLOCK // 4)
      else:
        img = bytes(rnd.getrandbits(8) for _ in range(BLOCK + 100 * (len(name))))
        stream = img
      self.images[name], self.stream[name] = img, stream
      self.rows.append({"name": name, "url": f"fake://{name}", "hash": sha(stream), "hash_raw": sha(img),
                        "size": len(img), "sparse": name == "system", "full_check": name != "system", "has_ab": True})
    self.manifest = os.path.join(self.root, "agnos.json")
    with open(self.manifest, "w") as f:
      json.dump(self.rows, f)

    # running slot: stock abl/boot == the manifest's 12.8 abl/boot (as on a real stock comma 3); other images differ
    for name in NAMES:
      size = len(self.images[name])
      run = self.images[name] if name in ("abl", "boot") else bytes(rnd.getrandbits(8) for _ in range(size))
      self.write_part(f"{name}_a" if running == "_a" else f"{name}_b", run + b"\x00" * 4096)
      self.write_part(f"{name}_b" if running == "_a" else f"{name}_a", b"\xee" * (size + 4096))

    self.abctl = FakeAbctl(running, [good(1 if running == "_a" else 0)])
    self.downloads = []
    self.fail = {}

  def write_part(self, label, data):
    with open(os.path.join(self.parts, label), "wb") as f:
      f.write(data)

  def read_part(self, label):
    with open(os.path.join(self.parts, label), "rb") as f:
      return f.read()

  def slot_bytes(self, suffix):
    return {n: self.read_part(n + suffix) for n in NAMES}

  def fake_get(self, url, **kw):
    name = url[len("fake://"):]
    self.downloads.append(name)
    return FakeResponse(lzma.compress(self.stream[name]), self.fail.pop(name, None))

  def check_manifest(self, path):
    with open(path) as f:
      update = json.load(f)
    if update != self.rows:
      raise agnos.c3_manifest.C3ManifestError("not the pinned test manifest")
    return update

  def check_boot_chain(self, update):
    # stand-in for c3_manifest.check_boot_chain against this fake device's pinned rows
    pinned = {r["name"]: r["hash_raw"] for r in self.rows}
    got = {p.get("name"): p.get("hash_raw") for p in update}
    for name in agnos.c3_manifest.BOOT_CHAIN:
      if got.get(name) != pinned[name]:
        raise agnos.c3_manifest.C3ManifestError(f"{name} is not the comma 3 boot chain this branch runs")

  @staticmethod
  def image_urls(p):
    return [p["url"], *p.get("mirror_urls", [])]

  def patches(self):
    rows = {r["name"]: r for r in self.rows}
    return [mock.patch.object(agnos, "PARTLABEL_DIR", self.parts), mock.patch.object(agnos, "MODEL_PATH", self.model),
            mock.patch.object(agnos, "VERSION_PATH", self.version), mock.patch.object(agnos, "LOG_DIR", self.logs),
            mock.patch.object(agnos, "ABCTL_RUNNER", self.abctl), mock.patch.object(agnos, "CHECK_MANIFEST", self.check_manifest),
            mock.patch.object(agnos, "CHECK_BOOT_CHAIN", self.check_boot_chain),
            mock.patch.object(agnos, "IMAGE_URLS", self.image_urls),
            mock.patch.object(agnos, "STOCK_ABL_HASH", rows["abl"]["hash_raw"]),
            mock.patch.object(agnos, "STOCK_BOOT_HASH", rows["boot"]["hash_raw"]),
            mock.patch.object(agnos.requests, "get", self.fake_get),
            mock.patch.object(agnos.time, "sleep", lambda s: None),
            mock.patch.object(agnos, "SWAP_ATTEMPT_MARKER", self.marker),
            mock.patch.object(agnos.c3.time, "sleep", lambda s: None)]

  def __enter__(self):
    self._p = self.patches()
    for p in self._p:
      p.start()
    return self

  def __exit__(self, *a):
    for p in reversed(self._p):
      p.stop()

  def run(self, *args):
    return agnos.main(list(args) + [self.manifest])

  def log_text(self):
    out = ""
    if os.path.isdir(self.logs):
      for n in sorted(os.listdir(self.logs)):
        with open(os.path.join(self.logs, n)) as f:
          out += f.read()
    return out


class TestHappyPath(unittest.TestCase):
  def test_swap_flashes_inactive_slot_and_switches(self):
    with FakeDevice() as b:
      before_a = b.slot_bytes("_a")
      self.assertEqual(b.run("--swap"), 0)
      for name in NAMES:
        self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name], name)
      self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
      self.assertEqual(b.abctl.active_next, 1)
      self.assertEqual(b.abctl.unbootable, {1})
      self.assertEqual(b.abctl.count("--set_active"), 1)
      log = b.log_text()
      self.assertIn("preflight decision: flash", log)
      self.assertIn("read-back system slot 1: ok", log)
      self.assertIn("confirmed by abctl output", log)

  def test_rerun_after_success_is_a_no_op_download_wise(self):
    with FakeDevice() as b:
      self.assertEqual(agnos.flash_agnos_update(b.manifest, 1, agnos_logging()), None)
      first = list(b.downloads)
      agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertEqual(b.downloads, first, "already-flashed partitions are not downloaded again")

  def test_verify_after_flash_swaps(self):
    with FakeDevice() as b:
      agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertEqual(b.run("--verify"), 0)
      self.assertEqual(b.abctl.active_next, 1)


def agnos_logging():
  import logging
  return logging


class TestUntrustedAbctl(unittest.TestCase):
  def test_half_applied_set_active_does_not_count_and_is_bounded(self):
    with FakeDevice() as b:
      b.abctl.set_active_outputs = [HALF_APPLIED]
      self.assertEqual(b.run("--swap"), 2)
      self.assertIsNone(b.abctl.active_next)
      self.assertEqual(b.abctl.count("--set_active"), agnos.c3.SET_ACTIVE_MAX_TRIES)
      self.assertIn("Failed to locate primary xbl", b.log_text())
      self.assertIn("swap refused", b.log_text())

  def test_unreadable_boot_slot_refuses_before_any_write(self):
    with FakeDevice() as b:
      b.abctl.boot_slot_outputs = [(0, "")]
      before_b = b.slot_bytes("_b")
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual(b.slot_bytes("_b"), before_b)
      self.assertEqual(b.downloads, [])


class TestReadBack(unittest.TestCase):
  def test_corrupt_small_image_fails_verify(self):
    with FakeDevice() as b:
      agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      data = bytearray(b.read_part("abl_b"))
      data[10] ^= 0xff
      b.write_part("abl_b", bytes(data))
      self.assertEqual(b.run("--verify"), 1)
      self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_corrupt_system_byte_is_caught_by_full_readback_before_set_active(self):
    with FakeDevice() as b:
      agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      data = bytearray(b.read_part("system_b"))
      data[5] ^= 0xff  # the 64-byte trailer still says "flashed"
      b.write_part("system_b", bytes(data))
      self.assertEqual(b.run("--verify"), 2)
      self.assertEqual(b.abctl.count("--set_active"), 0)
      self.assertIn("read-back system slot 1: MISMATCH", b.log_text())


class TestInterruption(unittest.TestCase):
  def test_power_cut_mid_system_write_then_resume(self):
    with FakeDevice() as b:
      before_a = b.slot_bytes("_a")
      b.fail["system"] = 3000
      with self.assertRaises(RuntimeError):
        agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertEqual(b.slot_bytes("_a"), before_a)
      self.assertEqual(b.abctl.count("--set_active"), 0)
      self.assertEqual(b.run("--verify"), 1, "half-written slot must not verify")

      b.downloads.clear()
      self.assertEqual(b.run("--swap"), 0)
      self.assertEqual(b.downloads, ["system"], "only the interrupted partition is downloaded again")
      self.assertEqual(b.slot_bytes("_a"), before_a)
      self.assertEqual(b.abctl.active_next, 1)


class TestRefusals(unittest.TestCase):
  def assert_refused(self, b, *args):
    before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
    self.assertEqual(b.run(*(args or ("--swap",))), 2)
    self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before, "no partition may change")
    self.assertEqual(b.downloads, [])
    self.assertEqual(b.abctl.count("--set_unbootable"), 0)
    self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_not_a_comma_3(self):
    for model in (b"comma tizi\x00", b"comma mici\x00", b""):
      with FakeDevice(model=model) as b:
        self.assert_refused(b)
        self.assert_refused(b, "--verify")

  def test_background_updater_path_refuses_non_tici(self):
    # updated.py calls flash_agnos_update() directly, without --verify first
    with FakeDevice(model=b"comma tizi\x00") as b:
      before = b.slot_bytes("_b")
      with self.assertRaises(agnos.c3.C3SafetyError):
        agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertEqual(b.slot_bytes("_b"), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)

  def test_unreadable_start_is_refused(self):
    # an unreadable /VERSION is never guessed (any readable version, older or newer, may start; see test_c3_agnos_any_start)
    for version in ("", "garbage", "20.5.1-rc1", "v19.9"):
      with FakeDevice(version=version) as b:
        self.assert_refused(b)
        self.assertFalse(os.path.exists(b.marker))

  def test_running_boot_that_is_not_stock_still_flashes_only_the_inactive_slot(self):
    with FakeDevice() as b:
      b.write_part("boot_a", b"\x01" * (len(b.images["boot"]) + 4096))
      before_a = b.slot_bytes("_a")
      self.assertEqual(b.run("--swap"), 0)
      self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
      self.assertEqual(b.read_part("boot_b")[:len(b.images["boot"])], b.images["boot"])

  def test_manifest_not_pinned(self):
    with FakeDevice() as b:
      rows = json.load(open(b.manifest))
      rows[2]["hash_raw"] = "0" * 64
      with open(b.manifest, "w") as f:
        json.dump(rows, f)
      self.assert_refused(b)

  def test_missing_partition_node_is_not_created(self):
    with FakeDevice() as b:
      os.rename(os.path.join(b.parts, "devcfg_b"), os.path.join(b.root, "devcfg_b.moved"))
      with self.assertRaises(FileNotFoundError):
        agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertFalse(os.path.exists(os.path.join(b.parts, "devcfg_b")))
      self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_already_composed_device_writes_nothing(self):
    with FakeDevice(version="18.4") as b:
      before = b.slot_bytes("_b")
      agnos.flash_agnos_update(b.manifest, 1, agnos_logging())
      self.assertEqual(b.slot_bytes("_b"), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)


class TestImports(unittest.TestCase):
  def test_flash_path_imports_without_openpilot_or_serial(self):
    blocker = ("import sys, importlib.abc\n"
               "BLOCK = {'serial', 'Crypto', 'lpa', 'capnp', 'zmq', 'cereal', 'openpilot', 'smbus2', 'numpy'}\n"
               "class B(importlib.abc.MetaPathFinder):\n"
               "  def find_spec(self, name, path, target=None):\n"
               "    if name.split('.')[0] in BLOCK: raise ImportError('blocked ' + name)\n"
               "sys.meta_path.insert(0, B())\n"
               "import importlib.util\n"
               f"spec = importlib.util.spec_from_file_location('agnos', {os.path.join(c3_testutil.COMMA_DIR, 'agnos.py')!r})\n"
               "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
               "print('imported', sorted(k for k in sys.modules if k.split('.')[0] in BLOCK))\n")
    out = subprocess.run([sys.executable, "-W", "ignore", "-c", blocker], capture_output=True, text=True, timeout=60)
    self.assertEqual(out.returncode, 0, out.stderr)
    self.assertIn("imported []", out.stdout)


if __name__ == "__main__":
  unittest.main()
