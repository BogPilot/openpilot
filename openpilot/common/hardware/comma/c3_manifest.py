"""AGNOS manifest pins for the comma 3 (tici) branch.

This branch runs AGNOS 18.4 on a comma 3 with the AGNOS 12.8 abl and boot
images. Every other partition, including system, comes from AGNOS 18.4.
The flashed manifest is pre-composed and committed (agnos.json next to this
file); this module holds the pinned expected values and refuses anything else.

Sources (both comma.ai, MIT):
  - AGNOS 18.4: commaai/openpilot c87f613659fa6d6f3d25214d05bdb085e14312c0
    system/hardware/tici/agnos.json and all-partitions.json
  - AGNOS 12.8: commaai/openpilot release-tici 551d088497144425feb14299c6d725b63f1b942e
    (openpilot v0.10.0) system/hardware/tici/agnos.json and all-partitions.json
"""
from __future__ import annotations

import json

AGNOS_VERSION = "18.4"
STOCK_TICI_AGNOS_VERSION = "12.8"

SOURCE_18_4 = "commaai/openpilot@c87f613659fa6d6f3d25214d05bdb085e14312c0"
SOURCE_12_8 = "commaai/openpilot@551d088497144425feb14299c6d725b63f1b942e"

# sha256 of the upstream files, as fetched from GitHub
SHA256_AGNOS_18_4 = "c6977d057f66f5b05553a337fc7580f81e9492f44418c9a781460f3c172f3b84"
SHA256_ALL_PARTITIONS_18_4 = "247ea6aaa0d8caac2669af6a481c8404364e6be8561a4c42379a300dffd714c1"
SHA256_AGNOS_12_8 = "920d24dadb50a70dc1838b0b5ae05189ab7930baeee6d3e1d0af9ad4e75b6e3d"
SHA256_ALL_PARTITIONS_12_8 = "2b012c71d7fc88d1a549965e820819c05e9ca5fbbf800a55c6bf91be2d36e7d7"

# partitions taken from AGNOS 12.8; everything else is AGNOS 18.4
FROM_12_8 = ("abl", "boot")

CDN = "https://commadist.azureedge.net/agnosupdate/"
# Download hosts a partition image may come from: the primary "url" must be on CDN, and the optional "mirror_urls" list
# may only name these. comma's AGNOS manifests (this branch's sources and current upstream) use this one host only, so
# the committed manifest has no mirror_urls and the download rotation has a single entry.
OFFICIAL_IMAGE_HOSTS = (CDN,)
# The low-level boot chain this branch runs on a comma 3: abl and boot from AGNOS 12.8, the rest from AGNOS 18.4.
BOOT_CHAIN = ("xbl", "xbl_config", "abl", "aop", "devcfg", "boot")

# name -> (size, hash_raw, source version); order is the stock flash order
PINNED = {
  "xbl":        (3282256,    "e8acf2a9cc7f0ce84cb803bfea9477f765c0d7b4daf26048e59651b9e6a7bfbb", "18.4"),
  "xbl_config": (98124,      "758552ecf92b5569677197783bf0ccb73d7f961685308e45d3276ac9dd974f85", "18.4"),
  "abl":        (274432,     "32a2174b5f764e95dfc54cf358ba01752943b1b3b90e626149c3da7d5f1830b6", "12.8"),
  "aop":        (184364,     "78b2287ca219a0811b3004c523fa0f4749e4d1fd92be3aba61699305b7943ad1", "18.4"),
  "devcfg":     (40336,      "f71df3a86958c093ba3969254c4db025187eef9385427f1ade946742939b43cc", "18.4"),
  "boot":       (18515968,   "0191529aa97d90d1fa04b472d80230b777606459e1e1e9e2323c9519839827b4", "12.8"),
  "system":     (4718592000, "ef0d879302cb29e72110e9c8d3f947c830fd7d37c8192744fc9dbea1af78501f", "18.4"),
}
PINNED_ORDER = tuple(PINNED.keys())

# decompressed-stream hash for the sparse system image (hash != hash_raw)
PINNED_SYSTEM_STREAM_HASH = "78acfe16a7b62a3a91fc7a81f40a693e4468cec1c69df7d0b1e550aacc646113"

# the AGNOS 12.8 abl/boot are what a stock comma 3 runs; the preflight compares the
# running slot against these to prove the device is on stock 12.8 firmware
STOCK_TICI_ABL_HASH = PINNED["abl"][1]
STOCK_TICI_BOOT_HASH = PINNED["boot"][1]


class C3ManifestError(Exception):
  pass


def compose(base_18_4: list, stock_12_8: list) -> list:
  """18.4 manifest rows, with the FROM_12_8 rows replaced by the 12.8 rows (same position)."""
  by_name = {p["name"]: p for p in stock_12_8}
  out = []
  for p in base_18_4:
    if p["name"] in FROM_12_8:
      if p["name"] not in by_name:
        raise C3ManifestError(f"12.8 manifest has no {p['name']} row")
      out.append(by_name[p["name"]])
    else:
      out.append(p)
  return out


