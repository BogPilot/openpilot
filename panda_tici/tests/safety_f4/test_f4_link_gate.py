#!/usr/bin/env python3
"""f4_link_gate.py on synthetic ARM ELF files: every limit passes at its boundary and fails one step past it."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

from f4_common import PANDA_TICI

spec = importlib.util.spec_from_file_location('f4_link_gate', PANDA_TICI / 'f4_link_gate.py')
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

STT_OBJECT, STT_NOTYPE = 1, 0


def make_elf(sections, symbols, machine=40, ei_class=1, with_symtab=True):
  """sections: list of (name, type, flags, addr, size); symbols: dict name -> (value, size, type)."""
  shstr = b'\x00'
  names = []
  all_secs = list(sections) + ([('.symtab', 2, 0, 0, 0), ('.strtab', 3, 0, 0, 0)] if with_symtab else []) + \
             [('.shstrtab', 3, 0, 0, 0)]
  for s in all_secs:
    names.append(len(shstr))
    shstr += s[0].encode() + b'\x00'
  strtab = b'\x00'
  symtab = b'\x00' * 16
  for name, (value, size, typ) in symbols.items():
    symtab += struct.pack('<IIIBBH', len(strtab), value, size, (1 << 4) | typ, 0, 1)
    strtab += name.encode() + b'\x00'
  body = b''
  offsets = {}
  base = 52
  for blob_name, blob in (('.symtab', symtab), ('.strtab', strtab), ('.shstrtab', shstr)):
    offsets[blob_name] = base + len(body)
    body += blob
  shoff = base + len(body)
  shdrs = b'\x00' * 40
  idx = {s[0]: i + 1 for i, s in enumerate(all_secs)}
  for i, (name, typ, flags, addr, size) in enumerate(all_secs):
    off, link, entsize = 0, 0, 0
    if name == '.symtab':
      off, size, link, entsize = offsets[name], len(symtab), idx['.strtab'], 16
    elif name in ('.strtab', '.shstrtab'):
      off, size = offsets[name], len(strtab if name == '.strtab' else shstr)
    shdrs += struct.pack('<IIIIIIIIII', names[i], typ, flags, addr, off, size, link, 0, 4, entsize)
  shnum = len(all_secs) + 1
  ident = b'\x7fELF' + bytes([ei_class, 1, 1]) + b'\x00' * 9
  hdr = ident + struct.pack('<HHIIIIIHHHHHH', 2, machine, 1, 0, 0, shoff, 0, 52, 0, 0, 40, shnum, idx['.shstrtab'])
  return hdr + body + shdrs


def good(ebss=0x2001B000, text_size=0x10000, estack=g.ESTACK, isr=g.APP_START, hooks=('nooutput_hooks', 'elm327_hooks',
         'tesla_hooks'), rxq=0x10000, extra_syms=None, drop=()):
  sdata, edata = 0x20000000, 0x20001000
  secs = [('.isr_vector', 1, 2, isr, 0x188), ('.text', 1, 6, isr + 0x188, text_size),
          ('.data', 1, 3, sdata, edata - sdata), ('.bss', 8, 3, edata, ebss - edata)]
  syms = {'_estack': (estack, 0, STT_NOTYPE), '_sdata': (sdata, 0, STT_NOTYPE), '_edata': (edata, 0, STT_NOTYPE),
          '_sbss': (edata, 0, STT_NOTYPE), '_ebss': (ebss, 0, STT_NOTYPE),
          '_sidata': (isr + 0x188 + text_size, 0, STT_NOTYPE), 'current_hooks': (0x20000010, 4, STT_OBJECT),
          'set_safety_hooks': (0x08005000, 200, 2), 'elems_rx_q': (0x20002000, rxq, STT_OBJECT)}
  for h in hooks:
    syms[h] = (0x08006000, 36, STT_OBJECT)
  syms.update(extra_syms or {})
  for d in drop:
    syms.pop(d)
  return make_elf(secs, syms)


class TestF4LinkGate(unittest.TestCase):
  def fails(self, elf, signed=None):
    return g.evaluate(elf, signed)[1]

  def test_good_image_passes(self):
    report, fails = g.evaluate(good(), 0x10200)
    self.assertEqual(fails, [])
    self.assertEqual(report['stack_headroom'], g.ESTACK - 0x2001B000)

  def test_stack_headroom_boundary(self):
    self.assertEqual(self.fails(good(ebss=g.ESTACK - 0x2000)), [])
    self.assertTrue(any('stack headroom' in f for f in self.fails(good(ebss=g.ESTACK - 0x1FFC))))

  def test_reference_shaped_images_fail(self):
    # headroom of comma's all-mode F4 release image (7004 B) and of a known all-mode third-party image (2176 B)
    for headroom in (7004, 2176):
      self.assertTrue(any('stack headroom' in f for f in self.fails(good(ebss=g.ESTACK - headroom))), headroom)

  def test_estack_must_match(self):
    self.assertTrue(any('_estack' in f for f in self.fails(good(estack=0x2003FFFC, ebss=0x2001B000))))

  def test_app_start_must_match(self):
    self.assertTrue(any('.isr_vector' in f for f in self.fails(good(isr=0x08020000))))

  def test_flash_boundary(self):
    limit = g.APP_MAX - g.SIGNATURE_RESERVE - 0x188 - 0x1000  # minus vectors and the .data load copy
    self.assertEqual(self.fails(good(text_size=limit - 4)), [])
    self.assertTrue(any('app image' in f for f in self.fails(good(text_size=limit))))

  def test_signed_file_boundary(self):
    self.assertEqual(self.fails(good(), g.APP_MAX - 1), [])
    self.assertTrue(any('signed image' in f for f in self.fails(good(), g.APP_MAX)))

  def test_non_tesla_hooks_fail(self):
    for h in ('toyota_hooks', 'hyundai_canfd_hooks', 'volkswagen_meb_hooks', 'alloutput_hooks'):
      fails = self.fails(good(hooks=('nooutput_hooks', 'elm327_hooks', 'tesla_hooks', h)))
      self.assertTrue(any('non-Tesla' in f for f in fails), h)

  def test_missing_tesla_hooks_fail(self):
    self.assertTrue(any('missing required hooks' in f for f in self.fails(good(hooks=('nooutput_hooks',)))))

  def test_rx_ring_must_be_16_byte_packets(self):
    self.assertTrue(any('elems_rx_q' in f for f in self.fails(good(rxq=0x48000))))   # 4096 x 72 bytes
    self.assertTrue(any('elems_rx_q' in f for f in self.fails(good(rxq=0x1000 * 18))))
    self.assertTrue(any('elems_rx_q' in f for f in self.fails(good(drop=('elems_rx_q',)))))

  def test_ram_order(self):
    self.assertTrue(any('RAM symbols' in f for f in self.fails(good(extra_syms={'_sbss': (0x1FFF0000, 0, 0)}))))

  def test_parse_errors_fail_closed(self):
    with self.assertRaises(g.GateError):
      g.evaluate(b'not an elf at all' * 8)
    with self.assertRaises(g.GateError):
      g.evaluate(good()[:20])
    secs = [('.isr_vector', 1, 2, g.APP_START, 4)]
    with self.assertRaises(g.GateError):
      g.evaluate(make_elf(secs, {}, machine=62))
    with self.assertRaises(g.GateError):
      g.evaluate(make_elf(secs, {}, ei_class=2))
    with self.assertRaises(g.GateError):
      g.evaluate(make_elf(secs, {}, with_symtab=False))
    with self.assertRaisesRegex(g.GateError, 'missing linker symbols'):
      g.evaluate(good(drop=('_ebss',)))

  def test_cli_exit_codes(self):
    with tempfile.TemporaryDirectory() as d:
      ok, bad, signed = Path(d) / 'ok.elf', Path(d) / 'bad.elf', Path(d) / 'p.bin.signed'
      ok.write_bytes(good())
      bad.write_bytes(good(ebss=g.ESTACK - 100))
      signed.write_bytes(b'\x00' * 1000)
      self.assertEqual(g.main([str(ok), '--signed', str(signed)]), 0)
      self.assertEqual(g.main([str(bad)]), 1)
      self.assertEqual(g.main([str(Path(d) / 'missing.elf')]), 1)


if __name__ == '__main__':
  unittest.main()
