"""agnos.py on the comma 3 branch: download retries rotate through a partition's URLs, ten tries per partition, and the
boot chain check refuses any bootloader but the pinned comma 3 one before anything is written.

Uses the fake device of test_c3_agnos_flash (temp partitions, in-memory downloads, scripted abctl)."""
import json
import logging
import lzma
import os
import unittest
from unittest import mock

try:
  from . import c3_testutil
  from .test_c3_agnos_flash import FakeDevice, FakeResponse, agnos
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil
  from test_c3_agnos_flash import FakeDevice, FakeResponse, agnos

manifest_mod = agnos.c3_manifest
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../.."))
COMMITTED = os.path.join(REPO, "openpilot/common/hardware/comma/agnos.json")
FIXTURE_18_4 = os.path.join(os.path.dirname(__file__), "fixtures/agnos_18.4_commaai_c87f6136.json")


def log():
  return logging.getLogger("c3_agnos_retry_test")


class Downloads:
  """requests.get stand-in: records every URL, fails the ones in plan[url] (a list of failures, consumed in order)."""

  def __init__(self, b, plan=None):
    self.b, self.plan, self.urls = b, plan or {}, []

  def __call__(self, url, **kw):
    self.urls.append(url)
    name = url[len("fake://"):].split("@")[0]
    todo = self.plan.get(url)
    if todo:
      kind = todo.pop(0)
      if kind == "conn":
        raise agnos.requests.exceptions.ConnectionError("simulated network error")
      if kind == "corrupt":
        data = bytearray(self.b.stream[name])
        data[len(data) // 2] ^= 0xff
        return FakeResponse(lzma.compress(bytes(data)))
      if kind == "badxz":
        return FakeResponse(b"\xfd7zXZ\x00 not really xz")
    return FakeResponse(lzma.compress(self.b.stream[name]))


def with_mirrors(b, name, mirrors):
  for row in b.rows:
    if row["name"] == name:
      row["mirror_urls"] = list(mirrors)
  with open(b.manifest, "w") as f:
    json.dump(b.rows, f)


class TestDownloadRetries(unittest.TestCase):
  def test_constants(self):
    self.assertEqual(agnos.DOWNLOAD_TRIES, 10)
    self.assertEqual(agnos.DOWNLOAD_RETRY_DELAY_S, 10)

  def test_network_errors_are_retried_then_flash_succeeds(self):
    with FakeDevice() as b:
      dl = Downloads(b, {"fake://abl": ["conn", "conn"]})
      sleeps = []
      with mock.patch.object(agnos.requests, "get", dl), mock.patch.object(agnos.time, "sleep", sleeps.append):
        agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(dl.urls.count("fake://abl"), 3)
      self.assertEqual(sleeps, [10, 10])  # one URL: a wait after every failed try
      self.assertEqual(b.read_part("abl_b")[:len(b.images["abl"])], b.images["abl"])
      self.assertIn("download of abl from fake://abl failed (try 1/10)", b.log_text())

  def test_corrupt_download_and_bad_xz_are_retried(self):
    with FakeDevice() as b:
      dl = Downloads(b, {"fake://boot": ["corrupt", "badxz"]})
      with mock.patch.object(agnos.requests, "get", dl):
        agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(dl.urls.count("fake://boot"), 3)
      self.assertEqual(b.run("--verify"), 0)  # the retried image verifies and the slot switch is allowed

  def test_ten_tries_then_this_try_ends_with_the_target_unbootable(self):
    with FakeDevice() as b:
      dl = Downloads(b, {"fake://system": ["conn"] * 50})
      sleeps = []
      with mock.patch.object(agnos.requests, "get", dl), mock.patch.object(agnos.time, "sleep", sleeps.append):
        with self.assertRaisesRegex(Exception, "Maximum retries exceeded"):
          agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(dl.urls.count("fake://system"), 10)
      self.assertEqual(len(sleeps), 9)  # no wait after the last try
      self.assertEqual(b.abctl.count("--set_unbootable"), 1)
      self.assertEqual(b.abctl.count("--set_active"), 0)
      self.assertIn("10 download tries failed", b.log_text())

  def test_swap_after_failed_downloads_never_switches_slots(self):
    with FakeDevice() as b:
      dl = Downloads(b, {"fake://system": ["conn"] * 100})
      with mock.patch.object(agnos.requests, "get", dl):
        with self.assertRaises(Exception):
          b.run("--swap")
      self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_mirrors_rotate_and_wait_after_each_pass(self):
    with FakeDevice() as b:
      with_mirrors(b, "aop", ["fake://aop@m1", "fake://aop@m2"])
      dl = Downloads(b, {"fake://aop": ["conn", "conn"], "fake://aop@m1": ["conn", "conn"], "fake://aop@m2": ["conn"]})
      sleeps = []
      with mock.patch.object(agnos.requests, "get", dl), mock.patch.object(agnos.time, "sleep", sleeps.append):
        agnos.flash_agnos_update(b.manifest, 1, log())
      tried = [u for u in dl.urls if u.startswith("fake://aop")]
      self.assertEqual(tried, ["fake://aop", "fake://aop@m1", "fake://aop@m2", "fake://aop", "fake://aop@m1",
                               "fake://aop@m2"])
      self.assertEqual(sleeps, [10])  # one wait, after the first full pass

  def test_mirrors_ten_tries_in_total(self):
    with FakeDevice() as b:
      with_mirrors(b, "aop", ["fake://aop@m1", "fake://aop@m2"])
      dl = Downloads(b, {u: ["conn"] * 20 for u in ("fake://aop", "fake://aop@m1", "fake://aop@m2")})
      sleeps = []
      with mock.patch.object(agnos.requests, "get", dl), mock.patch.object(agnos.time, "sleep", sleeps.append):
        with self.assertRaises(Exception):
          agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(len([u for u in dl.urls if u.startswith("fake://aop")]), 10)
      self.assertEqual(len(sleeps), 3)  # after tries 3, 6 and 9

  def test_safety_refusal_is_not_retried(self):
    with FakeDevice() as b:
      dl = Downloads(b)
      calls = []

      def refuse(target, runner):
        calls.append(target)
        raise agnos.c3.C3SafetyError("target became the running slot")

      with mock.patch.object(agnos.requests, "get", dl), mock.patch.object(agnos.c3, "require_inactive", refuse):
        with self.assertRaises(agnos.c3.C3SafetyError):
          agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(len(calls), 1)
      self.assertEqual(dl.urls, [])


class TestBootChainRefusal(unittest.TestCase):
  def test_other_abl_is_refused_before_any_write(self):
    with FakeDevice() as b:
      before = {n: b.read_part(n) for n in os.listdir(b.parts)}
      pinned = {r["name"]: r["hash_raw"] for r in b.rows}

      def strict(update):
        # the real check against this fake device's pins, with a different abl offered by the manifest
        for name in manifest_mod.BOOT_CHAIN:
          got = next(p["hash_raw"] for p in update if p["name"] == name)
          if got != pinned[name]:
            raise manifest_mod.C3ManifestError(f"{name} is not the comma 3 boot chain this branch runs")

      b.rows[2]["hash_raw"] = "0" * 64  # abl
      with open(b.manifest, "w") as f:
        json.dump(b.rows, f)
      dl = Downloads(b)
      with mock.patch.object(agnos, "CHECK_BOOT_CHAIN", strict), mock.patch.object(agnos.requests, "get", dl):
        self.assertEqual(b.run("--swap"), 2)
      self.assertEqual(dl.urls, [])
      self.assertEqual({n: b.read_part(n) for n in os.listdir(b.parts)}, before)
      self.assertEqual(b.abctl.count("--set_unbootable") + b.abctl.count("--set_active"), 0)

  def test_flash_path_calls_the_boot_chain_check(self):
    with FakeDevice() as b:
      seen = []
      with mock.patch.object(agnos, "CHECK_BOOT_CHAIN", lambda u: seen.append(len(u))):
        agnos.flash_agnos_update(b.manifest, 1, log())
      self.assertEqual(seen, [len(b.rows)])
    self.assertIs(agnos.CHECK_BOOT_CHAIN, manifest_mod.check_boot_chain)
    self.assertIs(agnos.IMAGE_URLS, manifest_mod.image_urls)


class TestManifestChecks(unittest.TestCase):
  def setUp(self):
    with open(COMMITTED) as f:
      self.rows = json.load(f)

  def test_committed_manifest_passes_and_runs_the_12_8_boot_chain(self):
    manifest_mod.check_manifest(self.rows)
    manifest_mod.check_boot_chain(self.rows)
    rows = {r["name"]: r for r in self.rows}
    self.assertEqual(rows["abl"]["hash_raw"], manifest_mod.STOCK_TICI_ABL_HASH)
    self.assertEqual(rows["boot"]["hash_raw"], manifest_mod.STOCK_TICI_BOOT_HASH)
    self.assertEqual(manifest_mod.BOOT_CHAIN, ("xbl", "xbl_config", "abl", "aop", "devcfg", "boot"))

  def test_stock_18_4_bootloader_is_refused(self):
    with open(FIXTURE_18_4) as f:
      stock = json.load(f)
    with self.assertRaisesRegex(manifest_mod.C3ManifestError, "abl .* is not the comma 3 boot chain"):
      manifest_mod.check_boot_chain(stock)
    with self.assertRaises(manifest_mod.C3ManifestError):
      manifest_mod.check_manifest(stock)

  def test_any_changed_boot_chain_row_is_refused(self):
    for name in manifest_mod.BOOT_CHAIN:
      rows = json.loads(json.dumps(self.rows))
      next(r for r in rows if r["name"] == name)["hash_raw"] = "ab" * 32
      with self.assertRaisesRegex(manifest_mod.C3ManifestError, name):
        manifest_mod.check_boot_chain(rows)
      rows = [r for r in json.loads(json.dumps(self.rows)) if r["name"] != name]
      with self.assertRaisesRegex(manifest_mod.C3ManifestError, f"{name} missing"):
        manifest_mod.check_boot_chain(rows)

  def test_only_official_hosts(self):
    self.assertEqual(manifest_mod.OFFICIAL_IMAGE_HOSTS, ("https://commadist.azureedge.net/agnosupdate/",))
    hosts = set()
    for r in self.rows:
      self.assertNotIn("mirror_urls", r)  # one official host today: the rotation has a single entry
      urls = manifest_mod.image_urls(r)
      self.assertEqual(urls, [r["url"]])
      hosts.update(u.split("/")[2] for u in urls)
    self.assertEqual(hosts, {"commadist.azureedge.net"})

  def test_mirror_on_the_official_host_is_accepted(self):
    r = dict(self.rows[0])
    m = manifest_mod.CDN + "copy/" + os.path.basename(r["url"])
    r["mirror_urls"] = [m, m]
    self.assertEqual(manifest_mod.image_urls(r), [r["url"], m])

  def test_other_hosts_are_refused(self):
    for bad in ("https://example.com/agnosupdate/x-{h}.img.xz", "http://commadist.azureedge.net/agnosupdate/x-{h}.img.xz",
                "https://commadist.azureedge.net.evil.example/agnosupdate/x-{h}.img.xz",
                "https://commadist.azureedge.net/agnosupdate/other.img.xz", 7):
      r = dict(self.rows[0])
      r["mirror_urls"] = [bad.format(h=r["hash_raw"]) if isinstance(bad, str) else bad]
      with self.assertRaises(manifest_mod.C3ManifestError, msg=str(bad)):
        manifest_mod.image_urls(r)
      rows = json.loads(json.dumps(self.rows))
      rows[0]["mirror_urls"] = r["mirror_urls"]
      with self.assertRaises(manifest_mod.C3ManifestError):
        manifest_mod.check_manifest(rows)
    r = dict(self.rows[0])
    r["mirror_urls"] = "https://commadist.azureedge.net/agnosupdate/"
    with self.assertRaises(manifest_mod.C3ManifestError):
      manifest_mod.image_urls(r)


if __name__ == "__main__":
  unittest.main()
