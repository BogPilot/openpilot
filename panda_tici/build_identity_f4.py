#!/usr/bin/env python3
"""Verified source provenance for the comma 3 internal panda (F4) firmware.

Same scheme and version format as panda/build_identity.py (BogPilot), with the F4 scope:
panda_tici/ plus the live opendbc safety headers it compiles, and common/version.h.
The manifest is a provenance assertion, not a signature or a safety certification.

  python3 panda_tici/build_identity_f4.py export   write .panda-tici-source.json from a real checkout
  python3 panda_tici/build_identity_f4.py verify   check source pins, recompute the identity, print the version

Source pins (checked by verify and by the F4 SConscript before any build output is written):
  * live opendbc/safety/can.h still has the layout the F4 shim was reviewed against (CAN_H_PIN)
  * panda_tici/board/safety_f4.h is a fresh generation of the live safety.h (gen_safety_f4.py --check)
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import subprocess

MANIFEST = '.panda-tici-source.json'
# Complete F4 firmware/build inputs; generated obj outputs and test files are deliberately excluded.
SCOPES = ('panda_tici', 'opendbc_repo/opendbc/safety')
EXTRA = ('common/version.h',)
# First 4 bytes (little endian) of sha256 of the live can.h with CR removed: the same hash the H7 python
# uses as its CAN packet version. Any change to the live packet header must be re-reviewed for the F4 shim.
CAN_H_PIN = 0x75ABF276
CAN_H = 'opendbc_repo/opendbc/safety/can.h'
# panda's USB version response is one 64-byte packet (USBPACKET_MAX_SIZE).
VERSION_MAX = 64

_SKIP_PARTS = ('.git', '__pycache__', '.pytest_cache', 'obj', 'coverage-out', 'cppcheck')
_SKIP_NAMES = ('.sconsign.dblite', 'compile_commands.json',
               '.output.log', 'cppcheck-addon-ctu-file-list', 'new_table', 'coverage.info')
_SKIP_SUFFIXES = ('.pyc', '.o', '.so', '.os', '.d', '.a', '.tmp', '.gcda', '.gcno',
                  '.log', '.dump', '.ctu-info', '.gcov', '.profraw', '.profdata')
TEST_PARTS = ('tests',)


def git(root, *args):
  return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


def _is_build_output(rel: Path) -> bool:
  if any(x in rel.parts for x in _SKIP_PARTS):
    return True
  name = rel.name
  if name in _SKIP_NAMES or name.endswith(_SKIP_SUFFIXES):
    return True
  return ('.o-' in name) or ('.os-' in name)


def _is_test(rel: Path) -> bool:
  if any(x in rel.parts for x in TEST_PARTS):
    return True
  return rel.name.endswith('.py') and (rel.name.startswith('test_') or rel.name == 'conftest.py')


def is_input(rel: Path) -> bool:
  return not _is_build_output(rel) and not _is_test(rel)


def inventory(root: Path) -> dict:
  paths = set(EXTRA)
  for scope in SCOPES:
    base = root / scope
    if not base.is_dir():
      raise ValueError(f'missing source scope: {scope}')
    for p in base.rglob('*'):
      rel = p.relative_to(root)
      if p.is_file() and is_input(rel):
        paths.add(rel.as_posix())
  result = {}
  for name in sorted(paths):
    p = root / name
    if not p.is_file():
      raise ValueError(f'missing source input: {name}')
    result[name] = hashlib.sha256(p.read_bytes()).hexdigest()
  return result


def digest(files: dict) -> str:
  return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def checkout(root: Path) -> bool:
  try:
    return Path(git(root, 'rev-parse', '--show-toplevel')).resolve() == root.resolve()
  except (subprocess.CalledProcessError, FileNotFoundError):
    return False


def capture(root: Path) -> dict:
  if not checkout(root):
    raise ValueError('export requires actual source checkout; never fabricate .git')
  files = inventory(root)
  # Same rule as panda/build_identity.py: any tracked or untracked change in the checkout is dirty,
  # except generated F4 outputs and the manifest itself.
  status = git(root, 'status', '--porcelain', '--untracked-files=all', '--', '.', ':!' + MANIFEST,
               ':!panda_tici/board/obj', ':!panda_tici/.sconsign.dblite', ':!panda_tici/compile_commands.json')
  dirty = bool(status)
  return dict(schema=1, target='tici-f4', source_commit=git(root, 'rev-parse', 'HEAD'), dirty=dirty,
              version=(root / 'common/version.h').read_text().strip(), files=files, source_sha256=digest(files))


def can_h_hash(root: Path) -> int:
  data = (root / CAN_H).read_bytes().replace(b'\r', b'')
  return struct.unpack('<I', hashlib.sha256(data).digest()[:4])[0]


def source_pins(root: Path) -> list:
  """Problems with the F4 source pins; empty means the build may proceed."""
  problems = []
  got = can_h_hash(root)
  if got != CAN_H_PIN:
    problems.append(f'live {CAN_H} hash 0x{got:08X} != pinned 0x{CAN_H_PIN:08X}: re-review the F4 can.h shim')
  spec = importlib.util.spec_from_file_location('gen_safety_f4', root / 'panda_tici' / 'gen_safety_f4.py')
  gen = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(gen)
  problems += gen.check(root / 'opendbc_repo' / 'opendbc' / 'safety' / 'safety.h',
                        root / 'panda_tici' / 'board' / 'safety_f4.h')
  return problems


def identity(root) -> dict:
  root = Path(root).resolve()
  problems = source_pins(root)
  if problems:
    raise ValueError('F4 source pins failed: ' + '; '.join(problems))
  path = root / MANIFEST
  if checkout(root):
    current = capture(root)
    if path.exists() and json.loads(path.read_text()) != current:
      raise ValueError('stale or mismatched source manifest in checkout')
    return current
  if not path.exists():
    raise ValueError(f'archive build requires verified {MANIFEST} exported from source checkout')
  data = json.loads(path.read_text())
  if (data.get('schema') != 1 or data.get('target') != 'tici-f4'
      or not re.fullmatch('[0-9a-f]{40}', data.get('source_commit', '')) or type(data.get('dirty')) is not bool):
    raise ValueError('invalid source manifest metadata')
  files = inventory(root)
  if data.get('files') != files or data.get('source_sha256') != digest(files):
    raise ValueError('archive source content does not match manifest')
  if data.get('version') != (root / 'common/version.h').read_text().strip():
    raise ValueError('archive version does not match manifest')
  return data


def firmware_version(root, builder='DEV', build_type='DEBUG') -> str:
  data = identity(root)
  # Full source commit (not the later output commit), dirty state and content fingerprint: 61 bytes for DEV/DEBUG.
  state = 'd' if data['dirty'] else 'c'
  version = f"{builder}-{data['source_commit']}-{state}-{data['source_sha256'][:8]}-{build_type}"
  if len(version.encode()) > VERSION_MAX or not re.fullmatch('[A-Za-z0-9.-]+', version):
    raise ValueError('invalid/oversized firmware version')
  return version


def main():
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument('command', choices=['export', 'verify'])
  ap.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
  args = ap.parse_args()
  root = args.root.resolve()
  if args.command == 'export':
    problems = source_pins(root)
    if problems:
      raise SystemExit('F4 source pins failed: ' + '; '.join(problems))
    (root / MANIFEST).write_text(json.dumps(capture(root), indent=2, sort_keys=True) + '\n')
  print(firmware_version(root))


if __name__ == '__main__':
  main()
