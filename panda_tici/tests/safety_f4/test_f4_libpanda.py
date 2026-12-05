#!/usr/bin/env python3
"""Host build of the F4 board CAN code (tests/libpanda/panda.c) against the Tesla-only safety and 8-byte shim.

  * the USB CAN write path accepts 8-byte classic frames, drops longer frames without copying them, and keeps
    the stream in sync after a dropped frame, also when a frame is split across transfers
  * the read path serialises 16-byte packets in the host wire format
  * the board's CAN ignition is the shared one (legacy Model S/X 0x348)
"""
import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest

from f4_common import OPENDBC_ROOT, PANDA_TICI, SHIM_DIR, nice_cmd

LIBPANDA = PANDA_TICI / 'tests' / 'libpanda'
CFLAGS = ['-nostdlib', '-fno-builtin', '-std=gnu11', '-Wfatal-errors', '-Wno-pointer-to-int-cast', '-fPIC']
HELPERS = r'''
#include "panda.c"
int t_set_mode(int mode, int param) { return set_safety_hooks((uint16_t)mode, (uint16_t)param); }
void t_reset(void) {
  comms_can_reset();
  for (int i = 0; i < 3; i++) { can_clear(can_queues[i]); }
  can_clear(&can_rx_q);
  safety_tx_blocked = 0U;
}
int t_sizeof(void) { return (int)sizeof(CANPacket_t); }
int t_pop_tx(int q, uint32_t *addr, int *len, int *bus, uint8_t *data) {
  CANPacket_t p;
  if (!can_pop(can_queues[q], &p)) { return 0; }
  *addr = p.addr; *len = (int)GET_LEN(&p); *bus = (int)p.bus;
  for (int i = 0; i < *len; i++) { data[i] = p.data[i]; }
  return 1;
}
int t_rx_count(void) { int n = 0; CANPacket_t p; while (can_pop(&can_rx_q, &p)) { n++; } return n; }
uint32_t t_tx_blocked(void) { return safety_tx_blocked; }
int t_push_rx(uint32_t addr, int bus, const uint8_t *d, int len) {
  CANPacket_t p = {0};
  int dlc = -1;
  for (int i = 0; i < 16; i++) { if ((int)dlc_to_len[i] == len) { dlc = i; break; } }
  if ((dlc < 0) || (len > (int)CANPACKET_DATA_SIZE_MAX)) { return -1; }
  p.addr = addr; p.bus = (unsigned char)bus; p.data_len_code = (unsigned char)dlc;
  for (int i = 0; i < len; i++) { p.data[i] = d[i]; }
  can_set_checksum(&p);
  return can_push(&can_rx_q, &p) ? 1 : 0;
}
int t_ign_hook(uint32_t addr, int bus, const uint8_t *d, int len) {
  CANPacket_t p = {0};
  if (len != 8) { return -1; }
  p.addr = addr; p.bus = (unsigned char)bus; p.data_len_code = 8U;
  for (int i = 0; i < len; i++) { p.data[i] = d[i]; }
  ignition_can_hook(&p);
  return ignition_can ? 1 : 0;
}
'''

SAFETY_ELM327 = 3
LEN_TO_DLC = {n: i for i, n in enumerate((0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64))}


def frame(addr, bus, dat, dlc=None):
  """Host wire format of one CANPacket_t: 6-byte header + data (opendbc/safety/can.h layout)."""
  dlc = LEN_TO_DLC[len(dat)] if dlc is None else dlc
  hdr = bytearray(6)
  hdr[0] = (dlc << 4) | (bus << 1)
  word = (addr << 3) | ((1 if addr >= 0x800 else 0) << 2)
  hdr[1:5] = word.to_bytes(4, 'little')
  chk = 0
  for b in bytes(hdr[:5]) + bytes(dat):
    chk ^= b
  hdr[5] = chk
  return bytes(hdr) + bytes(dat)


