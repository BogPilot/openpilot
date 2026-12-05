#!/usr/bin/env python3
"""The default F4 build makes the bootstub as well as the app, and everything the bootstub includes is in the tree."""
import ast
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from f4_common import PANDA_TICI, REPO, nice_cmd

SCONSCRIPT = PANDA_TICI / 'SConscript'
BOOTSTUB_C = PANDA_TICI / 'board' / 'bootstub.c'
# compiler-provided headers some sources include with quotes (hash-internal.h: "stdint.h")
FREESTANDING = {'stdint.h', 'stdbool.h', 'stddef.h'}
CRYPTO_FILES = ('hash-internal.h', 'rsa.c', 'rsa.h', 'sha.c', 'sha.h')
# Include path of the F4 build, in SConscript order: SHIM, Dir("./"), ./board/stm32f4/inc, opendbc.INCLUDE_PATH
INCLUDE_DIRS = (PANDA_TICI / 'board' / 'f4_shim', PANDA_TICI, PANDA_TICI / 'board' / 'stm32f4' / 'inc', REPO / 'opendbc_repo')

STUB_CERT = '''#pragma once
RSAPublicKey debug_rsa_key = { .len = 0x20, .n0inv = 0U, .n = {0U}, .rr = {0U}, .exponent = 65537, };
RSAPublicKey release_rsa_key = { .len = 0x20, .n0inv = 0U, .n = {0U}, .rr = {0U}, .exponent = 65537, };
'''
STUB_VERSION = '#pragma once\nextern const uint8_t gitversion[8];\nconst uint8_t gitversion[8] = "DEV-SYN";\n'


def code():
  return re.sub(r'#[^\n]*', '', SCONSCRIPT.read_text())


def sconscript_value(name):
  for node in ast.parse(SCONSCRIPT.read_text()).body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], 'id', None) == name:
      return ast.literal_eval(node.value)
  raise AssertionError(f'{name} not assigned in SConscript')


def quoted_includes(path):
  text = re.sub(r'/\*.*?\*/', '', path.read_text(), flags=re.S)
  return re.findall(r'^\s*#\s*include\s+"([^"]+)"', text, re.M)


def resolve(include, including_file):
  for d in (including_file.parent, *INCLUDE_DIRS):
    if (d / include).is_file():
      return d / include
  return None


