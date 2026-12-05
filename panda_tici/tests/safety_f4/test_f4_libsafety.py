#!/usr/bin/env python3
"""Tesla-only F4 safety (generated safety_f4.h + 8-byte shim) against the shared H7 libsafety build.

  * packet size and registry: exactly SILENT, ELM327, NOOUTPUT and TESLA; anything else is refused
  * differential: identical CAN, time and controls_allowed sequences give identical rx/tx/fwd results,
    safety state and radar-emulation output on F4 and H7, for every Tesla parameter family
"""
from pathlib import Path
import random
import re
import tempfile
import unittest

import libsafety_f4
from f4_common import LIVE_SAFETY

SAFETY_SILENT, SAFETY_ELM327, SAFETY_TESLA, SAFETY_NOOUTPUT = 0, 3, 10, 19
F4_MODES = {SAFETY_SILENT, SAFETY_ELM327, SAFETY_TESLA, SAFETY_NOOUTPUT}

# Tesla safety parameter flags (opendbc/safety/modes/tesla*.h): LONG 1, AP1 8, AP1_STANDSTILL 16, PREAP 32,
# PREAP_PEDAL 64, RADAR_BEHIND_NOSECONE 128, RADAR_EMULATION 256, RIDE_HEIGHT 1024, _DRIVE 2048, _VERY_LOW 4096.
TESLA_PARAMS = (0, 1, 8, 9, 8 | 16, 9 | 16, 9 | 1024, 9 | 1024 | 2048, 9 | 1024 | 2048 | 4096, 32, 33, 32 | 64, 33 | 64,
                32 | 256, 32 | 256 | 128, 33 | 64 | 256, 33 | 64 | 256 | 128, 8 | 32, 9 | 32 | 64 | 256)
STEPS = 2500


def tesla_addresses():
  addrs = set()
  for p in sorted(LIVE_SAFETY.glob('modes/tesla*.h')):
    for h in re.findall(r'\b0x([0-9A-Fa-f]{2,3})U?\b', p.read_text()):
      v = int(h, 16)
      if 0x10 <= v < 0x800:
        addrs.add(v)
  return sorted(addrs)


