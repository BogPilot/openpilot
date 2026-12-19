"""Read-only BogPilot sidebar readings from genuine deviceState telemetry.

Display semantics come from 568fea Sidebar: maxTempC (the user's Fahrenheit units),
mean CPU load and RAM usage with 70/85 percent warning/danger thresholds.
Missing/stale/malformed telemetry is unavailable, never an invented zero.

The two metric slots follow 0.9.7: the chip slot shows CPU or GPU, the memory slot shows RAM, storage left or storage
used (one at a time, the first enabled in that order).

The upper box is Temp (status / the one unit set by Metric Units: °C when metric, °F when not) by default and can show Power instead (SidebarUpperSlot, a file choice saved
by tapping it). Power is deviceState.powerDrawW (hardwared's power monitor reading, displayed as ``%.2f W``); the UI
never reads the power monitor itself (it shares an I2C bus with the speaker amplifier, and a hung bus blocked the UI
thread). Stale deviceState or an unknown reading (NaN) shows "--". The same choice applies offroad and onroad. Power is
opt-in; a missing file keeps the current temp mode.

Onroad the chip slot is replaced by the vehicle status box. That box can show CPU, then GPU, instead (SidebarVehicleSlot, a file
choice saved by tapping it): the same CPU reading and colours as the offroad CPU box. Vehicle status is the default, and
it always comes back while the panda is not seen ("NO PANDA"), whatever was chosen.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Reading:
  value: str = "--"
  level: str = "unknown"


def _number(value: Any, lower: float, upper: float) -> float:
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise ValueError("invalid telemetry")
  number = float(value)
  if not math.isfinite(number) or not lower <= number <= upper:
    raise ValueError("invalid telemetry")
  return number


def _usage(value: float) -> Reading:
  return Reading(f"{int(value)}%", "danger" if value >= 85 else "warning" if value >= 70 else "good")


def device_readings(device_state: Any, *, fresh: bool, fahrenheit: bool = False) -> tuple[Reading, Reading, Reading]:
  if not fresh or device_state is None:
    return Reading(), Reading(), Reading()
  temp = cpu = ram = Reading()
  try:
    celsius = int(_number(device_state.maxTempC, -40, 150))
    thermal = device_state.thermalStatus
    severity = getattr(thermal, "raw", thermal)
    # Retain CURRENT upstream thermal alarm coloring: anything other than ok is danger.
    if type(severity) is not int or severity not in (0, 1, 2):
      raise ValueError("invalid thermal status")
    number = int(celsius * 9 / 5) + 32 if fahrenheit else celsius
    temp = Reading(f"{number}°{'F' if fahrenheit else 'C'}", "good" if severity == 0 else "danger")
  except (AttributeError, ValueError, TypeError, OverflowError):
    pass
  try:
    loads = [_number(v, 0, 100) for v in device_state.cpuUsagePercent]
    if loads:
      cpu = _usage(sum(loads) / len(loads))
  except (AttributeError, ValueError, TypeError, OverflowError):
    pass
  try:
    ram = _usage(_number(device_state.memoryUsagePercent, 0, 100))
  except (AttributeError, ValueError, TypeError, OverflowError):
    pass
  return temp, cpu, ram


# --- visualsTheme: visibility gates for ShowCPU / ShowMemoryUsage / NumericalTemp ---
def metric_visibility_from_params(params) -> "tuple[bool, bool, bool, bool]":
  """(show_cpu, show_memory, numerical_temp, fahrenheit) from a Params-like object.

  Defaults match shipping registry (CPU/RAM/NumericalTemp ON). The temperature unit follows the Metric Units toggle
  (IsMetric): fahrenheit is True only when metric is off. The older Fahrenheit param is kept stored but no longer read.
  """
  def b(key: str, default: bool) -> bool:
    try:
      if hasattr(params, "get_bool"):
        v = params.get_bool(key)
        if v is None:
          return default
        return bool(v)
    except Exception:
      pass
    try:
      raw = params.get(key) if hasattr(params, "get") else None
    except Exception:
      raw = None
    if raw is None:
      return default
    if isinstance(raw, bool):
      return raw
    if isinstance(raw, (bytes, bytearray)):
      raw = raw.decode("utf-8", "replace")
    return str(raw).strip().lower() in ("1", "true", "yes", "on")

  return b("ShowCPU", True), b("ShowMemoryUsage", True), b("NumericalTemp", True), not b("IsMetric", False)


# --- Sidebar slots: CPU / GPU and memory / storage left / storage used ---
CHIP_KEYS = ("ShowCPU", "ShowGPU")
MEMORY_KEYS = ("ShowMemoryUsage", "ShowStorageLeft", "ShowStorageUsed")


def _truthy(raw) -> bool:
  if isinstance(raw, bool):
    return raw
  if isinstance(raw, (bytes, bytearray)):
    raw = raw.decode("utf-8", "replace")
  return raw is not None and str(raw).strip().lower() in ("1", "true", "yes", "on")


def slot_flags(read_bool, read_raw=None) -> dict:
  """Stored choice per slot key. ShowGPU registers ON by default next to ShowCPU, so GPU counts only when it was
  explicitly stored (read_raw returns None for an unset key); otherwise CPU keeps the slot, as it always has."""
  flags = {k: bool(read_bool(k)) for k in (*CHIP_KEYS, *MEMORY_KEYS)}
  if read_raw is not None:
    try:
      flags["ShowGPU"] = _truthy(read_raw("ShowGPU"))
    except Exception:
      flags["ShowGPU"] = False
  return flags


def slot_choices(flags: dict) -> tuple:
  """(chip, memory): chip is 'cpu' or 'gpu'; memory is 'memory', 'storage_left' or 'storage_used'.

  A tap on a box cycles its contents (0.9.7 sidebar) and there is no empty step, so a slot that an older build saved as off
  (or that has nothing stored) shows its default, CPU and RAM, rather than vanishing with nothing left to tap."""
  chip = "cpu" if flags.get("ShowCPU") or not flags.get("ShowGPU") else "gpu"
  memory = ("storage_left" if flags.get("ShowStorageLeft") and not flags.get("ShowMemoryUsage")
            else "storage_used" if flags.get("ShowStorageUsed") and not flags.get("ShowMemoryUsage") else "memory")
  return chip, memory


# --- tap-to-cycle (0.9.7 sidebar.cc:75-120): each tap on a metric box moves that slot to its next content ---
CHIP_CYCLE = ("cpu", "gpu")
MEMORY_CYCLE = ("memory", "storage_left", "storage_used")
TEMP_UNITS = ("celsius", "fahrenheit")


def unit_mode(fahrenheit: bool) -> str:
  """The one temperature unit shown: Celsius when Metric Units is on, Fahrenheit when it is off."""
  return "fahrenheit" if fahrenheit else "celsius"


def temp_cycle(fahrenheit: bool) -> tuple:
  return ("status", unit_mode(fahrenheit))


def fahrenheit_from_metric() -> bool:
  """True when Metric Units is off. Unreadable: Fahrenheit (the IsMetric default is off)."""
  try:
    from openpilot.common.params import Params
    return not Params().get_bool("IsMetric")
  except Exception:
    return True


def _next(cycle: tuple, current) -> str:
  return cycle[(cycle.index(current) + 1) % len(cycle)] if current in cycle else cycle[0]


def chip_writes(choice: str) -> dict:
  """Param values that make `choice` ('cpu' or 'gpu') the chip slot. ShowGPU is stored explicitly (unset means CPU)."""
  return {"ShowCPU": choice == "cpu", "ShowGPU": choice == "gpu"}


def next_chip(chip: str) -> str:
  return _next(CHIP_CYCLE, chip)


def memory_writes(choice: str) -> dict:
  return {"ShowMemoryUsage": choice == "memory", "ShowStorageLeft": choice == "storage_left",
          "ShowStorageUsed": choice == "storage_used"}


def temp_mode(numerical: bool, fahrenheit: bool) -> str:
  return "status" if not numerical else "fahrenheit" if fahrenheit else "celsius"


def temp_writes(mode: str) -> dict:
  """Only NumericalTemp is stored; the unit comes from Metric Units, and the old Fahrenheit param is left untouched."""
  return {"NumericalTemp": mode != "status"}


def cycle_chip(chip: str) -> dict:
  return chip_writes(_next(CHIP_CYCLE, chip))


def cycle_memory(memory: str) -> dict:
  return memory_writes(_next(MEMORY_CYCLE, memory))


def cycle_temp(mode: str, fahrenheit: "bool | None" = None) -> dict:
  if fahrenheit is None:
    fahrenheit = fahrenheit_from_metric()
  cycle = temp_cycle(fahrenheit)
  return temp_writes(_next(cycle, cycle[1] if mode in TEMP_UNITS else mode))


# --- onroad middle box: vehicle status or CPU (SidebarVehicleSlot) ---
VEHICLE_SLOT_KEY = "SidebarVehicleSlot"
VEHICLE_CYCLE = ("vehicle", "cpu", "gpu", "outdoor", "cabin")


def vehicle_slot_choice(text) -> str:
  """'cpu' or 'gpu' only when exactly that is stored; anything else (nothing stored, junk, unreadable) is the vehicle status."""
  if isinstance(text, (bytes, bytearray)):
    text = text.decode("utf-8", "replace")
  return text.strip() if isinstance(text, str) and text.strip() in ("cpu", "gpu", *AIR_TEMPS) else "vehicle"


def vehicle_slot_shown(choice: str, panda_seen: bool) -> str:
  """What the onroad middle box shows: CPU or GPU only when chosen AND the panda is seen. A missing panda is a warning the
  driver must not lose, so "NO PANDA" always takes the box back."""
  return choice if choice in ("cpu", "gpu", *AIR_TEMPS) and panda_seen else "vehicle"


def cycle_vehicle_slot(choice: str) -> str:
  return _next(VEHICLE_CYCLE, choice)


def read_vehicle_slot() -> str:
  try:
    from openpilot.common.bogpilot_toggles import read_choice
    return vehicle_slot_choice(read_choice(VEHICLE_SLOT_KEY))
  except Exception:
    return "vehicle"


def write_vehicle_slot(choice: str) -> bool:
  try:
    from openpilot.common.bogpilot_toggles import write_choice
    write_choice(VEHICLE_SLOT_KEY, choice)
    return True
  except Exception:
    return False


# --- upper box: temp modes or Power (SidebarUpperSlot); the same choice offroad and onroad ---
UPPER_SLOT_KEY = "SidebarUpperSlot"
UPPER_STORED = ("status", "celsius", "fahrenheit", "power", "outdoor", "cabin")   # values an older save may hold; the unit now follows Metric Units


def upper_cycle(fahrenheit: bool) -> tuple:
  """status -> the one unit chosen by Metric Units -> power -> outdoor air -> cabin air -> status."""
  return (*temp_cycle(fahrenheit), "power", *AIR_TEMPS)


def power_reading(device_state, *, fresh: bool) -> Reading:
  """deviceState.powerDrawW as '12.35 W', or '--' when deviceState is stale or hardwared could not read the power
  monitor (NaN). The UI makes no power monitor read of its own."""
  if not fresh or device_state is None:
    return Reading()
  try:
    watts = _number(device_state.powerDrawW, 0, 1e4)
  except (AttributeError, ValueError, TypeError, OverflowError):
    return Reading()
  return Reading(f"{watts:.2f} W", "good")


def upper_slot_choice(text):
  """Exact stored value, or None when nothing usable is stored (missing, junk, unreadable)."""
  if isinstance(text, (bytes, bytearray)):
    text = text.decode("utf-8", "replace")
  if isinstance(text, str) and text.strip() in UPPER_STORED:
    return text.strip()
  return None


def upper_slot_shown(choice, numerical: bool, fahrenheit: bool) -> str:
  """What the upper box shows. Power, outdoor air or cabin air only when that exact value is stored; otherwise the temp params."""
  if choice == "power" or choice in AIR_TEMPS:
    return choice
  return temp_mode(numerical, fahrenheit)


def cycle_upper_slot(choice: str, fahrenheit: "bool | None" = None) -> str:
  if fahrenheit is None:
    fahrenheit = fahrenheit_from_metric()
  cycle = upper_cycle(fahrenheit)
  return _next(cycle, cycle[1] if choice in TEMP_UNITS else choice)


def read_upper_slot():
  try:
    from openpilot.common.bogpilot_toggles import toggle_path
    path = toggle_path(UPPER_SLOT_KEY)
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    return upper_slot_choice(text)
  except Exception:
    return None


def write_upper_slot(choice: str) -> bool:
  try:
    from openpilot.common.bogpilot_toggles import write_choice
    write_choice(UPPER_SLOT_KEY, choice)
    return True
  except Exception:
    return False



def slot_flags_from_params(params) -> dict:
  def read_bool(key):
    try:
      v = params.get_bool(key)
    except Exception:
      return False
    return bool(v)

  def read_raw(key):
    return params.get(key) if hasattr(params, "get") else read_bool(key)

  return slot_flags(read_bool, read_raw)


def read_gpu_percent(device_state) -> "float | None":
  """GPU busy percent from deviceState.gpuUsagePercent (hardwared reads the kgsl gpu_clock_stats counters every 0.5 s);
  None (a dash) when it is missing. The UI makes no kgsl read of its own."""
  try:
    return float(device_state.gpuUsagePercent)
  except (AttributeError, TypeError, ValueError):
    return None


def chip_reading(device_state, which: str, *, fresh: bool, gpu_percent=None) -> Reading:
  """CPU (mean per-core load) or GPU usage; unavailable on stale / malformed data. GPU is deviceState.gpuUsagePercent
  (read_gpu_percent), which hardwared takes from the kgsl gpu_clock_stats deltas, not the frozen gpubusy counter."""
  if not fresh or device_state is None:
    return Reading()
  try:
    if which == "gpu":
      value = read_gpu_percent(device_state) if gpu_percent is None else gpu_percent()
      return Reading() if value is None else _usage(_number(value, 0, 100))
    loads = [_number(v, 0, 100) for v in device_state.cpuUsagePercent]
    return _usage(sum(loads) / len(loads)) if loads else Reading()
  except (AttributeError, ValueError, TypeError, OverflowError):
    return Reading()


def storage_reading(device_state, which: str, usage, *, fresh: bool) -> Reading:
  """Storage left / used in GB for /data. `usage` is (free_gb, used_gb) or None. Colour follows the free-space
  percent from deviceState (warning under 25 percent, danger under 10), as 0.9.7 did."""
  if not fresh or device_state is None or usage is None:
    return Reading()
  try:
    free_percent = _number(device_state.freeSpacePercent, 0, 100)
    gb = usage[0] if which == "storage_left" else usage[1]
    gb = int(_number(gb, 0, 1e9))
  except (AttributeError, ValueError, TypeError, OverflowError, IndexError):
    return Reading()
  return Reading(f"{gb} GB", "danger" if free_percent < 10 else "warning" if free_percent < 25 else "good")


def data_usage_gb(path: str = "/data"):
  """(free_gb, used_gb) from statvfs, or None when it cannot be read."""
  import os
  try:
    st = os.statvfs(path)
  except OSError:
    return None
  return (st.f_bavail * st.f_frsize / 1e9, (st.f_blocks - st.f_bfree) * st.f_frsize / 1e9)


# --- Wi-Fi address (ShowIP) ---
def wifi_ipv4(ifname: str = "wlan0") -> str:
  """IPv4 address of the Wi-Fi interface, or "" when it has none or cannot be read. A local ioctl: sends nothing."""
  try:
    import fcntl
    import socket
    import struct
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
      packed = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", ifname[:15].encode()))[20:24]   # SIOCGIFADDR
    return socket.inet_ntoa(packed)
  except (OSError, ImportError, ValueError):
    return ""


class IpReader:
  """Cached (5 s) address read, so the sidebar never makes a system call every frame."""

  def __init__(self, read=wifi_ipv4, clock=None, ttl: float = 5.0):
    import time
    self._read, self.clock, self.ttl = read, clock or time.monotonic, ttl
    self._next = -1.0
    self._value = ""

  def get(self) -> str:
    now = self.clock()
    if now >= self._next:
      self._next = now + self.ttl
      try:
        self._value = str(self._read() or "")
      except Exception:
        self._value = ""
    return self._value


# --- cabin / outdoor air temperature (legacy Model S / X BODY_R1 0x283, outdoor falls back to GTW_ESP1 0x208) ---
# Appended at the END of every cycle-able sidebar box: upper (status, unit, power), offroad middle (CPU, GPU),
# onroad middle (vehicle, CPU, GPU) and lower (RAM, storage left, storage used). Existing steps keep their order.
AIR_TEMPS = ("outdoor", "cabin")
AIR_LABELS = {"outdoor": "OUTDOOR", "cabin": "CABIN"}
CHIP_SLOT_KEY = "SidebarChipAirSlot"        # offroad middle box: "outdoor" / "cabin" while one is chosen, else not stored
MEMORY_SLOT_KEY = "SidebarMemoryAirSlot"    # lower box: same


def air_slot_choice(text) -> "str | None":
  """'outdoor' or 'cabin' when exactly that is stored; otherwise None (the box keeps its CPU/GPU or RAM/storage choice)."""
  if isinstance(text, (bytes, bytearray)):
    text = text.decode("utf-8", "replace")
  return text.strip() if isinstance(text, str) and text.strip() in AIR_TEMPS else None


def read_air_slot(key: str) -> "str | None":
  try:
    from openpilot.common.bogpilot_toggles import toggle_path
    path = toggle_path(key)
    return air_slot_choice(path.read_text(encoding="utf-8")) if path.is_file() else None
  except Exception:
    return None


def write_air_slot(key: str, choice: "str | None") -> bool:
  """Store 'outdoor' / 'cabin' for the box, or clear it (choice None) when the box goes back to its older contents."""
  try:
    from openpilot.common.bogpilot_toggles import toggle_path
    path = toggle_path(key)
    if choice is None:
      path.unlink(missing_ok=True)
    elif choice in AIR_TEMPS:
      from openpilot.common.bogpilot_toggles import BOGPILOT_DIR
      BOGPILOT_DIR.mkdir(parents=True, exist_ok=True)
      tmp = path.with_name(f".{key}.tmp")
      tmp.write_text(choice)
      tmp.replace(path)
    else:
      return False
    return True
  except Exception:
    return False


def next_in_cycle(cycle: tuple, current) -> str:
  return _next(cycle, current)


def air_temp_reading(car_state, which: str, *, fresh: bool, fahrenheit: bool) -> Reading:
  """Cabin or outdoor air temperature as whole degrees, '17°C' with Metric Units on and '63°F' with it off (the same
  truncation and format as the device temperature box). '--' when carState is stale or missing, the value is NaN
  (no frame, SNA / INIT, or not a legacy Tesla) or out of any plausible range."""
  if not fresh or car_state is None or which not in AIR_TEMPS:
    return Reading()
  try:
    bp = car_state.bogpilot
    celsius = _number(bp.outdoorAirTempC if which == "outdoor" else bp.cabinAirTempC, -40, 87)
  except (AttributeError, ValueError, TypeError, OverflowError):
    return Reading()
  number = int(celsius * 9 / 5) + 32 if fahrenheit else int(celsius)
  return Reading(f"{number}°{'F' if fahrenheit else 'C'}", "good")
