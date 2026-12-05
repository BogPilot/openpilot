#!/usr/bin/env python3
"""pandad.py must never reset into DFU, recover or flash the comma 3 panda unless the panda_tici flasher is present
and its self check passes."""
import ast
import sys
import types
import unittest
from unittest import mock

from pandad_loader import PANDAD_PY, load_pandad

NO_FLASHER = {'panda_tici.python': None}  # None in sys.modules makes the import fail


def flasher(problems=None, exc=None):
  def flasher_problems():
    if exc is not None:
      raise exc
    return problems or []
  return {'panda_tici.python': types.SimpleNamespace(flasher_problems=flasher_problems)}


class TestPandadFlashGuard(unittest.TestCase):
  def assert_nothing_touched(self, stubs):
    stubs.HARDWARE.recover_internal_panda.assert_not_called()
    stubs.HARDWARE.reset_internal_panda.assert_not_called()
    stubs.Panda.assert_not_called()
    stubs.Panda.wait_for_dfu.assert_not_called()
    stubs.Panda.wait_for_panda.assert_not_called()
    stubs.PandaDFU.assert_not_called()

  def refused(self, modules):
    pandad, stubs, base = load_pandad()
    with mock.patch.dict(sys.modules, {**base, **modules}):
      with self.assertRaises(pandad.C3FlashRefused):
        pandad.flash_panda()
    self.assert_nothing_touched(stubs)
    self.assertTrue(stubs.cloudlog.error.called)
    return stubs

  def test_refused_without_flasher(self):
    self.refused(NO_FLASHER)

  def test_refused_when_self_check_fails(self):
    stubs = self.refused(flasher(problems=['image missing']))
    self.assertIn('image missing', stubs.cloudlog.error.call_args[0][0])

  def test_refused_when_self_check_raises(self):
    self.refused(flasher(exc=OSError('boom')))

  def test_refused_when_self_check_returns_non_empty_iterable(self):
    self.refused(flasher(problems=('x',)))

  def test_allowed_only_with_clean_self_check(self):
    pandad, stubs, base = load_pandad()
    stubs.Panda.wait_for_dfu.return_value = True
    stubs.Panda.wait_for_panda.return_value = True
    with mock.patch.dict(sys.modules, {**base, **flasher(problems=[])}):
      pandad.flash_panda()
    stubs.HARDWARE.recover_internal_panda.assert_called_once()

  def test_guard_runs_before_any_device_call(self):
    tree = ast.parse(PANDAD_PY.read_text())
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    body = funcs['flash_panda'].body
    first = body[1] if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) else body[0]
    self.assertEqual(ast.unparse(first) if hasattr(ast, 'unparse') else first.value.func.id, 'require_c3_flasher()')
    # recover / flash / DFU only happen inside flash_panda
    for name, fn in funcs.items():
      if name == 'flash_panda':
        continue
      text = ast.get_source_segment(PANDAD_PY.read_text(), fn)
      for call in ('recover_internal_panda', '.recover(', '.flash(', 'PandaDFU(', 'wait_for_dfu'):
        self.assertNotIn(call, text, f'{call} outside flash_panda in {name}')


if __name__ == '__main__':
  unittest.main()
