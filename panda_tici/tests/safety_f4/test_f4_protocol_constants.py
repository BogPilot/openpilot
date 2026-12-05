#!/usr/bin/env python3
"""Pins the F4 USB protocol constants and struct sizes that the host (pandad) must match exactly."""
import re
import unittest

from f4_common import PANDA_TICI, compile_and_run

BOARD = PANDA_TICI / 'board'

# Agreed host/firmware contract for the comma 3 internal panda (F4).
HEALTH_PACKET_VERSION = 16       # comma release-tici F4 health_t (not 17)
CAN_HEALTH_PACKET_VERSION = 5
CAN_PACKET_VERSION = 4           # integer on F4 (H7 uses a hash; not used on this branch)
HEALTH_SIZE = 58                 # sizeof(struct health_t), packed
CAN_HEALTH_SIZE = 64             # sizeof(can_health_t), packed
HW_TYPE_DOS = 6

C_SIZES = {'uint8_t': 1, 'uint16_t': 2, 'uint32_t': 4, 'float': 4}


def code(path):
  text = path.read_text()
  text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
  return re.sub(r'//[^\n]*', '', text)


def define(path, name):
  m = re.findall(rf'^\s*#define\s+{name}\s+(\w+)\s*$', code(path), re.M)
  if len(m) != 1:
    raise AssertionError(f'{name}: expected one definition in {path.name}, found {m}')
  return int(m[0].rstrip('U'), 0)


def packed_fields(body):
  fields = []
  for decl in body.split(';'):
    decl = decl.strip()
    if not decl:
      continue
    m = re.fullmatch(r'(\w+)\s+(\w+)', decl)
    if m is None or m.group(1) not in C_SIZES:
      raise AssertionError(f'unexpected field declaration: {decl!r}')
    fields.append((m.group(1), m.group(2)))
  return fields


def health_structs():
  text = code(BOARD / 'health.h')
  h = re.search(r'struct __attribute__\(\(packed\)\) health_t \{(.*?)\};', text, re.S)
  c = re.search(r'typedef struct __attribute__\(\(packed\)\) \{(.*?)\} can_health_t;', text, re.S)
  assert h and c
  return packed_fields(h.group(1)), packed_fields(c.group(1))


class TestF4ProtocolConstants(unittest.TestCase):
  def test_versions(self):
    self.assertEqual(define(BOARD / 'health.h', 'HEALTH_PACKET_VERSION'), HEALTH_PACKET_VERSION)
    self.assertEqual(define(BOARD / 'health.h', 'CAN_HEALTH_PACKET_VERSION'), CAN_HEALTH_PACKET_VERSION)
    self.assertEqual(define(BOARD / 'can_declarations.h', 'CAN_PACKET_VERSION'), CAN_PACKET_VERSION)

  def test_version_response_order(self):
    m = re.search(r'case 0xdd:(.*?)break;', code(BOARD / 'main_comms.h'), re.S)
    self.assertIsNotNone(m)
    body = re.sub(r'\s+', ' ', m.group(1)).strip()
    self.assertEqual(body, 'resp[0] = HEALTH_PACKET_VERSION; resp[1] = CAN_PACKET_VERSION; '
                           'resp[2] = CAN_HEALTH_PACKET_VERSION; resp_len = 3;')

  def test_struct_sizes_from_header_fields(self):
    health, can_health = health_structs()
    self.assertEqual(sum(C_SIZES[t] for t, _ in health), HEALTH_SIZE)
    self.assertEqual(sum(C_SIZES[t] for t, _ in can_health), CAN_HEALTH_SIZE)
    self.assertEqual(len(health), 26)
    self.assertEqual(len(can_health), 26)

  def test_struct_sizes_compiled(self):
    out = compile_and_run(
      '#include <stdint.h>\n#include <stdio.h>\n#include "health.h"\n'
      'int main(void) { printf("%zu %zu\\n", sizeof(struct health_t), sizeof(can_health_t)); return 0; }\n',
      [BOARD])
    self.assertEqual(out.split(), [str(HEALTH_SIZE), str(CAN_HEALTH_SIZE)])

  def test_health_response_is_whole_struct(self):
    comms = code(BOARD / 'main_comms.h')
    self.assertIn('struct health_t * health = (struct health_t*)dat;', comms)
    self.assertRegex(comms, r'return\s+sizeof\(\*health\);')
    self.assertRegex(comms, r'resp_len = sizeof\(can_health\[req->param1\]\);')

  def test_hw_type_dos(self):
    self.assertEqual(define(BOARD / 'boards' / 'board_declarations.h', 'HW_TYPE_DOS'), HW_TYPE_DOS)
    # the F4 board detection can only yield DOS (or UNKNOWN, which main.c treats as fatal)
    detect = code(BOARD / 'stm32f4' / 'board.h')
    self.assertEqual(re.findall(r'hw_type = (HW_TYPE_\w+);', detect), ['HW_TYPE_DOS'])
    self.assertIn('current_board = &board_dos;', detect)
    self.assertIn('assert_fatal(hw_type != HW_TYPE_UNKNOWN', code(BOARD / 'main.c'))


if __name__ == '__main__':
  unittest.main()
