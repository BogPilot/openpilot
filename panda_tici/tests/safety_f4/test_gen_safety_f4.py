#!/usr/bin/env python3
"""gen_safety_f4.py: deterministic, removal-only, fails closed, and --check catches drift."""
import difflib
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest

from f4_common import PANDA_TICI

spec = importlib.util.spec_from_file_location('gen_safety_f4', PANDA_TICI / 'gen_safety_f4.py')
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

REMOVABLE = (
  re.compile(r'^#include "opendbc/safety/modes/\w+\.h"$'),
  re.compile(r'^\s*\{SAFETY_\w+, &\w+_hooks\},$'),
  re.compile(r'^#ifdef ALLOW_DEBUG$'),
  re.compile(r'^#endif$'),
)


class TestGenSafetyF4(unittest.TestCase):
  def setUp(self):
    self.live = gen.SOURCE.read_text()

  def test_committed_header_is_current(self):
    self.assertEqual(gen.check(), [])

  def test_deterministic(self):
    self.assertEqual(gen.generate(self.live), gen.generate(self.live))

  def test_only_mode_includes_and_registry_rows_removed(self):
    text = gen.generate(self.live)
    self.assertTrue(text.endswith(gen.FOOTER))
    out = text[:-len(gen.FOOTER)].split('\n')
    self.assertRegex(out[0], gen.HEADER_RE)
    removed, added = [], []
    for line in difflib.ndiff(self.live.split('\n'), out[1:]):
      if line.startswith('- '):
        removed.append(line[2:])
      elif line.startswith('+ '):
        added.append(line[2:])
    self.assertEqual(added, [])
    self.assertGreater(len(removed), 0)
    for line in removed:
      self.assertTrue(any(p.match(line) for p in REMOVABLE), line)
    # the kept modes' includes and every core function survive
    for keep in ('modes/defaults.h', 'modes/tesla.h', 'modes/elm327.h', 'void safety_tick(void)',
                 'bool safety_tx_hook(', 'bool safety_rx_hook(', 'int safety_fwd_hook(', 'int set_safety_hooks('):
      self.assertIn(keep, '\n'.join(out))

  def test_registry_is_exactly_tesla_elm327_silent_nooutput(self):
    body = gen.generate(self.live).split(gen.REG_START, 1)[1].split('};', 1)[0]
    rows = re.findall(r'\{(SAFETY_\w+), &(\w+)\}', body)
    self.assertEqual(tuple(rows), gen.EXPECTED_REGISTRY)
    self.assertNotIn('ALLOW_DEBUG', body)

  def test_check_fails_on_hand_edit(self):
    with tempfile.TemporaryDirectory() as d:
      out = Path(d) / 'safety_f4.h'
      out.write_text(gen.generate(self.live).replace('controls_allowed = false;', 'controls_allowed = true;', 1))
      problems = gen.check(gen.SOURCE, out)
      self.assertTrue(any('differs from a fresh generation' in p for p in problems), problems)

  def test_check_fails_when_live_source_changes(self):
    with tempfile.TemporaryDirectory() as d:
      src = Path(d) / 'safety.h'
      out = Path(d) / 'safety_f4.h'
      out.write_text(gen.generate(self.live))
      src.write_text(self.live.replace('const int MAX_WRONG_COUNTERS = 5;', 'const int MAX_WRONG_COUNTERS = 50;'))
      problems = gen.check(src, out)
      self.assertTrue(any('safety.h changed' in p for p in problems), problems)

  def test_check_fails_when_missing(self):
    self.assertEqual(gen.check(gen.SOURCE, Path('/nonexistent/safety_f4.h')), ['missing safety_f4.h'])

  def test_refuses_unknown_mode_reference(self):
    bad = self.live.replace('// all the safety modes', '// all the safety modes\n#  include "opendbc/safety/modes/foo.h"')
    with self.assertRaises(gen.GenError):
      gen.generate(bad)

  def test_refuses_missing_tesla_row(self):
    bad = self.live.replace('    {SAFETY_TESLA, &tesla_hooks},\n', '')
    with self.assertRaises(gen.GenError):
      gen.generate(bad)

  def test_refuses_tesla_row_moved_under_allow_debug(self):
    bad = self.live.replace('    {SAFETY_TESLA, &tesla_hooks},\n', '').replace(
      '#ifdef ALLOW_DEBUG\n', '#ifdef ALLOW_DEBUG\n    {SAFETY_TESLA, &tesla_hooks},\n')
    with self.assertRaises(gen.GenError):
      gen.generate(bad)

  def test_refuses_unexpected_registry_line(self):
    bad = self.live.replace('    {SAFETY_TESLA, &tesla_hooks},\n', '    {SAFETY_TESLA, &tesla_hooks},\n    COND_ROW(x)\n')
    with self.assertRaises(gen.GenError):
      gen.generate(bad)

  def test_refuses_cr(self):
    with self.assertRaises(gen.GenError):
      gen.generate(self.live.replace('\n', '\r\n'))


if __name__ == '__main__':
  unittest.main()
