"""BogPilot 0.9.7 compatibility shim.

The 0.11.2 legacy Tesla safety tests import opendbc.safety.tests.libsafety.libsafety_py.
On 0.9.7 the same safety hooks are built into panda/tests/libpanda/libpanda.so, so this
module exposes that library under the 0.11.2 names.
"""
from panda.tests.libpanda import libpanda_py as _lp

_lp.ffi.cdef("""
bool get_ignition_can(void);
void set_gas_pressed_prev(bool c);
void safety_can_send_log_reset(void);
int safety_can_send_log_count(void);
uint32_t safety_can_send_log_addr(int i);
int safety_can_send_log_bus(int i);
int safety_can_send_log_len(int i);
uint8_t safety_can_send_log_byte(int i, int b);
void ignition_can_hook(CANPacket_t *msg);
""")

class _Lib:
  def __init__(self, lib):
    self._lib = lib

  def __getattr__(self, name):
    # 0.11.2 test builds expose safety_tick(void); 0.9.7 libpanda has the same tick on the
    # current config as safety_tick_current_safety_config.
    if name == "safety_tick":
      return self._lib.safety_tick_current_safety_config
    return getattr(self._lib, name)


libsafety = _Lib(_lp.libpanda)
make_CANPacket = _lp.make_CANPacket
ffi = _lp.ffi

from typing import Any
CANPacket = Any
LibSafety = Any
