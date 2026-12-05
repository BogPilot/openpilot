#!/usr/bin/env python3
"""Pre-push guard for the comma 3 (tici) internal panda (F4): refuse a commit whose prebuilt F4 firmware was not built
from its own panda_tici source, or that does not pass the F4 size gate.

Same scheme as tools/bogpilot/panda_prebuilt_guard.py (H7), with the F4 inputs of panda_tici/build_identity_f4.py
(panda_tici/, the live opendbc safety headers, common/version.h; generated obj outputs and test files excluded).

Checks, on a checkout (--root) or straight from git objects (--git-dir/--rev, so a bare repository works):
- panda_tici/board/obj/version is DEV-<source commit>-c-<identity>-DEBUG, built clean (c), and gitversion.h carries it
  when it is committed (the committed set is bootstub.panda.bin, panda.bin.signed and version; gitversion.h and
  panda/main.elf are build intermediates and optional),
- the 8 hex identity equals the F4 source identity of the tree,
- panda_tici/board/obj/panda.bin.signed is a signed image (length header, VERS 2 footer) that embeds exactly that
  version string,
- when panda_tici/board/obj/panda/main.elf is committed it embeds the same version and passes
  panda_tici/f4_link_gate.py (stack headroom, app sectors, Tesla-only safety hooks), with the committed signed image
  size; when it is not, the signed image must still fit the app sectors, and the report says the ELF checks were not
  run (the evidence gate rc_firmware_gate_f4.py runs them on the build outputs),
- panda_tici/board/obj/bootstub.panda.bin is present (both the bootstub and the app image are required; the guard
  refuses while the bootstub build is pending), is a raw image that fits the bootstub sector below the app start, has
  the F4 stack top and a reset vector inside that sector, and embeds no version other than the committed one,
- in root mode, the F4 source pins hold (live can.h hash, safety_f4.h generated from the live safety.h),
- in git mode, the version's source commit is the pushed commit or one of its ancestors, with that same identity.
Read only; writes nothing. Exit 0 PASS, 1 REFUSED.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import re
import struct
import subprocess
import sys
import types

try:
  from tools.bogpilot.panda_prebuilt_guard import git_inventory, parse_version
except ImportError:  # run as a script from tools/bogpilot
  from panda_prebuilt_guard import git_inventory, parse_version  # type: ignore[no-redef]

BUILD_IDENTITY_FILE = "panda_tici/build_identity_f4.py"
LINK_GATE_FILE = "panda_tici/f4_link_gate.py"
OBJ = "panda_tici/board/obj"
VERSION_FILE = f"{OBJ}/version"
GITVERSION_FILE = f"{OBJ}/gitversion.h"
IMAGE_FILE = f"{OBJ}/panda.bin.signed"
ELF_FILE = f"{OBJ}/panda/main.elf"
BOOTSTUB_FILE = f"{OBJ}/bootstub.panda.bin"
BOOTSTUB_MISSING = (f"F4 bootstub image missing: {BOOTSTUB_FILE}. Both the bootstub and the app image are required; "
                    "build and commit the bootstub together with panda.bin.signed")
SIGNATURE_SIZE = 128
VERSION_IN_IMAGE = re.compile(rb"DEV-[A-Za-z0-9.-]+")


def _git(git_dir, *args, data=None):
  return subprocess.run(["git", "--git-dir", str(git_dir), *args], input=data, capture_output=True, check=True).stdout


def _tracked(git_dir, rev, path):
  return subprocess.run(["git", "--git-dir", str(git_dir), "cat-file", "-e", f"{rev}:{path}"],
                        capture_output=True).returncode == 0


def _module_from_source(name, source, filename):
  module = types.ModuleType(name)
  exec(compile(source, filename, "exec"), module.__dict__)
  return module


def load_file_module(root, rel, name):
  spec = importlib.util.spec_from_file_location(name, Path(root) / rel)
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


def check_image(image: bytes, version: str):
  """The signed F4 image embeds exactly one firmware version string, and it is `version`."""
  if len(image) <= SIGNATURE_SIZE + 12:
    raise ValueError("prebuilt F4 image is too short to be a signed panda image")
  payload_size = len(image) - SIGNATURE_SIZE
  if struct.unpack("<I", image[:4])[0] != payload_size:
    raise ValueError("prebuilt F4 image length header does not match its size")
  if image[payload_size - 8:payload_size] != b"VERS" + struct.pack("<I", 2):
    raise ValueError("prebuilt F4 image has no VERS 2 footer")
  found = VERSION_IN_IMAGE.findall(image[:payload_size])
  if found != [version.encode()]:
    raise ValueError("prebuilt F4 image does not embed exactly the version in panda_tici/board/obj/version: rebuild it")


def check_app_fits(link_gate, image_len: int):
  if image_len >= link_gate.APP_MAX:
    raise ValueError(f"F4 signed image {image_len} B does not fit the {link_gate.APP_MAX} B app sectors")


def check_elf(link_gate, elf: bytes, version: str, image_len: int):
  if version.encode() + b"\0" not in elf:
    raise ValueError("prebuilt F4 main.elf does not embed the committed version: rebuild it")
  try:
    report, fails = link_gate.evaluate(elf, image_len)
  except (link_gate.GateError, struct.error) as exc:
    raise ValueError(f"F4 size gate could not read main.elf: {exc}") from None
  if fails:
    raise ValueError("F4 size gate failed: " + "; ".join(fails))
  return report


def check_bootstub(link_gate, data: bytes, version: str):
  """Raw bootstub binary (objcopy -O binary of bootstub.elf), flashed at the start of flash below the app."""
  limit = link_gate.APP_START - link_gate.FLASH_START
  if len(data) < 8 or data[:4] == b"\x7fELF":
    raise ValueError("prebuilt F4 bootstub is not a raw bootstub image")
  if len(data) > limit:
    raise ValueError(f"prebuilt F4 bootstub is {len(data)} B, more than the {limit} B bootstub sector")
  sp, reset = struct.unpack("<II", data[:8])
  if sp != link_gate.ESTACK:
    raise ValueError(f"prebuilt F4 bootstub stack top 0x{sp:08X} is not 0x{link_gate.ESTACK:08X}")
  if not (reset & 1 and link_gate.FLASH_START <= (reset & ~1) < link_gate.APP_START):
    raise ValueError(f"prebuilt F4 bootstub reset vector 0x{reset:08X} is not a Thumb address in the bootstub sector")
  other = [v for v in VERSION_IN_IMAGE.findall(data) if v != version.encode()]
  if other:
    raise ValueError("prebuilt F4 bootstub embeds another firmware version: rebuild it with the app image")


def _summary(ident, report):
  if report is None:
    return (f"F4 source {ident} matches the prebuilt firmware; signed image fits the app sectors, bootstub checked; "
            "main.elf not committed, stack headroom not checked here")
  return f"F4 source {ident} matches the prebuilt firmware; size gate PASS (stack headroom {report['stack_headroom']} B)"


def check_root(root):
  root = Path(root)
  bi = load_file_module(root, BUILD_IDENTITY_FILE, "build_identity_f4")
  problems = bi.source_pins(root)
  if problems:
    raise ValueError("F4 source pins failed: " + "; ".join(problems))
  ident = bi.digest(bi.inventory(root))[:8]
  version = (root / VERSION_FILE).read_text().strip()
  gv = root / GITVERSION_FILE
  _commit, prebuilt = parse_version(version, gv.read_text() if gv.is_file() else f'"{version}"')
  if prebuilt != ident:
    raise ValueError(f"F4 source identity {ident} differs from the prebuilt firmware {prebuilt}: rebuild the F4 firmware")
  image = (root / IMAGE_FILE).read_bytes()
  check_image(image, version)
  link_gate = load_file_module(root, LINK_GATE_FILE, "f4_link_gate")
  if (root / ELF_FILE).is_file():
    report = check_elf(link_gate, (root / ELF_FILE).read_bytes(), version, len(image))
  else:
    check_app_fits(link_gate, len(image))
    report = None
  if not (root / BOOTSTUB_FILE).is_file():
    raise ValueError(BOOTSTUB_MISSING)
  check_bootstub(link_gate, (root / BOOTSTUB_FILE).read_bytes(), version)
  return _summary(ident, report)


def check_git(git_dir, rev):
  rev = _git(git_dir, "rev-parse", "--verify", f"{rev}^{{commit}}").decode().strip()
  bi = _module_from_source("build_identity_f4", _git(git_dir, "show", f"{rev}:{BUILD_IDENTITY_FILE}").decode(), BUILD_IDENTITY_FILE)
  ident = bi.digest(git_inventory(git_dir, rev, bi))[:8]
  version = _git(git_dir, "show", f"{rev}:{VERSION_FILE}").decode().strip()
  source, prebuilt = parse_version(version, _git(git_dir, "show", f"{rev}:{GITVERSION_FILE}").decode()
                                   if _tracked(git_dir, rev, GITVERSION_FILE) else f'"{version}"')
  if prebuilt != ident:
    raise ValueError(f"F4 source identity {ident} differs from the prebuilt firmware {prebuilt}: rebuild the F4 firmware")
  if subprocess.run(["git", "--git-dir", str(git_dir), "merge-base", "--is-ancestor", source, rev],
                    capture_output=True).returncode != 0:
    raise ValueError(f"prebuilt F4 firmware source commit {source[:12]} is not this commit or an ancestor")
  source_ident = bi.digest(git_inventory(git_dir, source, bi))[:8]
  if source_ident != prebuilt:
    raise ValueError(f"prebuilt F4 firmware source commit {source[:12]} has F4 identity {source_ident}, not {prebuilt}")
  image = _git(git_dir, "show", f"{rev}:{IMAGE_FILE}")
  check_image(image, version)
  link_gate = _module_from_source("f4_link_gate", _git(git_dir, "show", f"{rev}:{LINK_GATE_FILE}").decode(), LINK_GATE_FILE)
  if _tracked(git_dir, rev, ELF_FILE):
    report = check_elf(link_gate, _git(git_dir, "show", f"{rev}:{ELF_FILE}"), version, len(image))
  else:
    check_app_fits(link_gate, len(image))
    report = None
  if not _tracked(git_dir, rev, BOOTSTUB_FILE):
    raise ValueError(BOOTSTUB_MISSING)
  check_bootstub(link_gate, _git(git_dir, "show", f"{rev}:{BOOTSTUB_FILE}"), version)
  return f"{rev[:12]}: " + _summary(ident, report) + f", built from {source[:12]}"


def main(argv=None):
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("--root", type=Path)
  ap.add_argument("--git-dir", type=Path)
  ap.add_argument("--rev", default="HEAD")
  args = ap.parse_args(argv)
  try:
    line = check_git(args.git_dir, args.rev) if args.git_dir else check_root(args.root or Path.cwd())
    print("PANDA_TICI_GUARD PASS " + line)
    return 0
  except subprocess.CalledProcessError:
    print("PANDA_TICI_GUARD REFUSED git lookup failed (missing F4 prebuilt file or commit)")
    return 1
  except Exception as exc:   # fail closed
    print(f"PANDA_TICI_GUARD REFUSED {type(exc).__name__}: {exc}")
    return 1


if __name__ == "__main__":
  sys.exit(main())
