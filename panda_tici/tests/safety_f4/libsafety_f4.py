"""Host builds of the live libsafety test harness in two variants, loaded with ctypes (standard library only).

  h7: opendbc/safety/tests/libsafety/safety.c as is (all modes, 64-byte packets), the shared reference
  f4: the same file with safety.h swapped for the generated panda_tici/board/safety_f4.h and the F4 can.h
      shim first on the include path (Tesla-only registry, 16-byte packets)

Only the include line and the Honda-only test setters (no Honda mode in the F4 build) are changed.
Compiler flags follow opendbc/safety/tests/libsafety/libsafety_py.py, including UBSan (trap mode on macOS).
"""
import ctypes
from pathlib import Path
import platform
import re
import subprocess
import tempfile

from f4_common import LIVE_SAFETY, OPENDBC_ROOT, PANDA_TICI, SHIM_DIR, nice_cmd

SAFETY_C = LIVE_SAFETY / 'tests' / 'libsafety' / 'safety.c'
CFLAGS = ['-Wall', '-Wextra', '-Werror', '-nostdlib', '-fno-builtin', '-std=gnu11', '-Wfatal-errors',
          '-Wno-pointer-to-int-cast', '-g', '-O0', '-fno-omit-frame-pointer',
          '-DALLOW_DEBUG']
# macOS refuses to load the UBSan runtime into a signed system Python, so there UBSan traps instead
# (any undefined behaviour aborts the test process); elsewhere it matches libsafety_py.py.
if platform.system() == 'Darwin':
  SAN = ['-fsanitize=undefined', '-fsanitize-trap=undefined']
else:
  SAN = ['-fsanitize=undefined', '-fno-sanitize-recover=undefined']
CFLAGS += SAN

HARNESS = r'''
// ---- host test helpers (not firmware) ----
int f4t_sizeof_packet(void) { return (int)sizeof(CANPacket_t); }
int f4t_data_size_max(void) { return (int)CANPACKET_DATA_SIZE_MAX; }
static int f4t_fill(CANPacket_t *p, uint32_t addr, int bus, const uint8_t *dat, int len) {
  int dlc = -1;
  if ((len < 0) || (len > (int)CANPACKET_DATA_SIZE_MAX)) { return -1; }
  for (int i = 0; i < 16; i++) { if ((int)dlc_to_len[i] == len) { dlc = i; break; } }
  if (dlc < 0) { return -1; }
  unsigned char *raw = (unsigned char *)p;
  for (unsigned int i = 0U; i < sizeof(CANPacket_t); i++) { raw[i] = 0U; }
  p->extended = (addr >= 0x800U) ? 1U : 0U;
  p->addr = addr;
  p->bus = (unsigned char)bus;
  p->data_len_code = (unsigned char)dlc;
  for (int i = 0; i < len; i++) { p->data[i] = dat[i]; }
  return 0;
}
int f4t_rx(uint32_t addr, int bus, const uint8_t *dat, int len) {
  CANPacket_t p; if (f4t_fill(&p, addr, bus, dat, len) != 0) { return -1; }
  return safety_rx_hook(&p) ? 1 : 0;
}
int f4t_tx(uint32_t addr, int bus, const uint8_t *dat, int len) {
  CANPacket_t p; if (f4t_fill(&p, addr, bus, dat, len) != 0) { return -1; }
  return safety_tx_hook(&p) ? 1 : 0;
}
int f4t_ign(uint32_t addr, int bus, const uint8_t *dat, int len) {
  CANPacket_t p; if (f4t_fill(&p, addr, bus, dat, len) != 0) { return -1; }
  ignition_can_hook(&p); return 0;
}
'''

HONDA_BLOCK = re.compile(r'\n// \*\*\*\*\* car specific helpers \*\*\*\*\*\n.*?(?=\nvoid init_tests\(void\))', re.DOTALL)
SAFETY_INCLUDE = '#include "opendbc/safety/safety.h"\n'


def f4_source(text: str) -> str:
  if text.count(SAFETY_INCLUDE) != 1:
    raise RuntimeError('libsafety safety.c: safety.h include not found exactly once')
  text = text.replace(SAFETY_INCLUDE, '#include "board/safety_f4.h"\n')
  text, n = HONDA_BLOCK.subn('\n', text)
  if n != 1:
    raise RuntimeError('libsafety safety.c: Honda helper block not found exactly once')
  return text