class TestF4Registry(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.f4 = libsafety_f4.load('f4')
    cls.h7 = libsafety_f4.load('h7')

  def test_packet_size(self):
    self.assertEqual((self.f4.f4t_sizeof_packet(), self.f4.f4t_data_size_max()), (16, 8))
    self.assertEqual((self.h7.f4t_sizeof_packet(), self.h7.f4t_data_size_max()), (72, 64))

  def test_frames_longer_than_8_bytes_cannot_be_built_on_f4(self):
    self.f4.set_safety_hooks(SAFETY_TESLA, 8)
    self.assertEqual(self.f4.rx(0x348, 0, bytes(12)), -1)
    self.assertEqual(self.f4.tx(0x488, 0, bytes(12)), -1)

  def test_registry_is_tesla_only(self):
    for mode in range(0, 64):
      got = self.f4.set_safety_hooks(mode, 0)
      self.assertEqual(got == 0, mode in F4_MODES, mode)
      if mode in F4_MODES:
        self.assertEqual(self.h7.set_safety_hooks(mode, 0), 0, mode)

  def test_refused_mode_leaves_no_controls(self):
    self.f4.set_safety_hooks(SAFETY_TESLA, 8)
    self.f4.set_controls_allowed(True)
    self.assertEqual(self.f4.set_safety_hooks(2, 0), -1)  # Toyota: not built for F4
    self.assertFalse(self.f4.get_controls_allowed())
    # firmware falls back to SILENT after a refused mode
    self.assertEqual(self.f4.set_safety_hooks(SAFETY_SILENT, 0), 0)
    self.assertEqual(self.f4.get_current_safety_mode(), SAFETY_SILENT)

  def test_silent_and_nooutput_send_nothing(self):
    rng = random.Random(7)
    for mode in (SAFETY_SILENT, SAFETY_NOOUTPUT):
      self.f4.set_safety_hooks(mode, 0)
      self.f4.set_controls_allowed(True)
      for addr in tesla_addresses():
        dat = bytes(rng.getrandbits(8) for _ in range(8))
        for bus in (0, 1, 2):
          self.assertEqual(self.f4.tx(addr, bus, dat), 0, (mode, hex(addr), bus))


def run_pair(f4, h7, addrs, mode, param, seed, steps=STEPS):
  """Drive both builds with one random sequence. Returns (first mismatch or None, coverage counters)."""
  rng = random.Random(seed)
  libs = (f4, h7)
  for lib in libs:
    lib.init_tests()
    lib.safety_can_send_log_reset()
    if lib.set_safety_hooks(mode, param) != 0:
      return (f'set_safety_hooks({mode}, {param}) refused', {})
  stats = dict(rx_ok=0, tx_ok=0, tx_blocked=0, controls_on_after_rx=0, sent=0, fwd_block=0)
  t = 0
  counters = {}
  for step in range(steps):
    r = rng.random()
    if r < 0.80:
      addr = rng.choice(addrs) if rng.random() < 0.9 else rng.randrange(0x800)
      bus = rng.choice((0, 0, 0, 1, 2)) if r < 0.55 else rng.choice((0, 0, 2))
      n = 8 if rng.random() < 0.9 else rng.randrange(0, 9)
      dat = bytearray(rng.getrandbits(8) for _ in range(n))
      if n == 8 and rng.random() < 0.5:
        # Legacy Model S/X frame shape: counter in byte 6 low nibble, sum checksum in byte 7.
        c = counters[addr] = (counters.get(addr, -1) + 1) % 16
        dat[6] = (dat[6] & 0xF0) | c
        dat[7] = ((addr & 0xFF) + (addr >> 8) + sum(dat[:7])) & 0xFF
      kind = 'rx' if r < 0.55 else 'tx'
      op = (kind, hex(addr), bus, bytes(dat).hex())
      res = [getattr(lib, kind)(addr, bus, dat) for lib in libs]
      if kind == 'rx':
        stats['rx_ok'] += res[1] == 1
        stats['controls_on_after_rx'] += h7.get_controls_allowed()
      else:
        stats['tx_ok'] += res[1] == 1
        stats['tx_blocked'] += res[1] == 0
    elif r < 0.90:
      t += rng.randrange(1, 50000)
      op = ('tick', t)
      for lib in libs:
        lib.set_timer(t)
        lib.safety_tick()
      res = [None, None]
    elif r < 0.95:
      v = rng.random() < 0.7
      op = ('controls', v)
      for lib in libs:
        lib.set_controls_allowed(v)
      res = [None, None]
    else:
      bus, addr = rng.randrange(3), rng.choice(addrs)
      op = ('fwd', bus, hex(addr))
      res = [lib.safety_fwd_hook(bus, addr) for lib in libs]
      stats['fwd_block'] += res[1] == -1
    sa, sb = f4.drain_sent(), h7.drain_sent()
    stats['sent'] += len(sb)
    a = (res[0], f4.state(), sa)
    b = (res[1], h7.state(), sb)
    if a != b:
      return (f'mode {mode} param {param} seed {seed} step {step} op {op}: F4 {a} != H7 {b}', stats)
  return (None, stats)


class TestF4MatchesH7(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.f4 = libsafety_f4.load('f4')
    cls.h7 = libsafety_f4.load('h7')
    cls.addrs = tesla_addresses()

  def check(self, mode, param, seed):
    mismatch, stats = run_pair(self.f4, self.h7, self.addrs, mode, param, seed)
    self.assertIsNone(mismatch)
    return stats

  def test_tesla_params_match(self):
    total = {}
    for i, param in enumerate(TESLA_PARAMS):
      with self.subTest(param=param):
        for k, v in self.check(SAFETY_TESLA, param, 1000 + i).items():
          total[k] = total.get(k, 0) + v
    # the sequences must reach the interesting paths, or the comparison proves little
    for k in ('rx_ok', 'tx_ok', 'tx_blocked', 'controls_on_after_rx', 'fwd_block'):
      self.assertGreater(total.get(k, 0), 0, (k, total))

  def test_random_params_match(self):
    rng = random.Random(4242)
    for i in range(6):
      param = rng.getrandbits(16)
      with self.subTest(param=param):
        self.check(SAFETY_TESLA, param, 2000 + i)

  def test_elm327_and_nooutput_match(self):
    for mode in (SAFETY_ELM327, SAFETY_NOOUTPUT, SAFETY_SILENT):
      with self.subTest(mode=mode):
        self.check(mode, 0, 3000 + mode)


class TestDifferentialCatchesMutants(unittest.TestCase):
  """Negative controls: an F4 build with one core safety change must not match the H7 build."""
  MUTANTS = (
    ('      rx_checks_invalid = true;\n      controls_allowed = false;\n', '      rx_checks_invalid = true;\n'),
    ('const int MAX_WRONG_COUNTERS = 5;', 'const int MAX_WRONG_COUNTERS = 1;'),
    ('  if (brake_pressed && (!brake_pressed_prev || vehicle_moving)) {',
     '  if (brake_pressed && (!brake_pressed_prev && vehicle_moving)) {'),
  )

  def test_mutants_are_caught(self):
    h7 = libsafety_f4.load('h7')
    addrs = tesla_addresses()
    for i, mut in enumerate(self.MUTANTS):
      with self.subTest(mutant=i), tempfile.TemporaryDirectory() as d:
        lib = libsafety_f4.Lib(libsafety_f4.build('f4', Path(d), mutate=mut))
        caught = any(run_pair(lib, h7, addrs, SAFETY_TESLA, p, 1000 + j)[0] for j, p in enumerate(TESLA_PARAMS))
        self.assertTrue(caught, f'mutant {i} survived the differential')


if __name__ == '__main__':
  unittest.main()
