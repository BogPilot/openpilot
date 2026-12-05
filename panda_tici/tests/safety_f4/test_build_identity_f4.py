#!/usr/bin/env python3
"""F4 firmware source identity: format, dirty state, archive verification and source pins (fail closed)."""
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from f4_common import PANDA_TICI, REPO

spec = importlib.util.spec_from_file_location('identity_f4', PANDA_TICI / 'build_identity_f4.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

REAL = ('opendbc_repo/opendbc/safety/can.h', 'opendbc_repo/opendbc/safety/safety.h',
        'panda_tici/gen_safety_f4.py', 'panda_tici/board/safety_f4.h', 'panda_tici/build_identity_f4.py')
VERSION_RE = re.compile(r'^DEV-[0-9a-f]{40}-[cd]-[0-9a-f]{8}-DEBUG$')


class IdentityF4Test(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.root = Path(self.tmp.name) / 'source'
    for name in REAL:
      p = self.root / name
      p.parent.mkdir(parents=True, exist_ok=True)
      shutil.copyfile(REPO / name, p)
    for name in ('panda_tici/board/main.c', 'panda/board/main.c', *m.EXTRA):
      p = self.root / name
      p.parent.mkdir(parents=True, exist_ok=True)
      p.write_text('test source\n')
    self.git('init', '-q')
    self.commit()

  def git(self, *args):
    return subprocess.check_output(['git', '-C', str(self.root), *args])

  def commit(self):
    self.git('add', '-A')
    self.git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
             'commit', '-qm', 'source')

  def export(self):
    data = m.capture(self.root)
    (self.root / m.MANIFEST).write_text(json.dumps(data))
    return data

  def archive(self):
    dest = Path(self.tmp.name) / 'archive'
    shutil.copytree(self.root, dest, ignore=shutil.ignore_patterns('.git'))
    return dest

  def test_clean_checkout_version(self):
    v = m.firmware_version(self.root)
    self.assertRegex(v, VERSION_RE)
    self.assertEqual(len(v), 61)
    self.assertIn(self.git('rev-parse', 'HEAD').decode().strip(), v)
    self.assertIn('-c-', v)

  def test_untracked_file_is_dirty(self):
    (self.root / 'panda_tici' / 'board' / 'new.h').write_text('x\n')
    self.assertIn('-d-', m.firmware_version(self.root))

  def test_test_only_edit_keeps_content_hash(self):
    before = m.identity(self.root)['source_sha256']
    t = self.root / 'panda_tici' / 'tests' / 'safety_f4' / 'test_x.py'
    t.parent.mkdir(parents=True)
    t.write_text('pass\n')
    self.commit()
    self.assertEqual(m.identity(self.root)['source_sha256'], before)

  def test_obj_outputs_ignored(self):
    before = m.identity(self.root)
    o = self.root / 'panda_tici' / 'board' / 'obj' / 'version'
    o.parent.mkdir(parents=True)
    o.write_text('DEV-x\n')
    after = m.identity(self.root)
    self.assertEqual(after['source_sha256'], before['source_sha256'])
    self.assertFalse(after['dirty'])

  def test_h7_tree_not_in_f4_scope(self):
    before = m.identity(self.root)['source_sha256']
    (self.root / 'panda' / 'board' / 'main.c').write_text('changed\n')
    self.commit()
    self.assertEqual(m.identity(self.root)['source_sha256'], before)

  def test_f4_source_change_changes_hash(self):
    before = m.identity(self.root)['source_sha256']
    (self.root / 'panda_tici' / 'board' / 'main.c').write_text('changed\n')
    self.commit()
    self.assertNotEqual(m.identity(self.root)['source_sha256'], before)

  def test_archive_requires_manifest(self):
    with self.assertRaisesRegex(ValueError, 'requires verified'):
      m.identity(self.archive())

  def test_archive_reproduces(self):
    self.export()
    self.assertEqual(m.firmware_version(self.archive()), m.firmware_version(self.root))

  def test_archive_one_byte_change_fails(self):
    self.export()
    a = self.archive()
    p = a / 'panda_tici' / 'board' / 'main.c'
    p.write_bytes(p.read_bytes()[:-1] + b'!')
    with self.assertRaisesRegex(ValueError, 'does not match manifest'):
      m.identity(a)

  def test_archive_extra_file_fails(self):
    self.export()
    a = self.archive()
    (a / 'panda_tici' / 'board' / 'extra.h').write_text('x\n')
    with self.assertRaisesRegex(ValueError, 'does not match manifest'):
      m.identity(a)

  def test_archive_rejects_other_target_manifest(self):
    data = self.export()
    data['target'] = 'h7'
    a = self.archive()
    (a / m.MANIFEST).write_text(json.dumps(data))
    with self.assertRaisesRegex(ValueError, 'invalid source manifest'):
      m.identity(a)

  def test_stale_manifest_in_checkout_fails(self):
    self.export()
    (self.root / 'panda_tici' / 'board' / 'main.c').write_text('changed\n')
    with self.assertRaisesRegex(ValueError, 'stale'):
      m.identity(self.root)

  def test_pin_can_h_change_fails(self):
    p = self.root / 'opendbc_repo' / 'opendbc' / 'safety' / 'can.h'
    p.write_text(p.read_text().replace('64U', '8U'))
    with self.assertRaisesRegex(ValueError, 're-review the F4 can.h shim'):
      m.identity(self.root)

  def test_pin_safety_h_change_fails(self):
    p = self.root / 'opendbc_repo' / 'opendbc' / 'safety' / 'safety.h'
    p.write_text(p.read_text().replace('const int MAX_WRONG_COUNTERS = 5;', 'const int MAX_WRONG_COUNTERS = 6;'))
    with self.assertRaisesRegex(ValueError, 'safety.h changed'):
      m.identity(self.root)

  def test_pin_hand_edited_safety_f4_fails(self):
    p = self.root / 'panda_tici' / 'board' / 'safety_f4.h'
    p.write_text(p.read_text().replace('controls_allowed = false;', 'controls_allowed = true;', 1))
    with self.assertRaisesRegex(ValueError, 'fresh generation'):
      m.identity(self.root)

  def test_real_tree_pins_hold(self):
    self.assertEqual(m.source_pins(REPO), [])


if __name__ == '__main__':
  unittest.main()
