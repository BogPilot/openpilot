#!/usr/bin/env python3
"""The build and every reader agree on one firmware image path: panda_tici/board/obj/panda.bin.signed."""
import ast
import os
import re
import unittest

from f4_fakes import REPO
from panda_tici.python import constants

PANDA_TICI = REPO / 'panda_tici'
EXPECTED_APP = 'board/obj/panda.bin.signed'
EXPECTED_BOOTSTUB = 'board/obj/bootstub.panda.bin'


def sconscript_constants():
  tree = ast.parse((PANDA_TICI / 'SConscript').read_text())
  out = {}
  for node in tree.body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
       and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
      out[node.targets[0].id] = node.value.value
  return out


class TestImagePaths(unittest.TestCase):
  def test_build_writes_the_path_python_reads(self):
    sc = sconscript_constants()
    self.assertEqual(os.path.normpath(sc['APP_IMAGE']), EXPECTED_APP)
    self.assertEqual(os.path.normpath(sc['BOOTSTUB_IMAGE']), EXPECTED_BOOTSTUB)
    self.assertEqual(os.path.relpath(constants.APP_IMAGE, PANDA_TICI), EXPECTED_APP)
    self.assertEqual(os.path.relpath(constants.BOOTSTUB_IMAGE, PANDA_TICI), EXPECTED_BOOTSTUB)
    self.assertEqual(os.path.relpath(constants.VERSION_FILE, PANDA_TICI), 'board/obj/version')
    self.assertIn('open("board/obj/version", "w")', (PANDA_TICI / 'SConscript').read_text())

  def test_image_published_only_after_signed_gate(self):
    text = (PANDA_TICI / 'SConscript').read_text()
    self.assertIn('bootstub_image = env.Command(BOOTSTUB_IMAGE, [bs_bin, bs_ok], Copy("$TARGET", "$SOURCE"))', text)
    self.assertIn('Default(app_image, bootstub_image)', text)
    self.assertIn('env.Command(APP_IMAGE, [signed, signed_ok], Copy("$TARGET", "$SOURCE"))', text)
    # the signer writes only the unchecked copy
    self.assertRegex(text, r'signed = env\.Command\(f"\{project_dir\}/\{project_name\}\.bin\.signed\.unchecked"')
    self.assertEqual(text.count('APP_IMAGE'), 2)

  def test_pandad_cpp_reads_the_same_file_when_wired(self):
    cc = (REPO / 'openpilot' / 'selfdrive' / 'pandad' / 'panda.cc').read_text()
    m = re.search(r'"((?:\.\./)+panda_tici/board/obj/)"\s*\)\s*\+\s*fn', cc)
    if m is None:
      self.skipTest('pandad C++ up_to_date() is not wired to panda_tici in this tree yet')
    pandad_dir = REPO / 'openpilot' / 'selfdrive' / 'pandad'   # pandad runs with this cwd
    resolved = os.path.normpath(os.path.join(pandad_dir, m.group(1), 'panda.bin.signed'))
    self.assertEqual(resolved, os.path.normpath(constants.APP_IMAGE))


if __name__ == '__main__':
  unittest.main()
