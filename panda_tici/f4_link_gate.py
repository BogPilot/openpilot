#!/usr/bin/env python3
"""Post-link size gate for the comma 3 internal panda (STM32F413) app image. Fails closed.

  python3 panda_tici/f4_link_gate.py board/obj/panda/main.elf [--signed board/obj/panda.bin.signed]

Limits come from comma's F4 sources (comma.ai panda, MIT) that this tree builds with:
  * board/stm32f4/stm32f4_flash.ld: _estack = 0x2001FFFC (top of the 128 KB stack area; RAM is declared 256 KB,
    so the linker's own stack check does not catch .bss growing into the stack), _app_start = 0x08004000
  * python/constants.py F4Config sectors [16K x4, 64K, 128K x11] and python/__init__.py flash_static():
    the app may only use sectors 1..6, so the signed image must be shorter than 0x5C000 bytes
Checks:
  1. 32-bit little-endian ARM ELF with the linker symbols the gate needs
  2. _estack is exactly the reviewed value and .isr_vector starts at the reviewed app address
  3. RAM layout is ordered inside RAM, and _ebss + 8 KiB <= _estack (stack headroom)
  4. the flash image (code, constants and the .data load copy) plus the signature fits the app sectors;
     with --signed, the signed file itself must also fit
  5. safety hooks in the image are exactly the Tesla-only set, and the CAN rx ring uses 16-byte packets
"""
import argparse
from pathlib import Path
import struct
import sys

ESTACK = 0x2001FFFC
RAM_START = 0x20000000
APP_START = 0x08004000
FLASH_START = 0x08000000
APP_MAX = 0x5C000              # sectors 1..6: 3 * 16K + 64K + 2 * 128K
SIGNATURE_RESERVE = 0x100      # signature and length trailer added by crypto/sign.py
STACK_HEADROOM = 0x2000        # 8 KiB between end of .bss and the stack top
PACKET_SIZE = 16
ALLOWED_HOOKS = {'nooutput_hooks', 'elm327_hooks', 'tesla_hooks'}
REQUIRED_HOOKS = {'tesla_hooks'}
REQUIRED_SYMBOLS = ('_estack', '_sdata', '_edata', '_sbss', '_ebss', '_sidata')

SHF_ALLOC = 0x2
SHT_PROGBITS, SHT_SYMTAB, SHT_NOBITS = 1, 2, 8
STT_OBJECT = 1


class GateError(Exception):
  pass


def parse_elf(data: bytes):
  """Return (sections, symbols) of a 32-bit LE ARM ELF.

  sections: name -> (type, flags, addr, size, offset); symbols: name -> (value, size, type).
  """
  if len(data) < 52 or data[:4] != b'\x7fELF':
    raise GateError('not an ELF file')
  if data[4] != 1 or data[5] != 1:
    raise GateError('not a 32-bit little-endian ELF')
  e_machine = struct.unpack_from('<H', data, 18)[0]
  if e_machine != 40:
    raise GateError(f'not an ARM ELF (e_machine {e_machine})')
  e_shoff, = struct.unpack_from('<I', data, 32)
  e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', data, 46)
  if e_shentsize != 40 or e_shnum == 0 or e_shstrndx >= e_shnum or e_shoff + e_shnum * 40 > len(data):
    raise GateError('bad section header table')
  raw = [struct.unpack_from('<IIIIIIIIII', data, e_shoff + i * 40) for i in range(e_shnum)]
  strtab = raw[e_shstrndx]

  def cstr(off, base, limit):
    end = data.find(b'\x00', base + off, base + limit)
    if end < 0:
      raise GateError('bad string table')
    return data[base + off:end].decode('ascii', 'replace')

  sections = {}
  symtab = None
  for sh in raw:
    name = cstr(sh[0], strtab[4], strtab[5])
    sections[name] = (sh[1], sh[2], sh[3], sh[5], sh[4])
    if sh[1] == SHT_SYMTAB:
      symtab = sh
  if symtab is None:
    raise GateError('no symbol table (stripped ELF)')
  link = raw[symtab[6]]
  symbols = {}
  for off in range(symtab[4], symtab[4] + symtab[5], 16):
    st_name, st_value, st_size, st_info, _other, _shndx = struct.unpack_from('<IIIBBH', data, off)
    if st_name:
      symbols[cstr(st_name, link[4], link[5])] = (st_value, st_size, st_info & 0xF)
  return sections, symbols


