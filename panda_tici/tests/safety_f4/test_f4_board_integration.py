#!/usr/bin/env python3
"""Static checks of the F4 board and build integration (the ARM build itself needs the firmware toolchain)."""
import ast
import re
import unittest

from f4_common import PANDA_TICI

BOARD = PANDA_TICI / 'board'


def code(path):
  text = path.read_text()
  text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
  return re.sub(r'//[^\n]*', '', text)


class TestF4Board(unittest.TestCase):
  def test_only_generated_safety_entry_is_used(self):
    for p in list(BOARD.rglob('*.h')) + list(BOARD.rglob('*.c')) + [PANDA_TICI / 'tests' / 'libpanda' / 'panda.c']:
      if 'f4_shim' in p.parts or '/inc/' in p.as_posix():
        continue
      self.assertNotIn('"opendbc/safety/safety.h"', code(p), p)
    main = code(BOARD / 'main.c')
    self.assertIn('#include "board/safety_f4.h"', main)

  def test_radar_gateway_prototypes_precede_safety(self):
    main = code(BOARD / 'main.c')
    i_safety = main.index('#include "board/safety_f4.h"')
    for proto in ('void can_set_checksum(CANPacket_t *packet);',
                  'void can_send(CANPacket_t *to_push, uint8_t bus_number, bool skip_tx_hook);'):
      self.assertLess(main.index(proto), i_safety, proto)
    self.assertLess(main.index('#include "board/can.h"'), main.index(proto))

  def test_safety_tick_uses_live_signature(self):
    main = code(BOARD / 'main.c')
    self.assertIn('safety_tick();', main)
    self.assertNotIn('safety_tick(&', main)

  def test_relay_malfunction_fault_reported_by_board(self):
    main = code(BOARD / 'main.c')
    self.assertIn('fault_occurred(FAULT_RELAY_MALFUNCTION);', main)
    self.assertIn('fault_recovered(FAULT_RELAY_MALFUNCTION);', main)

  def test_f4_only_guard(self):
    for name in ('main.c', 'bootstub.c'):
      text = code(BOARD / name)
      self.assertRegex(text, r'#if !defined\(STM32F4\) \|\| defined\(STM32H7\) \|\| defined\(CANFD\)\s*#error', name)

  def test_shared_ignition(self):
    cc = code(BOARD / 'drivers' / 'can_common.h')
    self.assertIn('#include "opendbc/safety/ignition.h"', cc)
    self.assertNotRegex(cc, r'void\s+ignition_can_hook\s*\(')
    self.assertNotRegex(cc, r'\bbool\s+ignition_can\s*=')
    decl = code(BOARD / 'drivers' / 'can_common_declarations.h')
    self.assertNotIn('ignition_can_hook', decl)

  def test_packet_struct_comes_from_shim_only(self):
    for p in BOARD.rglob('*.h'):
      if 'f4_shim' in p.parts or 'inc' in p.parts or p.name == 'fake_stm.h':
        continue
      self.assertNotRegex(code(p), r'}\s*__attribute__\(\(packed, aligned\(4\)\)\)\s*CANPacket_t', p)
      self.assertNotRegex(code(p), r'define\s+CANPACKET_DATA_SIZE_MAX', p)
      self.assertNotRegex(code(p), r'\bdlc_to_len\[\]\s*=', p)
    self.assertIn('#include "opendbc/safety/can.h"', code(BOARD / 'can_declarations.h'))
    self.assertIn('#define CAN_PACKET_VERSION 4', code(BOARD / 'can_declarations.h'))
    self.assertIn('_Static_assert(CANPACKET_DATA_SIZE_MAX == 8U', code(BOARD / 'can_declarations.h'))

  def test_usb_write_path_drops_long_frames(self):
    comms = code(BOARD / 'can_comms.h')
    self.assertEqual(comms.count('<= CANPACKET_DATA_SIZE_MAX)'), 2)


class TestF4BuildScripts(unittest.TestCase):
  def setUp(self):
    self.text = (PANDA_TICI / 'SConscript').read_text()
    self.code = re.sub(r'#[^\n]*', '', self.text)

  def test_valid_python(self):
    ast.parse(self.text)
    ast.parse((PANDA_TICI / 'tests' / 'libpanda' / 'SConscript').read_text())

  def test_f4_target_only(self):
    for bad in ('panda_h7', 'jungle', 'stm32h7', 'STM32H7', 'body'):
      self.assertNotIn(bad, self.code, bad)
    self.assertEqual(re.findall(r'^build_project\("(\w+)"', self.code, re.M), ['panda'])
    self.assertIn('"-DSTM32F4"', self.code)
    self.assertIn('"APP_START_ADDRESS": "0x8004000"', self.code)

  def test_shim_first_on_include_path(self):
    m = re.search(r'CPPPATH=\[([^\]]*)\]', self.code)
    self.assertTrue(m.group(1).strip().startswith('SHIM'))
    lib = (PANDA_TICI / 'tests' / 'libpanda' / 'SConscript').read_text()
    m = re.search(r'CPPPATH=\[([^\]]*)\]', lib)
    self.assertTrue(m.group(1).strip().startswith('"../../board/f4_shim"'))

  def test_identity_and_pins_before_outputs(self):
    self.assertIn('from build_identity_f4 import firmware_version, source_pins', self.code)
    self.assertLess(self.code.index('problems = source_pins(ROOT)'), self.code.index('open("board/obj/gitversion.h"'))
    self.assertNotIn('git", "rev-parse"', self.code)

  def test_link_gate_guards_binary(self):
    self.assertIn('env.Depends(main_bin, link_ok)', self.code)
    self.assertIn('--signed', self.code)
    self.assertIn('Default(app_image, bootstub_image)', self.code)
    self.assertIn('env.Command(APP_IMAGE, [signed, signed_ok]', self.code)

  def test_keys_not_duplicated(self):
    self.assertIn('CRYPTO = ROOT / "panda" / "board" / "crypto"', self.code)
    self.assertNotIn('./certs/', self.code)
    self.assertNotIn('Crypto.PublicKey', self.code)


if __name__ == '__main__':
  unittest.main()