class TestBootstubBuild(unittest.TestCase):
  def test_bootstub_is_a_default_target(self):
    c = code()
    self.assertRegex(c, r'bs_elf = bs_env\.Program\(f"\{project_dir\}/bootstub\.elf"')
    self.assertIn('bs_bin = bs_env.Objcopy(f"{project_dir}/bootstub.bin", bs_elf)', c)
    self.assertIn('bootstub_image = env.Command(BOOTSTUB_IMAGE, [bs_bin, bs_ok], Copy("$TARGET", "$SOURCE"))', c)
    self.assertIn('bs_ok = env.Command(f"{project_dir}/bootstub_gate.ok", bs_bin, check_bootstub)', c)
    self.assertIn('Default(app_image, bootstub_image)', c)
    self.assertEqual(os.path.normpath(sconscript_value('BOOTSTUB_IMAGE')), 'board/obj/bootstub.panda.bin')

  def test_bootstub_links_the_crypto_it_includes(self):
    sources = sconscript_value('BOOTSTUB_CRYPTO')
    self.assertEqual(sorted(os.path.basename(s) for s in sources), ['rsa.c', 'sha.c'])
    for s in sources:
      self.assertTrue((PANDA_TICI / s).is_file(), s)
    self.assertIn('for src in BOOTSTUB_CRYPTO]', code())
    self.assertIn('bs_env.Object(f"{project_dir}/bootstub.o", "./board/bootstub.c")', code())

  def test_include_path(self):
    m = re.search(r'CPPPATH=\[([^\]]*)\]', code())
    self.assertEqual([x.strip() for x in m.group(1).split(',')],
                     ['SHIM', 'Dir("./")', '"./board/stm32f4/inc"', 'opendbc.INCLUDE_PATH'])

  def test_every_bootstub_crypto_include_resolves(self):
    crypto = [i for i in quoted_includes(BOOTSTUB_C) if i.startswith('crypto/')]
    self.assertEqual(sorted(crypto), ['crypto/rsa.h', 'crypto/sha.h'])
    # the crypto headers and everything they include (the full include closure is compiled by the clang check)
    todo, seen = [(inc, BOOTSTUB_C) for inc in crypto], set()
    while todo:
      inc, f = todo.pop()
      if inc in FREESTANDING:
        continue
      p = resolve(inc, f)
      self.assertIsNotNone(p, f'{inc} (from {f.relative_to(REPO)}) not found on the include path')
      if p not in seen:
        seen.add(p)
        todo += [(i, p) for i in quoted_includes(p)]
    self.assertEqual(sorted(x.name for x in seen), ['hash-internal.h', 'rsa.h', 'sha.h'])
    for s in sconscript_value('BOOTSTUB_CRYPTO'):
      for inc in quoted_includes(PANDA_TICI / s):
        if inc in FREESTANDING:
          continue
        self.assertIsNotNone(resolve(inc, PANDA_TICI / s), f'{inc} (from {s})')

  def test_crypto_matches_the_signer(self):
    # The bootstub verifies what panda/board/crypto/sign.py signs: same RSA/SHA sources byte for byte.
    for name in CRYPTO_FILES:
      self.assertEqual((PANDA_TICI / 'crypto' / name).read_bytes(),
                       (REPO / 'panda' / 'board' / 'crypto' / name).read_bytes(), name)
    self.assertFalse((PANDA_TICI / 'crypto' / 'certs').exists())
    self.assertFalse((PANDA_TICI / 'crypto' / 'sign.py').exists())

  def test_bootstub_size_limit_matches_python(self):
    import sys
    sys.path.insert(0, str(REPO))
    from panda_tici.python import constants
    self.assertEqual(sconscript_value('BOOTSTUB_MAX_BYTES'), constants.BOOTSTUB_MAX_BYTES)
    self.assertEqual(constants.BOOTSTUB_MAX_BYTES, 0x4000)

  @unittest.skipUnless(shutil.which('clang'), 'clang not installed')
  def test_bootstub_and_crypto_syntax_arm(self):
    """Front end only (-fsyntax-only, no object written) with the F4 flags; the real build needs arm-none-eabi-gcc."""
    flags = ['--target=arm-none-eabi', '-mcpu=cortex-m4', '-mfloat-abi=hard', '-mfpu=fpv4-sp-d16', '-mthumb',
             '-mlittle-endian', '-DSTM32F4', '-DSTM32F413xx', '-DBOOTSTUB', '-Wall', '-Wextra', '-Wstrict-prototypes',
             '-Werror', '-nostdlib', '-ffreestanding', '-fno-builtin', '-std=gnu11', '-Os', '-fsyntax-only']
    with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as d:
      os.makedirs(os.path.join(d, 'board', 'obj'))
      with open(os.path.join(d, 'board', 'obj', 'cert.h'), 'w') as f:
        f.write(STUB_CERT)
      with open(os.path.join(d, 'board', 'obj', 'gitversion.h'), 'w') as f:
        f.write(STUB_VERSION)
      incs = [a for p in (*INCLUDE_DIRS, d) for a in ('-I', str(p))]
      for src in ('board/bootstub.c', *sconscript_value('BOOTSTUB_CRYPTO')):
        for extra in ([], ['-DALLOW_DEBUG']):
          r = subprocess.run(nice_cmd(['clang', *flags, *extra, *incs, str(PANDA_TICI / src)]),
                             capture_output=True, text=True)
          if 'unknown target' in r.stderr or 'is not a recognized processor' in r.stderr:
            self.skipTest('clang has no ARM target')
          self.assertEqual(r.returncode, 0, f'{src} {extra}: {r.stderr[-2000:]}')


if __name__ == '__main__':
  unittest.main()
