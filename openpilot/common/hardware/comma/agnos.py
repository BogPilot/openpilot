#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import json
import lzma
import os
import struct
import subprocess
import sys
import time
from collections.abc import Generator

import requests

SPARSE_CHUNK_FMT = struct.Struct('H2xI4x')

AGNOS_MANIFEST_FILE = "openpilot/system/hardware/comma/agnos.json"


def _load_sibling(name: str):
  # loaded by file path so the flash path never imports the openpilot package tree
  key = "agnos_c3_" + name
  if key not in sys.modules:
    spec = importlib.util.spec_from_file_location(key, os.path.join(os.path.dirname(os.path.realpath(__file__)), name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
  return sys.modules[key]


c3 = _load_sibling("c3_preflight")
c3_manifest = _load_sibling("c3_manifest")

# comma 3 branch: everything below is refused unless these hold (see c3_preflight.py)
PARTLABEL_DIR = "/dev/disk/by-partlabel"
MODEL_PATH = c3.MODEL_PATH
VERSION_PATH = "/VERSION"
LOG_DIR = c3.LOG_DIR
ABCTL_RUNNER = subprocess.run
CHECK_MANIFEST = c3_manifest.load_checked
CHECK_BOOT_CHAIN = c3_manifest.check_boot_chain
IMAGE_URLS = c3_manifest.image_urls
STOCK_ABL_HASH = c3_manifest.STOCK_TICI_ABL_HASH
STOCK_BOOT_HASH = c3_manifest.STOCK_TICI_BOOT_HASH
TARGET_VERSION = c3_manifest.AGNOS_VERSION
SWAP_ATTEMPT_MARKER = c3.SWAP_ATTEMPT_MARKER
MAX_FLASH_ROUNDS = 3
DOWNLOAD_TRIES = 10  # per partition, rotating through its download URLs
DOWNLOAD_RETRY_DELAY_S = 10  # after each pass through the URL list, before the next try
C3Error = (c3.C3SafetyError, c3_manifest.C3ManifestError)


class AgnosImageError(Exception):
  """A downloaded image did not match its manifest row (hash or size); the download is tried again."""


# errors of one download that are worth another try; safety refusals (C3Error) are never retried here
RETRYABLE_DOWNLOAD_ERRORS = (requests.exceptions.RequestException, AgnosImageError, lzma.LZMAError, struct.error)


class StreamingDecompressor:
  def __init__(self, url: str) -> None:
    self.buf = b""

    self.req = requests.get(url, stream=True, headers={'Accept-Encoding': 'identity'}, timeout=60)
    self.it = self.req.iter_content(chunk_size=1024 * 1024)
    self.decompressor = lzma.LZMADecompressor(format=lzma.FORMAT_AUTO)
    self.eof = False
    self.sha256 = hashlib.sha256()

  def read(self, length: int) -> bytes:
    while len(self.buf) < length and not self.eof:
      if self.decompressor.needs_input:
        self.req.raise_for_status()

        try:
          compressed = next(self.it)
        except StopIteration:
          self.eof = True
          break
      else:
        compressed = b''

      self.buf += self.decompressor.decompress(compressed, max_length=length)

      if self.decompressor.eof:
        self.eof = True
        break

    result = self.buf[:length]
    self.buf = self.buf[length:]

    self.sha256.update(result)
    return result


def unsparsify(f: StreamingDecompressor) -> Generator[bytes, None, None]:
  # https://source.android.com/devices/bootloader/images#sparse-format
  magic = struct.unpack("I", f.read(4))[0]
  assert(magic == 0xed26ff3a)

  # Version
  major = struct.unpack("H", f.read(2))[0]
  minor = struct.unpack("H", f.read(2))[0]
  assert(major == 1 and minor == 0)

  f.read(2)  # file header size
  f.read(2)  # chunk header size

  block_sz = struct.unpack("I", f.read(4))[0]
  f.read(4)  # total blocks
  num_chunks = struct.unpack("I", f.read(4))[0]
  f.read(4)  # crc checksum

  for _ in range(num_chunks):
    chunk_type, out_blocks = SPARSE_CHUNK_FMT.unpack(f.read(12))

    if chunk_type == 0xcac1:  # Raw
      # TODO: yield in smaller chunks. Yielding only block_sz is too slow. Largest observed data chunk is 252 MB.
      yield f.read(out_blocks * block_sz)
    elif chunk_type == 0xcac2:  # Fill
      filler = f.read(4) * (block_sz // 4)
      for _ in range(out_blocks):
        yield filler
    elif chunk_type == 0xcac3:  # Don't care
      yield b""
    else:
      raise Exception("Unhandled sparse chunk type")


# noop wrapper with same API as unsparsify() for non sparse images
def noop(f: StreamingDecompressor) -> Generator[bytes, None, None]:
  while len(chunk := f.read(1024 * 1024)) > 0:
    yield chunk


def get_target_slot_number() -> int:
  # strict: anything but _a/_b raises instead of defaulting to a slot that may be the running one
  return c3.inactive_slot_number(c3.read_boot_slot(ABCTL_RUNNER))


def slot_number_to_suffix(slot_number: int) -> str:
  assert slot_number in (0, 1)
  return '_a' if slot_number == 0 else '_b'


def get_partition_path(target_slot_number: int, partition: dict) -> str:
  path = os.path.join(PARTLABEL_DIR, partition['name'])

  if partition.get('has_ab', True):
    path += slot_number_to_suffix(target_slot_number)

  return path


def get_raw_hash(path: str, partition_size: int) -> str:
  raw_hash = hashlib.sha256()
  pos, chunk_size = 0, 1024 * 1024

  with open(path, 'rb') as out:
    while pos < partition_size:
      n = min(chunk_size, partition_size - pos)
      raw_hash.update(out.read(n))
      pos += n

  return raw_hash.hexdigest().lower()


def verify_partition(target_slot_number: int, partition: dict[str, str | int], force_full_check: bool = False) -> bool:
  full_check = partition['full_check'] or force_full_check
  path = get_partition_path(target_slot_number, partition)

  if not isinstance(partition['size'], int):
    return False

  partition_size: int = partition['size']

  if not isinstance(partition['hash_raw'], str):
    return False

  partition_hash: str = partition['hash_raw']

  if full_check:
    return get_raw_hash(path, partition_size) == partition_hash.lower()
  else:
    with open(path, 'rb') as out:
      out.seek(partition_size)
      return out.read(64) == partition_hash.lower().encode()


def clear_partition_hash(target_slot_number: int, partition: dict) -> None:
  path = get_partition_path(target_slot_number, partition)
  with open(path, 'r+b') as out:
    partition_size = partition['size']

    out.seek(partition_size)
    out.write(b"\x00" * 64)
    os.sync()


def extract_compressed_image(target_slot_number: int, partition: dict, cloudlog, url: str | None = None):
  path = get_partition_path(target_slot_number, partition)
  downloader = StreamingDecompressor(url or partition['url'])

  with open(path, 'r+b') as out:
    # Flash partition
    last_p = 0
    raw_hash = hashlib.sha256()
    f = unsparsify if partition['sparse'] else noop
    for chunk in f(downloader):
      raw_hash.update(chunk)
      out.write(chunk)
      p = int(out.tell() / partition['size'] * 100)
      if p != last_p:
        last_p = p
        print(f"Installing {partition['name']}: {p}", flush=True)

    if raw_hash.hexdigest().lower() != partition['hash_raw'].lower():
      raise AgnosImageError(f"Raw hash mismatch '{raw_hash.hexdigest().lower()}'")

    if downloader.sha256.hexdigest().lower() != partition['hash'].lower():
      raise AgnosImageError("Uncompressed hash mismatch")

    if out.tell() != partition['size']:
      raise AgnosImageError("Uncompressed size mismatch")

    os.sync()


def flash_partition(target_slot_number: int, partition: dict, cloudlog, standalone=False, url: str | None = None):
  cloudlog.info(f"Downloading and writing {partition['name']}")

  if verify_partition(target_slot_number, partition):
    cloudlog.info(f"Already flashed {partition['name']}")
    return

  # Clear hash before flashing in case we get interrupted
  full_check = partition['full_check']
  if not full_check:
    clear_partition_hash(target_slot_number, partition)

  path = get_partition_path(target_slot_number, partition)

  extract_compressed_image(target_slot_number, partition, cloudlog, url)

  # Write hash after successful flash
  if not full_check:
    with open(path, 'r+b') as out:
      out.seek(partition['size'])
      out.write(partition['hash_raw'].lower().encode())


def c3_checked_update(manifest_path: str, target_slot_number: int, log) -> tuple[list, str]:
  """comma 3 gate before any write: model, pinned manifest, inactive target, readable start version."""
  c3.require_tici(MODEL_PATH)
  update = CHECK_MANIFEST(manifest_path)
  # explicit: never write a bootloader other than the comma 3 boot chain this branch runs (CHECK_MANIFEST pins it too)
  CHECK_BOOT_CHAIN(update)
  running = c3.require_inactive(target_slot_number, ABCTL_RUNNER)
  rows = {p['name']: p for p in update}
  running_number = c3.slot_number(running)
  abl = get_raw_hash(get_partition_path(running_number, rows['abl']), rows['abl']['size'])
  boot = get_raw_hash(get_partition_path(running_number, rows['boot']), rows['boot']['size'])
  version = c3.read_os_version(VERSION_PATH)
  log(f"model ok, AGNOS {version!r}, running {running}, target {target_slot_number}, manifest {manifest_path}, "
      f"running abl {abl}, running boot {boot}")
  decision = c3.start_decision(version, abl, boot, STOCK_ABL_HASH, STOCK_BOOT_HASH, TARGET_VERSION)
  if decision == "flash":
    # one recorded attempt until the target AGNOS has booted (the launcher retires the record then)
    c3.require_no_prior_swap_attempt(SWAP_ATTEMPT_MARKER)
  log(f"preflight decision: {decision}")
  return update, decision


def full_readback(update: list, target_slot_number: int, log) -> bool:
  ok = True
  for partition in update:
    good = verify_partition(target_slot_number, partition, force_full_check=True)
    log(f"read-back {partition['name']} slot {target_slot_number}: {'ok' if good else 'MISMATCH'}")
    ok = ok and good
  return ok


def swap(manifest_path: str, target_slot_number: int, cloudlog) -> None:
  log = c3.RunLog(LOG_DIR, cloudlog)
  try:
    update, decision = c3_checked_update(manifest_path, target_slot_number, log)
    if decision != "flash":
      raise c3.C3SafetyError(f"not swapping: preflight decision is {decision!r}")
    if not full_readback(update, target_slot_number, log):
      raise c3.C3SafetyError("target slot does not match the manifest; not switching slots")

    for partition in update:
      if not partition.get('full_check', False):
        clear_partition_hash(target_slot_number, partition)

    # recorded before the switch, so a fallback to the old slot cannot repeat the flash and swap
    c3.record_swap_attempt(SWAP_ATTEMPT_MARKER)
    log(f"swap attempt recorded at {SWAP_ATTEMPT_MARKER}")

    if not c3.set_active_checked(target_slot_number, ABCTL_RUNNER, log):
      raise c3.C3SafetyError(f"abctl --set_active {target_slot_number} did not apply; staying on the running slot, do not reboot")
    log(f"swap to slot {target_slot_number} confirmed by abctl output")
  except C3Error as e:
    log(f"swap refused: {e}")
    raise
  finally:
    log.close()


def flash_agnos_update(manifest_path: str, target_slot_number: int, cloudlog, standalone=False) -> None:
  log = c3.RunLog(LOG_DIR, cloudlog)
  try:
    _flash_agnos_update(manifest_path, target_slot_number, cloudlog, log, standalone)
  except C3Error as e:
    log(f"flash refused: {e}")
    raise
  finally:
    log.close()


def _flash_agnos_update(manifest_path: str, target_slot_number: int, cloudlog, log, standalone=False) -> None:
  update, decision = c3_checked_update(manifest_path, target_slot_number, log)
  if decision == "already":
    log("running slot already has this AGNOS; nothing to flash")
    return

  cloudlog.info(f"Target slot {target_slot_number}")
  for partition in update:
    # record what the target slot held before writing (small images hashed in full, system by trailer)
    if partition['full_check']:
      before = get_raw_hash(get_partition_path(target_slot_number, partition), partition['size'])
    else:
      before = "trailer ok" if verify_partition(target_slot_number, partition) else "trailer cleared/mismatch"
    log(f"before {partition['name']}: target {before}, expected {partition['hash_raw']}")

  # set target slot as unbootable (checked: never the running slot)
  c3.set_unbootable_checked(target_slot_number, ABCTL_RUNNER, log)

  for partition in update:
    urls = IMAGE_URLS(partition)
    success = False
    for attempt in range(DOWNLOAD_TRIES):
      url = urls[attempt % len(urls)]
      try:
        c3.require_inactive(target_slot_number, ABCTL_RUNNER)
        flash_partition(target_slot_number, partition, cloudlog, standalone, url=url)
        success = True
        break
      except RETRYABLE_DOWNLOAD_ERRORS as e:
        cloudlog.exception("Failed")
        log(f"download of {partition['name']} from {url} failed (try {attempt + 1}/{DOWNLOAD_TRIES}): {e!r}")
        # after a full pass through the URLs, wait before the next pass; no wait after the last try
        if (attempt + 1) % len(urls) == 0 and attempt + 1 < DOWNLOAD_TRIES:
          time.sleep(DOWNLOAD_RETRY_DELAY_S)
    if not success:
      cloudlog.info(f"Failed to flash {partition['name']}, aborting")
      log(f"{partition['name']}: {DOWNLOAD_TRIES} download tries failed; this update try ends, the target slot stays "
          "unbootable and the launcher runs the update again")
      raise Exception("Maximum retries exceeded")

  if not full_readback(update, target_slot_number, log):
    raise c3.C3SafetyError("read-back after flashing does not match the manifest")

  cloudlog.info(f"AGNOS ready on slot {target_slot_number}")
  log(f"AGNOS ready on slot {target_slot_number}")


def verify_agnos_update(manifest_path: str, target_slot_number: int) -> bool:
  c3.require_tici(MODEL_PATH)
  update = CHECK_MANIFEST(manifest_path)
  c3.require_inactive(target_slot_number, ABCTL_RUNNER)
  return all(verify_partition(target_slot_number, partition) for partition in update)


def main(argv: list | None = None) -> int:
  import argparse
  import logging

  parser = argparse.ArgumentParser(description="Flash and verify AGNOS update",
                                   formatter_class=argparse.ArgumentDefaultsHelpFormatter)

  parser.add_argument("--verify", action="store_true", help="Verify and perform swap if update ready")
  parser.add_argument("--swap", action="store_true", help="Verify and perform swap, downloads if necessary")
  parser.add_argument("manifest", help="Manifest json")
  args = parser.parse_args(argv)

  logging.basicConfig(level=logging.INFO)

  # exit codes: 0 swapped (caller may reboot), 1 not ready, 2 refused/failed safely (do not reboot)
  try:
    target_slot_number = get_target_slot_number()
    if args.verify:
      if verify_agnos_update(args.manifest, target_slot_number):
        swap(args.manifest, target_slot_number, logging)
        return 0
      return 1
    elif args.swap:
      for _ in range(MAX_FLASH_ROUNDS):
        if verify_agnos_update(args.manifest, target_slot_number):
          break
        logging.error("Verification failed. Flashing AGNOS")
        flash_agnos_update(args.manifest, target_slot_number, logging, standalone=True)
      else:
        if not verify_agnos_update(args.manifest, target_slot_number):
          logging.error(f"AGNOS still not verified after {MAX_FLASH_ROUNDS} rounds; not swapping")
          return 2

      logging.warning(f"Verification succeeded. Swapping to slot {target_slot_number}")
      swap(args.manifest, target_slot_number, logging)
      return 0
    else:
      flash_agnos_update(args.manifest, target_slot_number, logging, standalone=True)
      return 0
  except C3Error as e:
    logging.error(f"AGNOS update refused, device left on the running slot: {e}")
    return 2


if __name__ == "__main__":
  sys.exit(main())