def build(variant: str, out_dir: Path, mutate=None) -> Path:
  """mutate: optional (old, new) replacement applied to safety_f4.h, for negative-control tests only."""
  text = SAFETY_C.read_text()
  if variant == 'f4':
    text = f4_source(text)
    incs = [SHIM_DIR, PANDA_TICI, OPENDBC_ROOT]
    if mutate is not None:
      header = (PANDA_TICI / 'board' / 'safety_f4.h').read_text()
      if header.count(mutate[0]) != 1:
        raise RuntimeError(f'mutation target not found exactly once: {mutate[0]!r}')
      mut_root = out_dir / 'mut'
      (mut_root / 'board').mkdir(parents=True, exist_ok=True)
      (mut_root / 'board' / 'safety_f4.h').write_text(header.replace(mutate[0], mutate[1]))
      incs = [SHIM_DIR, mut_root, OPENDBC_ROOT]
      variant = 'f4mut'
  elif variant == 'h7':
    incs = [OPENDBC_ROOT]
  else:
    raise ValueError(variant)
  src = out_dir / f'safety_{variant}.c'
  obj = out_dir / f'safety_{variant}.o'
  lib = out_dir / f'libsafety_{variant}.so'
  src.write_text(text + HARNESS)
  inc_args = [a for d in incs for a in ('-I', str(d))]
  subprocess.run(nice_cmd(['cc', '-fPIC', *CFLAGS, *inc_args, '-c', str(src), '-o', str(obj)]),
                 check=True, capture_output=True, text=True)
  subprocess.run(nice_cmd(['cc', '-shared', str(obj), '-o', str(lib), *SAN]),
                 check=True, capture_output=True, text=True)
  return lib


class Lib:
  def __init__(self, path: Path):
    self.so = ctypes.CDLL(str(path))
    c = ctypes
    sig = {
      'f4t_sizeof_packet': ([], c.c_int), 'f4t_data_size_max': ([], c.c_int),
      'f4t_rx': ([c.c_uint32, c.c_int, c.c_char_p, c.c_int], c.c_int),
      'f4t_tx': ([c.c_uint32, c.c_int, c.c_char_p, c.c_int], c.c_int),
      'f4t_ign': ([c.c_uint32, c.c_int, c.c_char_p, c.c_int], c.c_int),
      'set_safety_hooks': ([c.c_uint16, c.c_uint16], c.c_int),
      'safety_fwd_hook': ([c.c_int, c.c_int], c.c_int),
      'safety_tick': ([], None), 'init_tests': ([], None),
      'set_timer': ([c.c_uint32], None), 'set_controls_allowed': ([c.c_bool], None),
      'safety_config_valid': ([], c.c_bool), 'safety_can_send_log_reset': ([], None),
      'safety_can_send_log_count': ([], c.c_int), 'safety_can_send_log_addr': ([c.c_int], c.c_uint32),
      'safety_can_send_log_bus': ([c.c_int], c.c_int), 'safety_can_send_log_len': ([c.c_int], c.c_int),
      'safety_can_send_log_byte': ([c.c_int, c.c_int], c.c_uint8),
      'get_vehicle_speed_min': ([], c.c_float), 'get_vehicle_speed_max': ([], c.c_float),
    }
    for name in ('get_controls_allowed', 'get_ignition_can', 'get_relay_malfunction', 'get_gas_pressed_prev',
                 'get_brake_pressed_prev', 'get_regen_braking_prev', 'get_steering_disengage_prev',
                 'get_cruise_engaged_prev', 'get_vehicle_moving', 'get_acc_main_on'):
      sig[name] = ([], c.c_bool)
    for name in ('get_current_safety_mode', 'get_current_safety_param', 'get_torque_meas_min', 'get_torque_meas_max',
                 'get_torque_driver_min', 'get_torque_driver_max', 'get_desired_angle_last', 'get_angle_meas_min',
                 'get_angle_meas_max'):
      sig[name] = ([], c.c_int)
    for name, (args, res) in sig.items():
      fn = getattr(self.so, name)
      fn.argtypes = args
      fn.restype = res
      setattr(self, name, fn)

  def rx(self, addr, bus, dat):
    return self.f4t_rx(addr, bus, bytes(dat), len(dat))

  def tx(self, addr, bus, dat):
    return self.f4t_tx(addr, bus, bytes(dat), len(dat))

  def ign(self, addr, bus, dat):
    return self.f4t_ign(addr, bus, bytes(dat), len(dat))

  def state(self):
    return (self.get_controls_allowed(), self.get_ignition_can(), self.get_relay_malfunction(),
            self.get_gas_pressed_prev(), self.get_brake_pressed_prev(), self.get_regen_braking_prev(),
            self.get_steering_disengage_prev(), self.get_cruise_engaged_prev(), self.get_vehicle_moving(),
            self.get_acc_main_on(), round(self.get_vehicle_speed_min(), 4), round(self.get_vehicle_speed_max(), 4),
            self.get_torque_meas_min(), self.get_torque_meas_max(), self.get_torque_driver_min(),
            self.get_torque_driver_max(), self.get_desired_angle_last(), self.get_angle_meas_min(),
            self.get_angle_meas_max(), self.safety_config_valid())

  def drain_sent(self):
    out = []
    for i in range(self.safety_can_send_log_count()):
      n = self.safety_can_send_log_len(i)
      out.append((self.safety_can_send_log_addr(i), self.safety_can_send_log_bus(i),
                  bytes(self.safety_can_send_log_byte(i, b) for b in range(n))))
    self.safety_can_send_log_reset()
    return out


_cache = {}
_tmp = None


def load(variant: str) -> Lib:
  global _tmp
  if variant not in _cache:
    if _tmp is None:
      _tmp = tempfile.TemporaryDirectory(prefix='libsafety_f4_')
    _cache[variant] = Lib(build(variant, Path(_tmp.name)))
  return _cache[variant]
