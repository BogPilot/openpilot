#!/usr/bin/env python3
"""The F4 can.h shim: same layout as the live opendbc can.h, 8-byte data, 16-byte packet."""
import re
import unittest

from f4_common import LIVE_CAN_H, SHIM_CAN_H, SHIM_DIR, OPENDBC_ROOT, compile_and_run, compile_fails

PROBE = r'''
#include <stdio.h>
#include <stddef.h>
#include "opendbc/safety/can.h"
int main(void) {
  CANPacket_t p = {0};
  p.addr = 0x1FFFFFFFU; p.data_len_code = 15U; p.bus = 7U;
  printf("%zu %zu %zu %u %u\n", sizeof(CANPacket_t), offsetof(CANPacket_t, checksum),
         offsetof(CANPacket_t, data), (unsigned)CANPACKET_DATA_SIZE_MAX, (unsigned)CANPACKET_HEAD_SIZE);
  return 0;
}
'''


def strip_comments(text):
  text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
  text = re.sub(r'//[^\n]*', '', text)
  return [ln.strip() for ln in text.splitlines() if ln.strip()]


class TestF4CanShim(unittest.TestCase):
  def test_shim_layout_and_size(self):
    out = compile_and_run(PROBE, [SHIM_DIR]).split()
    self.assertEqual(out, ['16', '5', '6', '8', '6'])

  def test_live_header_has_same_head(self):
    out = compile_and_run(PROBE, [OPENDBC_ROOT]).split()
    # live (H7, CAN-FD) packet: same head, 64-byte data
    self.assertEqual(out, ['72', '5', '6', '64', '6'])

  def test_shim_differs_from_live_only_in_data_size(self):
    live = strip_comments(LIVE_CAN_H.read_text())
    shim = strip_comments(SHIM_CAN_H.read_text())
    shim = [ln for ln in shim if not ln.startswith('_Static_assert')]
    expected = [ln.replace('#define CANPACKET_DATA_SIZE_MAX 64U', '#define CANPACKET_DATA_SIZE_MAX 8U') for ln in live]
    self.assertIn('#define CANPACKET_DATA_SIZE_MAX 64U', live, 'live can.h changed: re-review the F4 shim')
    self.assertEqual(shim, expected, 'live can.h and F4 shim drifted apart: re-review the shim')

  def test_static_assert_fires_on_wrong_size(self):
    text = SHIM_CAN_H.read_text().replace('#define CANPACKET_DATA_SIZE_MAX 8U', '#define CANPACKET_DATA_SIZE_MAX 64U')
    failed, err = compile_fails(text + '\nint main(void){return 0;}\n', [])
    self.assertTrue(failed)
    self.assertIn('16 bytes', err)

  def test_shim_has_no_conditionals(self):
    code = '\n'.join(strip_comments(SHIM_CAN_H.read_text()))
    self.assertNotRegex(code, r'#\s*(if|ifdef|ifndef|else|elif)\b')


if __name__ == '__main__':
  unittest.main()