# all-partitions.json only (the full-device image list, never flashed by agnos.py): AGNOS 18.4 dropped the userdata
# image for the comma 3 flash chips. flash.comma.ai picks userdata_30 for every comma 3 UFS part it knows, so the
# comma 3 list keeps the 12.8 row, appended after the 18.4 userdata rows (stock 12.8 order).
ALL_PARTITIONS_FROM_12_8_IF_MISSING = ("userdata_30",)


def compose_all_partitions(base_18_4: list, stock_12_8: list) -> list:
  """compose(), plus the 12.8 rows of ALL_PARTITIONS_FROM_12_8_IF_MISSING that 18.4 does not have, at the end."""
  out = compose(base_18_4, stock_12_8)
  names = {p["name"] for p in out}
  by_name = {p["name"]: p for p in stock_12_8}
  for name in ALL_PARTITIONS_FROM_12_8_IF_MISSING:
    if name in names:
      continue
    if name not in by_name:
      raise C3ManifestError(f"12.8 all-partitions list has no {name} row")
    out.append(by_name[name])
  return out


def check_boot_chain(update: list) -> None:
  """Raise C3ManifestError unless every boot chain row is the pinned comma 3 image (abl and boot from AGNOS 12.8).

  Any other bootloader, including a newer AGNOS abl, is refused before anything is written."""
  if not isinstance(update, list):
    raise C3ManifestError("manifest is not a list")
  rows = {p.get("name"): p for p in update if isinstance(p, dict)}
  for name in BOOT_CHAIN:
    p = rows.get(name)
    if p is None:
      raise C3ManifestError(f"boot chain image {name} missing; refusing before any write")
    hash_raw = str(p.get("hash_raw", "")).lower()
    if hash_raw != PINNED[name][1]:
      raise C3ManifestError(f"{name} {hash_raw or '(none)'} is not the comma 3 boot chain this branch runs "
                            f"(expected {PINNED[name][1]}); refusing before any write")


def image_urls(p: dict) -> list:
  """The download URLs of one partition image, primary first, each checked against OFFICIAL_IMAGE_HOSTS."""
  hash_raw = str(p.get("hash_raw", "")).lower()
  url = str(p.get("url", ""))
  if not url.startswith(CDN) or not hash_raw or hash_raw not in url:
    raise C3ManifestError(f"{p.get('name')}: url is not the pinned CDN image")
  mirrors = p.get("mirror_urls", [])
  if not isinstance(mirrors, list):
    raise C3ManifestError(f"{p.get('name')}: mirror_urls is not a list")
  urls = [url]
  for m in mirrors:
    if not isinstance(m, str) or not m.startswith(OFFICIAL_IMAGE_HOSTS) or hash_raw not in m:
      raise C3ManifestError(f"{p.get('name')}: mirror {m!r} is not an official image host")
    if m not in urls:
      urls.append(m)
  return urls


def check_manifest(update: list) -> None:
  """Raise C3ManifestError unless update is exactly the pinned composed manifest."""
  if not isinstance(update, list):
    raise C3ManifestError("manifest is not a list")
  check_boot_chain(update)
  names = tuple(p.get("name") for p in update if isinstance(p, dict))
  if names != PINNED_ORDER or len(update) != len(PINNED_ORDER):
    raise C3ManifestError(f"manifest partitions {names} != pinned {PINNED_ORDER}")
  for p in update:
    size, hash_raw, _ = PINNED[p["name"]]
    if p.get("size") != size:
      raise C3ManifestError(f"{p['name']}: size {p.get('size')} != pinned {size}")
    if str(p.get("hash_raw", "")).lower() != hash_raw:
      raise C3ManifestError(f"{p['name']}: hash_raw != pinned {hash_raw}")
    if p.get("has_ab") is not True:
      raise C3ManifestError(f"{p['name']}: has_ab must be true (inactive slot only)")
    image_urls(p)
    if p["name"] == "system":
      if p.get("hash") != PINNED_SYSTEM_STREAM_HASH or p.get("sparse") is not True:
        raise C3ManifestError("system: stream hash or sparse flag != pinned")
    elif p.get("hash") != hash_raw or p.get("sparse") is not False:
      raise C3ManifestError(f"{p['name']}: hash or sparse flag != pinned")


def load_checked(manifest_path: str) -> list:
  """Load a manifest and refuse it unless it is the pinned composed manifest."""
  try:
    with open(manifest_path) as f:
      update = json.load(f)
  except (OSError, ValueError) as e:
    raise C3ManifestError(f"cannot read manifest {manifest_path}: {e}") from e
  check_manifest(update)
  return update
