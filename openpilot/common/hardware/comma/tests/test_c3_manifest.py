"""Pins the comma 3 composed AGNOS manifest against comma's published manifests."""
import copy
import hashlib
import json
import os
import unittest

try:
  from . import c3_testutil
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil

m = c3_testutil.load("c3_manifest")

HERE = os.path.dirname(os.path.abspath(__file__))
COMMA = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
REPO = os.path.abspath(os.path.join(COMMA, "../../../.."))


def sha256(path):
  with open(path, "rb") as f:
    return hashlib.sha256(f.read()).hexdigest()


def load(path):
  with open(path) as f:
    return json.load(f)


AGNOS_18_4 = os.path.join(FIX, "agnos_18.4_commaai_c87f6136.json")
AGNOS_12_8 = os.path.join(FIX, "agnos_12.8_release-tici_551d0884.json")
ALL_18_4 = os.path.join(FIX, "all-partitions_18.4_commaai_c87f6136.json")
ALL_12_8 = os.path.join(FIX, "all-partitions_12.8_release-tici_551d0884.json")


class TestUpstreamFixtures(unittest.TestCase):
  def test_fixture_bytes_match_pinned_upstream_sha256(self):
    self.assertEqual(sha256(AGNOS_18_4), m.SHA256_AGNOS_18_4)
    self.assertEqual(sha256(ALL_18_4), m.SHA256_ALL_PARTITIONS_18_4)
    self.assertEqual(sha256(AGNOS_12_8), m.SHA256_AGNOS_12_8)
    self.assertEqual(sha256(ALL_12_8), m.SHA256_ALL_PARTITIONS_12_8)

  def test_pins_match_upstream_rows(self):
    by = {"18.4": {p["name"]: p for p in load(AGNOS_18_4)}, "12.8": {p["name"]: p for p in load(AGNOS_12_8)}}
    for name, (size, hash_raw, src) in m.PINNED.items():
      row = by[src][name]
      self.assertEqual(row["size"], size, name)
      self.assertEqual(row["hash_raw"], hash_raw, name)
    self.assertEqual(by["18.4"]["system"]["hash"], m.PINNED_SYSTEM_STREAM_HASH)

  def test_decision_only_abl_and_boot_from_12_8(self):
    self.assertEqual(set(m.FROM_12_8), {"abl", "boot"})
    self.assertEqual({n for n, v in m.PINNED.items() if v[2] == "12.8"}, {"abl", "boot"})


class TestCommittedManifest(unittest.TestCase):
  def setUp(self):
    self.path = os.path.join(COMMA, "agnos.json")
    self.update = load(self.path)

  def test_committed_manifest_is_exact_composition(self):
    expected = m.compose(load(AGNOS_18_4), load(AGNOS_12_8))
    self.assertEqual(self.update, expected)
    with open(self.path) as f:
      self.assertEqual(f.read(), json.dumps(expected, indent=2))

  def test_committed_manifest_passes_runtime_check(self):
    m.check_manifest(self.update)
    self.assertEqual(m.load_checked(self.path), self.update)

  def test_order_equals_stock_order(self):
    self.assertEqual([p["name"] for p in self.update], [p["name"] for p in load(AGNOS_18_4)])
    self.assertEqual([p["name"] for p in self.update], [p["name"] for p in load(AGNOS_12_8)])

  def test_abl_boot_rows_are_exact_12_8_rows(self):
    stock = {p["name"]: p for p in load(AGNOS_12_8)}
    rows = {p["name"]: p for p in self.update}
    for name in ("abl", "boot"):
      self.assertEqual(rows[name], stock[name])
    self.assertEqual(rows["abl"]["size"], 274432)
    self.assertEqual(rows["boot"]["size"], 18515968)

  def test_other_rows_are_exact_18_4_rows(self):
    base = {p["name"]: p for p in load(AGNOS_18_4)}
    for p in self.update:
      if p["name"] not in ("abl", "boot"):
        self.assertEqual(p, base[p["name"]])

  def test_every_manifest_path_resolves_to_the_composed_file(self):
    for rel in ("openpilot/system/hardware/comma/agnos.json", "openpilot/system/hardware/tici/agnos.json",
                "system/hardware/tici/agnos.json"):
      p = os.path.join(REPO, rel)
      self.assertEqual(os.path.realpath(p), os.path.realpath(self.path), rel)

  def test_url_embeds_pinned_hash(self):
    for p in self.update:
      self.assertTrue(p["url"].startswith(m.CDN))
      self.assertIn(m.PINNED[p["name"]][1], p["url"])


