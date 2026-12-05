#!/usr/bin/env python3
"""Files imported from comma's F4-era panda: unchanged unless listed in MODIFIED, and no key material in the tree."""
import hashlib
import json
import unittest

from f4_common import PANDA_TICI

# Imported files deliberately changed for this branch (each change is described in docs/tesla/DIVERGENCES_C3.md).
MODIFIED = {
  'SConscript',                            # F4-only build, identity, pins, link gate, shared keys
  'board/bootstub.c',                      # F4-only guard
  'board/can.h',                           # dlc_to_len comes from the shim
  'board/can_comms.h',                     # host frames longer than 8 bytes are dropped
  'board/can_declarations.h',              # CANPacket_t comes from the shim
  'board/drivers/can_common.h',            # shared ignition.h (legacy Tesla 0x348)
  'board/drivers/can_common_declarations.h',
  'board/main.c',                          # F4 guard, safety_f4.h, safety_tick(), relay fault reporting
  'tests/libpanda/SConscript',             # shim first on the include path
  'tests/libpanda/panda.c',                # safety_f4.h
}


class TestUpstreamF4(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.manifest = json.loads((PANDA_TICI / 'UPSTREAM_F4.json').read_text())

  def test_imported_files_unchanged_unless_listed(self):
    for name, sha in sorted(self.manifest['files'].items()):
      p = PANDA_TICI / name
      self.assertTrue(p.is_file(), name)
      same = hashlib.sha256(p.read_bytes()).hexdigest() == sha
      if name in MODIFIED:
        self.assertFalse(same, f'{name} is listed as modified but matches the import')
      else:
        self.assertTrue(same, f'{name} changed since import: list it in MODIFIED and document it')

  def test_modified_entries_are_imported_files(self):
    self.assertEqual(MODIFIED - set(self.manifest['files']), set())

  def test_no_h7_or_jungle_sources(self):
    for p in PANDA_TICI.rglob('*'):
      rel = p.relative_to(PANDA_TICI).as_posix()
      self.assertNotIn('stm32h7', rel)
      self.assertNotIn('jungle', rel)
      self.assertNotIn('fdcan', rel)

  def test_no_keys_in_tree(self):
    # Signing keys stay where they already are (panda/board/crypto/certs); never duplicated here.
    pem_private = b'PRIVATE' + b' KEY-----'  # split so this file does not match itself
    for p in PANDA_TICI.rglob('*'):
      if p.is_file() and '__pycache__' not in p.parts:
        self.assertNotIn(pem_private, p.read_bytes(), p)
        self.assertNotEqual(p.parent.name, 'certs', p)


if __name__ == '__main__':
  unittest.main()
