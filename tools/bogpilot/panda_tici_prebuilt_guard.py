#!/usr/bin/env python3
"""Pre-push guard for the comma 3 (tici) internal panda (F4): refuse a commit whose prebuilt F4 firmware was not built
from its own panda_tici source, or that does not pass the F4 size gate.

Same scheme as tools/bogpilot/panda_prebuilt_guard.py (H7), with the F4 inputs of panda_tici/build_identity_f4.py
(panda_tici/, the live opendbc safety headers, common/version.h; generated obj outputs and test files excluded).

Checks, on a checkout (--root) or straight from git objects (--git-dir/--rev, so a bare repository works):
- panda_tici/board/obj/version is DEV-<source commit>-c-<identity>-DEBUG, built clean (c), and gitversion.h carries it,
- the 8 hex identity equals the F4 source identity of the tree,
- panda_tici/board/obj/panda.bin.signed is a signed image (length header, VERS 2 footer) that embeds exactly that
  version string,
- panda_tici/board/obj/panda/main.elf embeds the same version and passes panda_tici/f4_link_gate.py (stack headroom,
  app sectors, Tesla-only safety hooks), with the committed signed image size,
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
SIGNATURE_SIZE = 128
VERSION_IN_IMAGE = re.compile(rb"DEV-[A-Za-z0-9.-]+")


def _git(git_dir, *args, data=None):
  return subprocess.run(["git", "--git-dir", str(git_dir), *args], input=data, capture_output=True, check=True).stdout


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


def _summary(ident, report):
  return f"F4 source {ident} matches the prebuilt firmware; size gate PASS (stack headroom {report['stack_headroom']} B)"


def check_root(root):
  root = Path(root)
  bi = load_file_module(root, BUILD_IDENTITY_FILE, "build_identity_f4")
  problems = bi.source_pins(root)
  if problems:
    raise ValueError("F4 source pins failed: " + "; ".join(problems))
  ident = bi.digest(bi.inventory(root))[:8]
  version = (root / VERSION_FILE).read_text().strip()
  _commit, prebuilt = parse_version(version, (root / GITVERSION_FILE).read_text())
  if prebuilt != ident:
    raise ValueError(f"F4 source identity {ident} differs from the prebuilt firmware {prebuilt}: rebuild the F4 firmware")
  image = (root / IMAGE_FILE).read_bytes()
  check_image(image, version)
  report = check_elf(load_file_module(root, LINK_GATE_FILE, "f4_link_gate"), (root / ELF_FILE).read_bytes(), version, len(image))
  return _summary(ident, report)


def check_git(git_dir, rev):
  rev = _git(git_dir, "rev-parse", "--verify", f"{rev}^{{commit}}").decode().strip()
  bi = _module_from_source("build_identity_f4", _git(git_dir, "show", f"{rev}:{BUILD_IDENTITY_FILE}").decode(), BUILD_IDENTITY_FILE)
  ident = bi.digest(git_inventory(git_dir, rev, bi))[:8]
  version = _git(git_dir, "show", f"{rev}:{VERSION_FILE}").decode().strip()
  source, prebuilt = parse_version(version, _git(git_dir, "show", f"{rev}:{GITVERSION_FILE}").decode())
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
  report = check_elf(link_gate, _git(git_dir, "show", f"{rev}:{ELF_FILE}"), version, len(image))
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