class TestAllPartitions(unittest.TestCase):
  def test_all_partitions_is_exact_composition(self):
    expected = m.compose_all_partitions(load(ALL_18_4), load(ALL_12_8))
    got = load(os.path.join(COMMA, "all-partitions.json"))
    self.assertEqual(got, expected)
    rows = {p["name"]: p for p in got}
    self.assertEqual(rows["abl"]["hash_raw"], m.STOCK_TICI_ABL_HASH)
    self.assertEqual(rows["boot"]["hash_raw"], m.STOCK_TICI_BOOT_HASH)
    self.assertEqual(rows["system"]["hash_raw"], m.PINNED["system"][1])

  def test_all_partitions_keeps_the_12_8_userdata_30_row(self):
    got = load(os.path.join(COMMA, "all-partitions.json"))
    stock128 = {p["name"]: p for p in load(ALL_12_8)}
    self.assertNotIn("userdata_30", {p["name"] for p in load(ALL_18_4)})
    self.assertEqual(got[-1], stock128["userdata_30"])
    self.assertEqual([p["name"] for p in got].count("userdata_30"), 1)
    self.assertEqual(got[:-1], m.compose(load(ALL_18_4), load(ALL_12_8)))
    # the userdata rows of 18.4 stay 18.4
    stock184 = {p["name"]: p for p in load(ALL_18_4)}
    rows = {p["name"]: p for p in got}
    for name in ("userdata_90", "userdata_89"):
      self.assertEqual(rows[name], stock184[name])

  def test_all_partitions_extra_rows_never_reach_the_flash_manifest(self):
    names = {p["name"] for p in load(os.path.join(COMMA, "agnos.json"))}
    self.assertFalse(names & set(m.ALL_PARTITIONS_FROM_12_8_IF_MISSING))
    self.assertNotIn("userdata_30", m.PINNED)

  def test_compose_all_partitions_needs_the_12_8_row(self):
    stock128 = [p for p in load(ALL_12_8) if p["name"] != "userdata_30"]
    with self.assertRaises(m.C3ManifestError):
      m.compose_all_partitions(load(ALL_18_4), stock128)

  def test_compose_all_partitions_keeps_an_18_4_row_if_present(self):
    base = load(ALL_18_4) + [{"name": "userdata_30", "marker": "18.4"}]
    out = m.compose_all_partitions(base, load(ALL_12_8))
    self.assertEqual([p for p in out if p["name"] == "userdata_30"], [{"name": "userdata_30", "marker": "18.4"}])


class TestRuntimeCheckRefuses(unittest.TestCase):
  def setUp(self):
    self.good = load(os.path.join(COMMA, "agnos.json"))

  def mutated(self, name, key, value):
    bad = copy.deepcopy(self.good)
    for p in bad:
      if p["name"] == name:
        p[key] = value
    return bad

  def test_refuses_18_4_abl_or_boot(self):
    stock184 = {p["name"]: p for p in load(AGNOS_18_4)}
    for name in ("abl", "boot"):
      bad = [stock184[name] if p["name"] == name else p for p in self.good]
      with self.assertRaises(m.C3ManifestError):
        m.check_manifest(bad)

  def test_refuses_plain_18_4_and_plain_12_8_manifests(self):
    for path in (AGNOS_18_4, AGNOS_12_8):
      with self.assertRaises(m.C3ManifestError):
        m.check_manifest(load(path))

  def test_refuses_size_hash_url_and_flag_changes(self):
    cases = [("boot", "size", 17487872), ("abl", "hash_raw", "0" * 64), ("system", "url", "https://example.invalid/x.img.xz"),
             ("xbl", "has_ab", False), ("system", "sparse", False), ("devcfg", "hash", "1" * 64)]
    for case in cases:
      with self.assertRaises(m.C3ManifestError, msg=str(case)):
        m.check_manifest(self.mutated(*case))

  def test_refuses_reordered_missing_or_extra_rows(self):
    with self.assertRaises(m.C3ManifestError):
      m.check_manifest(list(reversed(self.good)))
    with self.assertRaises(m.C3ManifestError):
      m.check_manifest(self.good[:-1])
    with self.assertRaises(m.C3ManifestError):
      m.check_manifest(self.good + [self.good[0]])
    with self.assertRaises(m.C3ManifestError):
      m.check_manifest({"not": "a list"})

  def test_load_checked_refuses_missing_and_unparsable(self):
    with self.assertRaises(m.C3ManifestError):
      m.load_checked(os.path.join(FIX, "does_not_exist.json"))
    with self.assertRaises(m.C3ManifestError):
      m.load_checked(os.path.join(HERE, "test_c3_manifest.py"))


if __name__ == "__main__":
  unittest.main()
