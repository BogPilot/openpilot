#!/usr/bin/env python3
"""Read-only, fail-closed local candidate firmware evidence gate for the comma 3 internal panda (F4). Not certification.

Same structure as tools/bogpilot/rc_firmware_gate.py (H7), for the panda_tici build:
- the source checkout is the exact candidate commit and clean (generated F4 outputs excepted),
- .panda-tici-source.json (panda_tici/build_identity_f4.py export) matches an independent re-inventory of the
  source and of the exported archive (F4 scope: panda_tici/, opendbc safety, common/version.h; obj and tests excluded),
- pinned build policy: public signing certificates, every flag literal in panda_tici/SConscript, the DEBUG signing
  selection and the toolchain,
- two preserved clean builds: artifact records bound to the source identity, the signed image verified with the
  in-repo debug public key, the ELF carrying the version and the pinned toolchain, the F4 size gate passing on the ELF
  and the signed size, compile commands with the F4 DEBUG flags, and byte-identical outputs between the two builds.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

try:
  from tools.bogpilot.rc_firmware_gate import debug_public_key, verify_signed
  from tools.bogpilot.panda_tici_prebuilt_guard import BOOTSTUB_MISSING, check_bootstub
except ImportError:  # run as a script from tools/bogpilot
  from rc_firmware_gate import debug_public_key, verify_signed  # type: ignore[no-redef]
  from panda_tici_prebuilt_guard import BOOTSTUB_MISSING, check_bootstub  # type: ignore[no-redef]

# Reviewed build policy pins. Change a pin only together with a reviewed signing, build flag or toolchain change, and
# rebuild the prebuilt F4 firmware in the same release (panda_tici/BUILD_IDENTITY_F4.md).
# The F4 build signs with the H7 tree's keys (panda_tici/SConscript CRYPTO); public halves only.
PINNED_CERTS = {
  'panda/board/crypto/certs/debug.pub': '98be6f5fd87ab61c51e91991628d6d9f0b3fd1ef448176e5610a55f18fd4e301',
  'panda/board/crypto/certs/release.pub': '9488d5c09307bc7ab25dfec337cb54f8788a0ae6b50e97b0c51e69b3e36cfd1c',
}
SCONSCRIPT = 'panda_tici/SConscript'
# Every double quoted compiler/linker flag literal in panda_tici/SConscript, in file order.
PINNED_BUILD_FLAGS = (
  '-DALLOW_DEBUG', '-Wall', '-Wextra', '-Wstrict-prototypes', '-Werror', '-mlittle-endian', '-mthumb', '-nostdlib',
  '-fno-builtin', '-std=gnu11', '-fmax-errors=1', "-T{File(project['LINKER_SCRIPT']).srcnode().relpath}",
  '-fsingle-precision-constant', '-Os', '-g', '-DBOOTSTUB', '-DBOOTSTUB', '-DBOOTSTUB',
  "-Wl,--section-start,.isr_vector={project['APP_START_ADDRESS']}", '-mcpu=cortex-m4', '-mhard-float', '-DSTM32F4',
  '-DSTM32F413xx', '-Iboard/stm32f4/inc', '-mfpu=fpv4-sp-d16',
)
# DEBUG builds sign with the in-repo debug key and embed both public keys.
PINNED_SIGNING_LINES = (
  'CRYPTO = ROOT / "panda" / "board" / "crypto"',
  'cert_fn = str(CRYPTO / "certs" / "debug")',
  'certs = [get_key_header(n) for n in ["debug", "release"]]',
)
# The pinned uv.lock toolchain (comma-deps-gcc-arm-none-eabi 13.2.1): first line of `arm-none-eabi-gcc --version`.
PINNED_TOOLCHAIN = 'arm-none-eabi-gcc (Arm GNU Toolchain 13.2.rel1 (Build arm-13.7)) 13.2.1 20231009'
TOOLCHAIN_COMMENT = b'GCC: (Arm GNU Toolchain 13.2.rel1 (Build arm-13.7)) 13.2.1 20231009'
SOURCE_MANIFEST = '.panda-tici-source.json'
TARGET = 'tici-f4'
COMPILE_DB = 'panda_tici/compile_commands.json'   # written by panda_tici/SConstruct
ARTIFACT_MANIFEST = 'rc-firmware-artifacts-f4.json'
SIGNED = 'panda_tici/board/obj/panda.bin.signed'
ELF = 'panda_tici/board/obj/panda/main.elf'
VERSION_FILE = 'panda_tici/board/obj/version'
BOOTSTUB = 'panda_tici/board/obj/bootstub.panda.bin'
# Both images are required: the bootstub and the signed app (the guard refuses while the bootstub build is pending).
OUTPUTS = (SIGNED, ELF, BOOTSTUB)
LINK_GATE = 'panda_tici/f4_link_gate.py'

# Independent copy of the documented F4 inventory rule (panda_tici/build_identity_f4.py).
SCOPES = ('panda_tici', 'opendbc_repo/opendbc/safety')
EXTRA = ('common/version.h',)
SKIP_PARTS = {'.git', '__pycache__', '.pytest_cache', 'obj', 'coverage-out', 'cppcheck', 'tests'}
SKIP_NAMES = {'.sconsign.dblite', 'compile_commands.json', '.output.log', 'cppcheck-addon-ctu-file-list', 'new_table',
              'coverage.info', SOURCE_MANIFEST}
SKIP_SUFFIXES = ('.pyc', '.o', '.so', '.os', '.d', '.a', '.tmp', '.gcda', '.gcno', '.log', '.dump', '.ctu-info', '.gcov',
                 '.profraw', '.profdata')


def require(condition, message):
  if not condition:
    raise ValueError(message)


def sha(data):
  return hashlib.sha256(data).hexdigest()


def read_json(path):
  return json.loads(path.read_text())


def run_git(root, *args):
  return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


def skipped(name):
  if set(name.parts) & SKIP_PARTS:
    return True
  n = name.name
  if n in SKIP_NAMES or n.endswith(SKIP_SUFFIXES) or '.o-' in n or '.os-' in n:
    return True
  return n.endswith('.py') and (n.startswith('test_') or n == 'conftest.py')


def inventory(root):
  names = set(EXTRA)
  for directory in SCOPES:
    require((root / directory).is_dir(), f'missing source scope: {directory}')
    for path in (root / directory).rglob('*'):
      name = path.relative_to(root)
      if path.is_file() and not skipped(name):
        names.add(name.as_posix())
  for name in names:
    require((root / name).is_file(), f'missing source input: {name}')
  return {name: sha((root / name).read_bytes()) for name in sorted(names)}


def source_identity(root, manifest, candidate):
  require(re.fullmatch('[0-9a-f]{40}', candidate) is not None, 'candidate must be full source SHA')
  require(manifest.get('schema') == 1 and manifest.get('target') == TARGET, 'source manifest schema or target')
  require(manifest.get('source_commit') == candidate, 'source manifest candidate mismatch')
  require(manifest.get('dirty') is False, 'dirty or missing source cleanliness')
  files = inventory(root)
  fingerprint = sha(json.dumps(files, sort_keys=True, separators=(',', ':')).encode())
  require(manifest.get('files') == files, 'source inventory mismatch')
  require(manifest.get('source_sha256') == fingerprint, 'source fingerprint mismatch')
  require(manifest.get('version') == (root / 'common/version.h').read_text().strip(), 'source version mismatch')
  return f'DEV-{candidate}-c-{fingerprint[:8]}-DEBUG'


def sconscript_flags(text):
  return tuple(re.findall(r'"(-[^"\n]*)"', text))


def build_policy(root):
  """Pinned signing certificates and F4 SConscript build flags. Never prints key material."""
  for name, want in PINNED_CERTS.items():
    path = root / name
    require(path.is_file() and sha(path.read_bytes()) == want, f'signing certificate changed or missing: {name}')
  path = root / SCONSCRIPT
  require(path.is_file(), 'missing panda_tici SConscript')
  text = path.read_text()
  require(sconscript_flags(text) == PINNED_BUILD_FLAGS, 'SConscript build flags changed')
  for line in PINNED_SIGNING_LINES:
    require(line in text, 'SConscript signing selection changed')


def checkout_policy(root, candidate):
  require(Path(run_git(root, 'rev-parse', '--show-toplevel')).resolve() == root.resolve(), 'not actual source checkout')
  require(run_git(root, 'rev-parse', 'HEAD') == candidate, 'checkout HEAD is not candidate source commit')
  status = run_git(root, 'status', '--porcelain', '--untracked-files=all', '--', '.', ':!' + SOURCE_MANIFEST,
                   ':!panda_tici/board/obj', ':!panda_tici/.sconsign.dblite', ':!panda_tici/compile_commands.json')
  require(not status, 'source checkout dirty (excluding documented generated outputs only)')
  build_policy(root)


def compile_policy(build):
  entries = read_json(build / COMPILE_DB)
  require(isinstance(entries, list) and entries, 'missing compilation evidence')
  matches = [x for x in entries if x.get('file', '').replace('\\', '/').endswith('board/main.c')]
  require(matches, 'missing compile command for board/main.c')
  for entry in matches:
    tokens = entry.get('arguments') or shlex.split(entry.get('command', ''))
    require(isinstance(tokens, list) and all(isinstance(x, str) for x in tokens), 'invalid compile command')
    require('-DALLOW_DEBUG' in tokens and '-DSTM32F4' in tokens and '-DSTM32F413xx' in tokens,
            'DEBUG/ALLOW_DEBUG or F4 compile evidence missing')
    require(not any(x.startswith(('-UALLOW_DEBUG', '-DALLOW_DEBUG=')) for x in tokens), 'conflicting DEBUG flags')
    require(not any(x.startswith(('-DSTM32H7', '-DPANDA_BODY')) for x in tokens), 'H7 or body flags in the F4 build')


def load_link_gate(root):
  spec = importlib.util.spec_from_file_location('f4_link_gate', Path(root) / LINK_GATE)
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


def artifact_evidence(build, source_manifest, version, key, link_gate):
  record = read_json(build / ARTIFACT_MANIFEST)
  require(record.get('target') == TARGET, 'artifact target mismatch')
  require(record.get('source_commit') == source_manifest['source_commit'], 'artifact source commit mismatch')
  require(record.get('source_sha256') == source_manifest['source_sha256'], 'artifact source fingerprint mismatch')
  require(record.get('version') == version, 'artifact version mismatch')
  require(record.get('toolchain') == PINNED_TOOLCHAIN, 'toolchain version mismatch')
  require((build / BOOTSTUB).is_file(), BOOTSTUB_MISSING)
  hashes = {name: sha((build / name).read_bytes()) for name in OUTPUTS}
  require(record.get('sha256') == hashes, 'artifact SHA256 manifest mismatch')
  require((build / VERSION_FILE).read_text() == version, 'generated version file mismatch')
  compile_policy(build)
  signed = (build / SIGNED).read_bytes()
  verify_signed(signed, version, key)
  elf = (build / ELF).read_bytes()
  require(elf.startswith(b'\x7fELF') and version.encode() + b'\x00' in elf, 'ELF source identity missing')
  require(TOOLCHAIN_COMMENT in elf, 'ELF toolchain version mismatch')
  try:
    _report, fails = link_gate.evaluate(elf, len(signed))
  except Exception as exc:  # parse problems fail closed
    raise ValueError(f'F4 size gate could not read the ELF: {exc}') from None
  require(not fails, 'F4 size gate failed: ' + '; '.join(fails))
  check_bootstub(link_gate, (build / BOOTSTUB).read_bytes(), version)
  return hashes


def verify(source, archive, artifacts, repeat, candidate):
  source, archive, artifacts, repeat = (Path(x).resolve() for x in (source, archive, artifacts, repeat))
  require(artifacts != repeat, 'repeat build must be separate preserved evidence directory')
  checkout_policy(source, candidate)
  manifest = read_json(source / SOURCE_MANIFEST)
  version = source_identity(source, manifest, candidate)
  require(read_json(archive / SOURCE_MANIFEST) == manifest, 'archive/source manifest mismatch')
  require(source_identity(archive, manifest, candidate) == version, 'archive identity mismatch')
  build_policy(archive)
  key = debug_public_key(source / 'panda/board/crypto/certs/debug.pub')
  link_gate = load_link_gate(source)
  first = artifact_evidence(artifacts, manifest, version, key, link_gate)
  second = artifact_evidence(repeat, manifest, version, key, link_gate)
  require(first == second, 'native firmware repeat builds differ')
  return dict(status='pass', target=TARGET, source_sha=candidate, source_commit=candidate,
              source_sha256=manifest['source_sha256'], version=version, toolchain=PINNED_TOOLCHAIN, sha256=first,
              scope='local evidence only; no hardware or safety certification')


def main(argv=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  for name in ('source', 'archive', 'artifacts', 'repeat'):
    parser.add_argument('--' + name, type=Path, required=True)
  parser.add_argument('--candidate', required=True)
  args = parser.parse_args(argv)
  try:
    result = verify(args.source, args.archive, args.artifacts, args.repeat, args.candidate)
  except (ValueError, OSError, subprocess.SubprocessError, TypeError, KeyError) as exc:
    print(json.dumps(dict(status='fail', reason=str(exc))), file=sys.stderr)
    return 1
  print(json.dumps(result, sort_keys=True, indent=2))
  return 0


if __name__ == '__main__':
  raise SystemExit(main())