class TestF4Libpanda(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.tmp = tempfile.TemporaryDirectory(prefix='libpanda_f4_')
    d = Path(cls.tmp.name)
    src = d / 't.c'
    src.write_text(HELPERS)
    lib = d / 'libpanda_f4.so'
    incs = [SHIM_DIR, LIBPANDA, PANDA_TICI / 'board', PANDA_TICI, OPENDBC_ROOT]
    inc_args = [a for i in incs for a in ('-I', str(i))]
    obj = d / 't.os'
    # same split as tests/libpanda/SConscript: compile with the firmware-like flags, link as a plain shared library
    subprocess.run(nice_cmd(['cc', *CFLAGS, *inc_args, '-c', str(src), '-o', str(obj)]), check=True, capture_output=True, text=True)
    subprocess.run(nice_cmd(['cc', '-shared', str(obj), '-o', str(lib)]), check=True, capture_output=True, text=True)
    cls.l = ctypes.CDLL(str(lib))
    c = ctypes
    cls.l.comms_can_write.argtypes = [c.c_char_p, c.c_uint32]
    cls.l.comms_can_read.argtypes = [c.c_char_p, c.c_uint32]
    cls.l.comms_can_read.restype = c.c_int
    cls.l.t_pop_tx.argtypes = [c.c_int, c.POINTER(c.c_uint32), c.POINTER(c.c_int), c.POINTER(c.c_int), c.c_char_p]
    cls.l.t_tx_blocked.restype = c.c_uint32
    cls.l.t_push_rx.argtypes = [c.c_uint32, c.c_int, c.c_char_p, c.c_int]
    cls.l.t_ign_hook.argtypes = [c.c_uint32, c.c_int, c.c_char_p, c.c_int]

  @classmethod
  def tearDownClass(cls):
    cls.tmp.cleanup()

  def setUp(self):
    self.assertEqual(self.l.t_set_mode(SAFETY_ELM327, 0), 0)
    self.l.t_reset()

  def write(self, blob, chunk=None):
    chunk = chunk or len(blob)
    for i in range(0, len(blob), chunk):
      part = blob[i:i + chunk]
      self.l.comms_can_write(part, len(part))

  def sent(self, q=0):
    out = []
    addr, ln, bus = ctypes.c_uint32(), ctypes.c_int(), ctypes.c_int()
    buf = ctypes.create_string_buffer(64)
    while self.l.t_pop_tx(q, ctypes.byref(addr), ctypes.byref(ln), ctypes.byref(bus), buf):
      out.append((addr.value, bus.value, buf.raw[:ln.value]))
    return out

  def test_packet_is_16_bytes(self):
    self.assertEqual(self.l.t_sizeof(), 16)

  def test_classic_frames_are_sent(self):
    dat = bytes(range(8))
    self.write(frame(0x7DF, 0, dat) + frame(0x7E0, 0, dat[::-1]) + frame(0x7E0, 0, dat[:3]))
    # ELM327 safety only allows 8-byte diagnostic frames: the 3-byte one is blocked by safety, not by the length check
    self.assertEqual(self.sent(), [(0x7DF, 0, dat), (0x7E0, 0, dat[::-1])])
    self.assertEqual(self.l.t_tx_blocked(), 1)

  def test_long_frames_are_dropped_and_stream_stays_in_sync(self):
    ok = bytes(range(8))
    for n in (12, 16, 20, 24, 32, 48, 64):
      self.l.t_reset()
      long_frame = frame(0x7DF, 0, bytes([0xAA]) * n)
      self.write(frame(0x7E0, 0, ok) + long_frame + frame(0x7E1, 0, ok))
      self.assertEqual(self.sent(), [(0x7E0, 0, ok), (0x7E1, 0, ok)], n)
      self.assertEqual(self.l.t_tx_blocked(), 0, n)  # dropped before the safety hook, nothing echoed
      self.assertEqual(self.l.t_rx_count(), 0, n)

  def test_long_frame_split_across_transfers_is_dropped(self):
    ok = bytes(range(8))
    blob = frame(0x7E0, 0, ok) + frame(0x7DF, 0, bytes([0x55]) * 64) + frame(0x7E1, 0, ok) + frame(0x7E2, 0, ok)
    for chunk in (5, 7, 13, 16, 64):
      self.l.t_reset()
      self.write(blob, chunk)
      self.assertEqual(self.sent(), [(0x7E0, 0, ok), (0x7E1, 0, ok), (0x7E2, 0, ok)], chunk)

  def test_safety_still_applies_to_classic_frames(self):
    # ELM327 allows diagnostic addresses only; a Tesla steering frame is blocked and echoed back as rejected.
    self.write(frame(0x488, 0, bytes(4)))
    self.assertEqual(self.sent(), [])
    self.assertEqual(self.l.t_tx_blocked(), 1)
    self.assertEqual(self.l.t_rx_count(), 1)

  def test_read_path_wire_format(self):
    dat = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    self.assertEqual(self.l.t_push_rx(0x348, 0, dat, 8), 1)
    buf = ctypes.create_string_buffer(64)
    n = self.l.comms_can_read(buf, 64)
    self.assertEqual(buf.raw[:n], frame(0x348, 0, dat))

  def test_board_uses_shared_legacy_tesla_ignition(self):
    def gtw(counter, on):
      d = bytearray(8)
      d[0] = 1 if on else 0
      d[6] = 0x50 | counter
      d[7] = (0x48 + 0x03 + sum(d[:7])) & 0xFF
      return bytes(d)
    self.l.t_ign_hook(0x348, 0, gtw(0, True), 8)
    self.assertEqual(self.l.t_ign_hook(0x348, 0, gtw(1, True), 8), 1)
    self.assertEqual(self.l.t_ign_hook(0x348, 0, gtw(2, False), 8), 0)
    self.assertEqual(self.l.t_ign_hook(0x348, 0, gtw(4, True), 8), 0)  # counter skip ignored


if __name__ == '__main__':
  unittest.main()
