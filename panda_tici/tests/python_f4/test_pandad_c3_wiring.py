#!/usr/bin/env python3
"""pandad.py on a comma 3 uses panda_tici.python, never flashes a refused panda, and hands the last seen hw type to
the DFU recovery check."""
import sys
import unittest
from unittest import mock

from pandad_loader import PANDAD_PY, load_pandad


class Stop(BaseException):
  pass


class TestPandadC3Wiring(unittest.TestCase):
  def test_uses_panda_tici_library_only(self):
    text = PANDAD_PY.read_text()
    self.assertIn('from panda_tici.python import Panda, PandaDFU, PandaFirmwareMismatch, PandaRefused', text)
    self.assertNotRegex(text, r'^\s*(from panda import|import panda\b)', 'H7 panda library imported')

  def test_refused_panda_state(self):
    pandad, stubs, base = load_pandad()
    stubs.Panda.wait_for_panda.return_value = True
    stubs.Panda.side_effect = stubs.PandaRefused('hw type 7', 7)
    with mock.patch.dict(sys.modules, base):
      self.assertEqual(pandad.panda_state(0.1), pandad.REFUSED)
      self.assertEqual(pandad.last_hw_type, 7)
      # a refused board stays refused for DFU recovery too
      stubs.Panda.wait_for_dfu.return_value = True
      with self.assertRaises(stubs.PandaRefused):  # (mock DFU; the real one refuses hw type 7 before any erase)
        pandad.flash_panda()
    stubs.PandaDFU.return_value.__enter__.return_value.recover.assert_called_once_with(hw_type_seen=7)
    self.assertEqual(pandad.next_action(pandad.REFUSED, 0), 'refuse')
    self.assertEqual(pandad.next_action(pandad.REFUSED, 99), 'refuse')

  def test_main_loop_never_flashes_or_runs_pandad_for_refused_panda(self):
    pandad, stubs, base = load_pandad()
    with mock.patch.dict(sys.modules, base), \
         mock.patch.object(pandad, 'panda_state', return_value=pandad.REFUSED), \
         mock.patch.object(pandad, 'flash_panda') as flash, \
         mock.patch.object(pandad, 'backoff_s', side_effect=Stop), \
         mock.patch.object(pandad.subprocess, 'Popen') as popen, \
         mock.patch.object(pandad.signal, 'signal'):
      with self.assertRaises(Stop):
        pandad.main()
    flash.assert_not_called()
    popen.assert_not_called()
    stubs.HARDWARE.recover_internal_panda.assert_not_called()
    stubs.PandaDFU.assert_not_called()

  def test_dos_on_other_firmware_is_reflashed(self):
    pandad, stubs, base = load_pandad()
    stubs.Panda.wait_for_panda.return_value = True
    stubs.Panda.side_effect = stubs.PandaFirmwareMismatch('packet versions (17, 4, 5)', 6)
    with mock.patch.dict(sys.modules, base):
      self.assertEqual(pandad.panda_state(0.1), pandad.OUT_OF_DATE)
      self.assertEqual(pandad.last_hw_type, 6)
    self.assertEqual(pandad.next_action(pandad.OUT_OF_DATE, 0), 'flash')

  def test_last_hw_type_reaches_dfu_recovery(self):
    pandad, stubs, base = load_pandad()
    stubs.Panda.wait_for_panda.return_value = True
    p = stubs.Panda.return_value.__enter__.return_value
    p.hw_type, p.bootstub = 6, True
    with mock.patch.dict(sys.modules, base):
      self.assertEqual(pandad.panda_state(0.1), pandad.BOOTSTUB)
      self.assertEqual(pandad.last_hw_type, 6)
      stubs.Panda.wait_for_dfu.return_value = True
      pandad.flash_panda()
    dfu = stubs.PandaDFU.return_value.__enter__.return_value
    dfu.recover.assert_called_once_with(hw_type_seen=6)

  def test_never_seen_panda_recovers_with_unknown_hw_type(self):
    pandad, stubs, base = load_pandad()
    stubs.Panda.wait_for_dfu.return_value = True
    stubs.Panda.wait_for_panda.return_value = True
    with mock.patch.dict(sys.modules, base):
      pandad.flash_panda()
    stubs.PandaDFU.return_value.__enter__.return_value.recover.assert_called_once_with(hw_type_seen=None)


if __name__ == '__main__':
  unittest.main()