def evaluate(elf: bytes, signed_len=None):
  """Return (report dict, list of failures). Any parse problem raises GateError."""
  sections, symbols = parse_elf(elf)
  fails = []
  missing = [s for s in REQUIRED_SYMBOLS if s not in symbols]
  if missing:
    raise GateError(f'missing linker symbols: {missing}')
  sym = {k: symbols[k][0] for k in REQUIRED_SYMBOLS}

  if sym['_estack'] != ESTACK:
    fails.append(f"_estack 0x{sym['_estack']:08X} != reviewed 0x{ESTACK:08X} (linker script changed)")
  isr = sections.get('.isr_vector')
  if isr is None or isr[2] != APP_START:
    fails.append(f'.isr_vector not at app start 0x{APP_START:08X}')

  if not (RAM_START <= sym['_sdata'] <= sym['_edata'] <= sym['_sbss'] <= sym['_ebss'] < ESTACK):
    fails.append('RAM symbols out of order or outside RAM')
  headroom = ESTACK - sym['_ebss']
  if sym['_ebss'] + STACK_HEADROOM > ESTACK:
    fails.append(f'stack headroom {headroom} B < {STACK_HEADROOM} B (_ebss 0x{sym["_ebss"]:08X})')
  for name, (stype, flags, addr, size, _off) in sections.items():
    if flags & SHF_ALLOC and size and RAM_START <= addr < 0x20040000 and addr + size > ESTACK:
      fails.append(f'section {name} reaches past _estack')

  flash_end = APP_START
  for name, (stype, flags, addr, size, _off) in sections.items():
    if flags & SHF_ALLOC and stype != SHT_NOBITS and FLASH_START <= addr < 0x08200000:
      flash_end = max(flash_end, addr + size)
  data_load = sym['_edata'] - sym['_sdata']
  flash_end = max(flash_end, sym['_sidata'] + data_load)
  image = flash_end - APP_START
  if image + SIGNATURE_RESERVE >= APP_MAX:
    fails.append(f'app image {image} B + signature does not fit the {APP_MAX} B app sectors')
  if signed_len is not None and signed_len >= APP_MAX:
    fails.append(f'signed image {signed_len} B does not fit the {APP_MAX} B app sectors')

  # every safety_hooks table is a data object named <mode>_hooks
  hooks = {s for s, v in symbols.items() if s.endswith('_hooks') and v[2] == STT_OBJECT and v[1] > 0
           and not s.startswith(('current_', 'safety_hook'))}
  extra = sorted(hooks - ALLOWED_HOOKS)
  if extra:
    fails.append(f'non-Tesla safety hooks linked: {extra}')
  if not REQUIRED_HOOKS <= hooks:
    fails.append(f'missing required hooks: {sorted(REQUIRED_HOOKS - hooks)}')
  rxq = symbols.get('elems_rx_q')
  if rxq is None:
    fails.append('elems_rx_q not found (cannot confirm 16-byte packets)')
  elif rxq[1] == 0 or rxq[1] % PACKET_SIZE or rxq[1] > 0x10000:
    fails.append(f'elems_rx_q size {rxq[1]} is not a 16-byte packet ring of at most 64 KiB')

  report = dict(ebss=sym['_ebss'], estack=sym['_estack'], stack_headroom=headroom, data=data_load,
                bss=sym['_ebss'] - sym['_sbss'], app_image=image, app_max=APP_MAX, signed=signed_len,
                hooks=sorted(hooks), elems_rx_q=None if rxq is None else rxq[1])
  return report, fails


def main(argv=None) -> int:
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument('elf', type=Path)
  ap.add_argument('--signed', type=Path)
  args = ap.parse_args(argv)
  try:
    signed_len = args.signed.stat().st_size if args.signed else None
    report, fails = evaluate(args.elf.read_bytes(), signed_len)
  except (GateError, OSError, struct.error) as e:
    print(f'F4 LINK GATE FAIL: {e}', file=sys.stderr)
    return 1
  for k, v in report.items():
    print(f'{k}: {hex(v) if isinstance(v, int) and k in ("ebss", "estack") else v}')
  for f in fails:
    print(f'F4 LINK GATE FAIL: {f}', file=sys.stderr)
  if not fails:
    print('F4 LINK GATE PASS')
  return 1 if fails else 0


if __name__ == '__main__':
  sys.exit(main())
