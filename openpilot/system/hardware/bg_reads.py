"""Background device reads for hardwared's 2 Hz deviceState loop.

hardwared used to make every slow device read inline on the deviceState loop:
thermal zones, free space, memory, CPU and GPU load, screen brightness, power
draw and SoM power draw, plus the boot check. When one of those sysfs/procfs
reads stalls (seconds, not milliseconds, on some devices), deviceState stops
and selfdrived raises commIssue. Pre-AP drive logs showed deviceState gaps of
12.5 s and 14.4 s with pandaStates steady at 10 Hz.

Here the reads run on daemon threads and the loop only takes the latest
cached value, so a stalled read delays fresh values but never deviceState.

Design credit: NAP (NotAutopilot) moved the same reads off its publish loop
(system/hardware/thermal_reader.py, sysfs_reader.py and loop_timing.py, and
hardwared.py, on nap-alpha and nap-dev-0.11.2). NAP's notes record single
thermal and bms power reads blocking for 12.6 to 12.7 s. This file is
BogPilot's own implementation of that design; see
docs/tesla/DIVERGENCES_hardwared_bg_reads.md for the differences.
"""
import math
import threading
import time
from collections.abc import Callable
from dataclasses import fields
from typing import Any

from openpilot.common.realtime import DT_HW
from openpilot.common.swaglog import cloudlog

# A single read slower than this is logged by name.
SLOW_READ_S = 0.25
# No fresh thermal reading for this long marks the temperatures stale.
THERMAL_STALE_S = 10.0
# Once stale, fail hot after this much more time even if the last reading was cool.
THERMAL_FAIL_HOT_S = 60.0
# What stale temperatures do beyond the fan, read once when hardwared starts (stale_thermal_policy). None, the default, picks
# per car: "nap" on the Tesla cars this fork drives (Pre-AP Model S, AP1 Model S and Model X, AP2 / AP2.5 Model S and Model X: CarModel and the
# CarParamsPersistent fingerprint card writes, every one that is set naming one of NAP_FINGERPRINTS), "strict" on every other
# car and while the car is not known yet (first boot, MOCK, a read error). Setting "nap" or "strict" here overrides that for
# every car:
#   "nap":    as NAP: thermalStatus goes to at least overheated at once if the held reading was warm, otherwise only after
#             THERMAL_FAIL_HOT_S more of staleness (about 70 s after the last reading). A hung zone with a cool last reading
#             therefore stays engaged up to about 70 s, then soft-disables. The zones that still answer stay fresh
#             (ZoneThermalReads), so the warm check sees their live temperatures.
#   "strict": thermalStatus goes to at least overheated as soon as the temperatures are stale (THERMAL_STALE_S), whatever
#             the held reading. Onroad that is selfdrived's overheat event: soft disable (3 s) when engaged, no entry
#             otherwise. Offroad it blocks going onroad. The device does not go offroad (only critical does that).
STALE_THERMAL_POLICY: str | None = None
STALE_THERMAL_POLICIES = ("nap", "strict")
# A non-thermal device read with no success for this long is logged as stale (its last real value is kept).
DEVICE_STALE_S = 10.0
# A loop iteration slower than this logs every step's duration.
SLOW_LOOP_S = 1.0


class BackgroundReads:
  """Runs named read functions on one daemon thread and caches the results.

  get() never touches the device. A read that raises keeps its previous
  value, and a read that hangs only holds up the reads queued behind it on
  this thread, never the caller.
  """

  def __init__(self, name: str, reads: dict[str, Callable[[], Any]], defaults: dict[str, Any],
               period_s: float = DT_HW, slow_s: float = SLOW_READ_S, clock: Callable[[], float] = time.monotonic):
    self.name = name
    self._reads = dict(reads)
    self._period_s = period_s
    self._slow_s = slow_s
    self._clock = clock
    self._lock = threading.Lock()
    self._values: dict[str, Any] = dict(defaults)
    self._fresh_at: dict[str, float] = {}
    self.thread: threading.Thread | None = None

  def get(self, key: str, default: Any = None) -> Any:
    with self._lock:
      return self._values.get(key, default)

  def snapshot(self, key: str, default: Any = None) -> tuple[Any, bool]:
    """(value, whether it came from a real read), taken under one lock so the two always agree."""
    with self._lock:
      return self._values.get(key, default), key in self._fresh_at

  def has_value(self, key: str) -> bool:
    with self._lock:
      return key in self._fresh_at

  def age_s(self, key: str) -> float | None:
    """Seconds since the last successful read of key, or None if it never succeeded."""
    with self._lock:
      t = self._fresh_at.get(key)
    return None if t is None else self._clock() - t

  def run_once(self) -> dict[str, float]:
    """Do every read once. Returns {key: seconds} for the reads slower than slow_s."""
    slow: dict[str, float] = {}
    t_start = self._clock()
    for key, read in self._reads.items():
      t0 = self._clock()
      try:
        value = read()
      except Exception:
        cloudlog.exception(f"hardwared {self.name} read failed: {key}")
      else:
        with self._lock:
          self._values[key] = value
          self._fresh_at[key] = self._clock()
      dt = self._clock() - t0
      if dt > self._slow_s:
        slow[key] = dt
    if slow:
      cloudlog.event("hardwared slow read", error=True, reader=self.name,
                     reads_ms={k: round(v * 1e3, 1) for k, v in slow.items()},
                     total_ms=round((self._clock() - t_start) * 1e3, 1))
    return slow

  def _loop(self, end_event: threading.Event) -> None:
    try:
      while not end_event.is_set():
        t0 = self._clock()
        self.run_once()
        end_event.wait(max(0.0, self._period_s - (self._clock() - t0)))
    except BaseException as e:
      # a dead reader is otherwise silent: its values just stop refreshing
      cloudlog.event("hardwared reader thread died", error=True, reader=self.name, exc=repr(e))
      raise

  def start(self, end_event: threading.Event) -> threading.Thread:
    self.thread = threading.Thread(target=self._loop, args=(end_event,), name=f"hardwared-{self.name}", daemon=True)
    self.thread.start()
    return self.thread


def read_thermal_zones(thermal_config, clock: Callable[[], float] = time.monotonic, slow_s: float = SLOW_READ_S) -> dict:
  """The same dict as ThermalConfig.get_msg(), timing each zone and logging the slow ones by name."""
  temps: dict = {}
  slow: dict[str, float] = {}

  def timed(zone):
    t0 = clock()
    value = zone.read()
    dt = clock() - t0
    if dt > slow_s:
      slow[str(getattr(zone, "name", "?"))] = dt
    return value

  for f in fields(thermal_config):
    v = getattr(thermal_config, f.name)
    if v is None:
      continue
    temps[f.name + "TempC"] = [timed(z) for z in v] if isinstance(v, list) else timed(v)
  if slow:
    cloudlog.event("hardwared slow thermal zone", error=True, zones_ms={k: round(v * 1e3, 1) for k, v in slow.items()})
  return temps


def read_one_zone(zone, clock: Callable[[], float] = time.monotonic, slow_s: float = SLOW_READ_S) -> float:
  """One thermal zone's temperature, logging the zone by name when the read is slow."""
  t0 = clock()
  value = zone.read()
  dt = clock() - t0
  if dt > slow_s:
    cloudlog.event("hardwared slow thermal zone", error=True, zones_ms={str(getattr(zone, "name", "?")): round(dt * 1e3, 1)})
  return value


class ZoneThermalReads:
  """Every thermal zone on its own background reader, so one stuck zone holds only its own temperature.

  A single reader for all zones (read_thermal_zones) froze every temperature while one sysfs read hung (a 13 s
  gpu0-usr read): the zones that still answered were held too. Here each zone has its own thread and freshness time.
  snapshot("temps") gives the same dict as ThermalConfig.get_msg() (a stuck zone keeps its last real value), and
  counts as a real reading only once every zone has read once. age_s("temps") is the age of the OLDEST zone, so the
  temperatures go stale (fan 100 %, the stale policy) as soon as any one zone is silent for THERMAL_STALE_S, and a
  zone silent for the whole fail-hot time still fails hot. Same interface as BackgroundReads for "temps".
  """

  def __init__(self, thermal_config, period_s: float = DT_HW, clock: Callable[[], float] = time.monotonic):
    self._clock = clock
    self._layout: list[tuple[str, list[str] | str]] = []  # (msg field, zone key or list of zone keys)
    self._names: dict[str, str] = {}
    self._readers: dict[str, BackgroundReads] = {}
    for f in fields(thermal_config):
      v = getattr(thermal_config, f.name)
      if v is None:
        continue
      zones = v if isinstance(v, list) else [v]
      keys = [f"{f.name}{i}" if isinstance(v, list) else f.name for i in range(len(zones))]
      for key, zone in zip(keys, zones, strict=True):
        self._names[key] = str(getattr(zone, "name", key))
        # the zone read logs its own slow-zone line; no second "slow read" line from the reader
        self._readers[key] = BackgroundReads(f"thermal-{key}", {key: (lambda z=zone: read_one_zone(z, clock))}, {},
                                             period_s=period_s, slow_s=float("inf"), clock=clock)
      self._layout.append((f.name + "TempC", keys if isinstance(v, list) else keys[0]))
    self._stale_logged: frozenset[str] = frozenset()

  @property
  def zone_keys(self) -> list[str]:
    return list(self._readers)

  def start(self, end_event: threading.Event) -> list[threading.Thread]:
    return [r.start(end_event) for r in self._readers.values()]

  def _zone(self, key: str) -> tuple[Any, bool]:
    return self._readers[key].snapshot(key)

  def snapshot(self, key: str = "temps", default: Any = None) -> tuple[Any, bool]:
    """(temperatures, whether every zone has a real reading). Before that, (default, False) as BackgroundReads gives."""
    if key != "temps":
      return default, False
    zone = {k: self._zone(k) for k in self._readers}
    if not all(have for _, have in zone.values()):
      return default, False
    temps: dict = {}
    for field, keys in self._layout:
      temps[field] = [zone[k][0] for k in keys] if isinstance(keys, list) else zone[keys][0]
    return temps, True

  def has_value(self, key: str = "temps") -> bool:
    return key == "temps" and all(self._readers[k].has_value(k) for k in self._readers)

  def zone_ages(self) -> dict[str, float | None]:
    """Seconds since each zone's last real reading (None before its first), keyed by zone name."""
    return {self._names[k]: self._readers[k].age_s(k) for k in self._readers}

  def age_s(self, key: str = "temps") -> float | None:
    """Age of the oldest zone reading, None while any zone has never read (ThermalStaleness then counts from its start)."""
    if key != "temps" or not self._readers:
      return None
    ages = [self._readers[k].age_s(k) for k in self._readers]
    return None if any(a is None for a in ages) else max(ages)

  def log_stale_zones(self, stale_after_s: float | None = None) -> list[str]:
    """Names of the zones silent for longer than THERMAL_STALE_S; logs the set when it changes."""
    limit = THERMAL_STALE_S if stale_after_s is None else stale_after_s
    ages = self.zone_ages()
    stale = frozenset(n for n, a in ages.items() if a is not None and a > limit)
    if stale != self._stale_logged:
      if stale:
        cloudlog.event("hardwared thermal zones stale", error=True, zones=sorted(stale),
                       fresh=sorted(n for n in ages if n not in stale), age_s={n: round(ages[n], 1) for n in sorted(stale)})
      else:
        cloudlog.event("hardwared thermal zones fresh again", zones=sorted(self._stale_logged))
      self._stale_logged = stale
    return sorted(stale)


class ThermalStaleness:
  """Tracks how old the cached thermal reading is, as seen by the deviceState loop.

  Before the first reading the age counts from construction, so a reader that
  never returns still goes stale.
  """

  def __init__(self, stale_after_s: float | None = None, clock: Callable[[], float] = time.monotonic):
    self._stale_after_s = THERMAL_STALE_S if stale_after_s is None else stale_after_s
    self._clock = clock
    self._t_created = clock()
    self.stale = False
    self.stale_since: float | None = None

  def update(self, age_s: float | None) -> bool:
    now = self._clock()
    age = (now - self._t_created) if age_s is None else age_s
    stale = age > self._stale_after_s
    if stale and not self.stale:
      self.stale_since = now
      cloudlog.event("hardwared thermal stale", error=True, age_s=round(age, 1))
    elif not stale and self.stale:
      cloudlog.event("hardwared thermal fresh again", error=True, stale_s=round(now - (self.stale_since or now), 1))
      self.stale_since = None
    self.stale = stale
    return stale

  @property
  def stale_s(self) -> float:
    return 0.0 if self.stale_since is None else self._clock() - self.stale_since


class ReadStaleness:
  """Which keys of a background reader have gone without a successful read for stale_after_s.

  Before a key's first read its age counts from construction, so a reader
  that hangs from the start still shows up. Logs the stale set when it
  changes. Values are not touched: the caller keeps the last real value (or a
  fail-closed placeholder before the first read).
  """

  def __init__(self, name: str, stale_after_s: float | None = None, clock: Callable[[], float] = time.monotonic):
    self.name = name
    self._stale_after_s = stale_after_s
    self._clock = clock
    self._t_created = clock()
    self.stale: set[str] = set()

  def update(self, ages: dict[str, float | None]) -> set[str]:
    limit = DEVICE_STALE_S if self._stale_after_s is None else self._stale_after_s
    since_start = self._clock() - self._t_created
    ages_now = {k: (since_start if a is None else a) for k, a in ages.items()}
    stale = {k for k, a in ages_now.items() if a > limit}
    if stale - self.stale:
      cloudlog.warning(f"hardwared {self.name} read stale (no fresh value for {limit:.0f} s): {', '.join(sorted(stale - self.stale))}")
      cloudlog.event("hardwared device reads stale", error=True, reader=self.name, keys=sorted(stale),
                     age_s={k: round(ages_now[k], 1) for k in sorted(stale)}, never_read=sorted(k for k in stale if ages[k] is None))
    if self.stale - stale:
      cloudlog.event("hardwared device reads fresh again", error=True, reader=self.name, keys=sorted(self.stale - stale))
    self.stale = stale
    return stale


# Free space or memory with no fresh value for this long, after its first real read, blocks NEW onroad entry.
ENTRY_STALE_S = 60.0
ENTRY_GATE_KEYS = ("free_space", "memory")


class StaleEntryGate:
  """Startup condition: False while offroad and free space or memory has had no fresh read for ENTRY_STALE_S.

  Only after a key's first real read (before it, the fail-closed placeholders already apply). It never forces
  offroad: while onroad a stale read is logged once and the drive keeps going; the gate only answers whether a new
  onroad entry may start. A fresh read clears it.
  """

  def __init__(self, stale_after_s: float | None = None, keys: tuple[str, ...] = ENTRY_GATE_KEYS):
    self._stale_after_s = ENTRY_STALE_S if stale_after_s is None else stale_after_s
    self._keys = keys
    self.stale: set[str] = set()
    self._logged: tuple[bool, frozenset[str]] | None = None

  def update(self, ages: dict[str, float | None], onroad: bool) -> bool:
    stale = {k for k in self._keys if ages.get(k) is not None and ages[k] > self._stale_after_s}
    state = (bool(onroad), frozenset(stale))
    if stale and state != self._logged:
      if onroad:
        cloudlog.event("hardwared device reads stale while onroad: staying onroad, new entry blocked once offroad",
                       error=True, keys=sorted(stale), age_s={k: round(ages[k], 1) for k in sorted(stale)})
      else:
        cloudlog.event("hardwared device reads stale: onroad entry blocked until a fresh read", error=True,
                       keys=sorted(stale), age_s={k: round(ages[k], 1) for k in sorted(stale)})
    elif not stale and self.stale:
      cloudlog.event("hardwared device reads fresh: onroad entry gate cleared", keys=sorted(self.stale))
    self._logged = state if stale else None
    self.stale = stale
    return onroad or not stale


def stale_thermal_policy(params=None) -> str:
  """STALE_THERMAL_POLICY if set ("strict" if it is not a known policy), else per car from params: "nap" on Pre-AP, AP1 and AP2
  (NAP_FINGERPRINTS), "strict" on any other car and while the car is unknown (no params, no CarModel / persistent
  fingerprint, or any read error)."""
  if STALE_THERMAL_POLICY is not None:
    if STALE_THERMAL_POLICY in STALE_THERMAL_POLICIES:
      return STALE_THERMAL_POLICY
    cloudlog.event("hardwared unknown stale thermal policy, using strict", error=True, policy=str(STALE_THERMAL_POLICY))
    return "strict"
  if params is None:
    return "strict"
  fingerprints = [fp for fp in (_car_model(params), _persistent_fingerprint(params)) if fp]
  return "nap" if fingerprints and all(fp in NAP_FINGERPRINTS for fp in fingerprints) else "strict"


PREAP_FINGERPRINT = "TESLA_PREAP_MODELS"
# Cars that get the "nap" stale rule by default: Pre-AP Model S, AP1 Model S and X, AP2 / AP2.5 Model S and X (opendbc tesla_ap1 CAR names).
NAP_FINGERPRINTS = frozenset((PREAP_FINGERPRINT, "TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_AP2_MODELX"))


def _car_model(params) -> str | None:
  try:
    raw = params.get("CarModel")
    value = raw.decode() if isinstance(raw, bytes) else raw
    return str(value).strip() or None if value is not None else None
  except Exception:
    return None


def _persistent_fingerprint(params) -> str | None:
  """carFingerprint of CarParamsPersistent (card.py writes it on every start), None if unset or unreadable."""
  try:
    raw = params.get("CarParamsPersistent")
    if not raw:
      return None
    from opendbc.car.structs import car
    with car.CarParams.from_bytes(raw) as cp:
      return str(cp.carFingerprint).strip() or None
  except Exception:
    return None


def fail_hot_thermal_status(status: int, stale: bool, stale_s: float, last_temp: float, warm_temp: float,
                            ok: int, overheated: int, fail_hot_s: float | None = None, strict: bool = False) -> int:
  """thermalStatus to publish when the temperatures may be stale.

  Fresh: unchanged. Stale: never cooler than the band logic gave from the
  held temperatures, and at least `overheated` if the last reading was already
  warm (status above ok, or temperature at or above warm_temp) or once stale
  for fail_hot_s. strict: at least `overheated` as soon as stale.
  """
  if not stale:
    return status
  if strict:
    return max(status, overheated)
  if fail_hot_s is None:
    fail_hot_s = THERMAL_FAIL_HOT_S
  if status > ok or last_temp >= warm_temp or stale_s >= fail_hot_s:
    return max(status, overheated)
  return status


class LoopStepTimer:
  """Per-step durations for one hardwared loop iteration."""

  def __init__(self, clock: Callable[[], float] = time.monotonic):
    self._clock = clock
    self._t0 = clock()
    self._prev = self._t0
    self.steps: dict[str, float] = {}

  def mark(self, step: str) -> None:
    now = self._clock()
    self.steps[step] = self.steps.get(step, 0.0) + (now - self._prev)
    self._prev = now

  @property
  def total_s(self) -> float:
    return self._clock() - self._t0

  def report_if_slow(self, limit_s: float | None = None) -> bool:
    """Log every step's duration in ms when the iteration took longer than limit_s (default SLOW_LOOP_S)."""
    limit_s = SLOW_LOOP_S if limit_s is None else limit_s
    total = self.total_s
    if total <= limit_s:
      return False
    cloudlog.event("hardwared slow loop", error=True, total_ms=round(total * 1e3, 1),
                   steps_ms={k: round(v * 1e3, 1) for k, v in self.steps.items()})
    return True


# The power reading counts as current for this long after its last successful read (the reader runs every DT_HW).
POWER_FRESH_S = 2.0


def power_draw_value(value: Any, has_value: bool, age_s: float | None, fresh_s: float = POWER_FRESH_S) -> float | None:
  """The power draw to publish: the last reading if it is a real number read within fresh_s, else None (unknown)."""
  if not has_value or value is None or age_s is None or age_s > fresh_s:
    return None
  try:
    value = float(value)
  except (TypeError, ValueError):
    return None
  return value if math.isfinite(value) else None


# The speaker amplifier setup, from the time it was wanted (hardwared start, or an ignition-on enable after a power save):
AMP_FAULT_S = 120.0     # not done yet: deviceState.audioAmpFault (silent permanent warning on the comma, offroad alert)
AMP_ESCALATE_S = 300.0  # still not done: deviceState.audioAmpFaultEscalated (the warning again, once, IC chime where there is a path)
# Extra setup tries after a failed one, seconds after the setup was wanted. Bounded: these three, then stop.
AMP_RETRY_AT_S = (30.0, 90.0, 300.0)


class PowerSaveWorker:
  """Runs the amplifier setup once, then each requested amplifier power save state, on one daemon thread and in order.

  Both talk to the speaker amplifier over I2C (HARDWARE.init_amplifier and HARDWARE.set_amp_power_save). When that bus
  hangs, every transfer waits for the kernel's I2C timeout and the amplifier code retries, which held hardwared's loop
  (and so deviceState) for tens of seconds. Here the loop only posts the state it wants and never waits: the latest
  request wins, a state equal to the one already applied is not re-sent, and the first request is always applied (stock
  applies it on the first loop). The CPU half of power save (big cluster online/offline, governors, IRQs) is not here:
  hardwared writes it inline, before it decides to go onroad.

  It also tracks whether the amplifier is set up, because a failed setup leaves it in global shutdown: alert sounds are then
  silent and nothing else notices. A step that returns False failed (None and True succeeded; an exception failed). The
  amplifier is wanted up from hardwared start, and again from each ignition-on enable after a power save; that is one
  "episode". While the episode's latest enable attempt has not succeeded:
    - after AMP_RETRY_AT_S[i] seconds the amplifier setup is tried again (amp_fn), three times, then it stops trying;
    - fault_level() is 1 from AMP_FAULT_S and 2 from AMP_ESCALATE_S, and 0 as soon as an attempt succeeds.
  A power save (amplifier off by design) closes the episode: level 0, and a failed power save step is ignored.
  Reading the level is only a clock comparison, no hardware access.
  """

  def __init__(self, init_fn: Callable[[], Any] | None, set_fn: Callable[[bool], Any],
               amp_fn: Callable[[], Any] | None = None, clock: Callable[[], float] = time.monotonic):
    self._init_fn = init_fn
    self._set_fn = set_fn
    self._amp_fn = amp_fn
    self._clock = clock
    self._cond = threading.Condition()
    self._wanted: bool | None = None
    self.applied: bool | None = None
    self.initialized = False
    self.thread: threading.Thread | None = None
    self._amp_ok = init_fn is None                     # nothing to set up
    self._amp_since: float | None = clock()            # None: no episode (power save)
    self._amp_tries = 0

  def request(self, enabled: bool) -> None:
    with self._cond:
      self._wanted = bool(enabled)
      self._cond.notify()

  def fault_level(self) -> int:
    """0: fine (or in power save). 1: setup not done for AMP_FAULT_S. 2: not done for AMP_ESCALATE_S."""
    with self._cond:
      if self._amp_since is None or self._amp_ok:
        return 0
      age = self._clock() - self._amp_since
    return 2 if age >= AMP_ESCALATE_S else (1 if age >= AMP_FAULT_S else 0)

  def _run(self, step: str, fn: Callable[[], Any]) -> bool:
    try:
      result = fn()
    except Exception:
      cloudlog.exception(f"hardwared {step} failed")   # keep the thread alive for the next request
      return False
    return result is not False

  def _enable_result(self, ok: bool) -> None:
    with self._cond:
      if self._amp_since is not None:
        self._amp_ok = ok

  def run_init(self) -> None:
    if self._init_fn is not None and not self.initialized:
      self._enable_result(self._run("amplifier setup", self._init_fn))
    self.initialized = True

  def run_pending(self, timeout: float | None = 0.0) -> bool:
    """Apply the latest request if it differs from the applied state. Returns True if a state was applied."""
    with self._cond:
      if self._wanted is None or self._wanted == self.applied:
        self._cond.wait(timeout)
      wanted = self._wanted
      if wanted is None or wanted == self.applied:
        return False
      if not wanted and self.applied:
        # ignition on after a power save: the amplifier is wanted up again, a new episode
        self._amp_since, self._amp_ok, self._amp_tries = self._clock(), False, 0
    ok = self._run("amplifier power save", lambda: self._set_fn(wanted))
    if wanted:
      with self._cond:
        self._amp_since, self._amp_ok = None, True     # amplifier off by design: episode closed, the result is ignored
    else:
      self._enable_result(ok)
    self.applied = wanted
    return True

  def run_retry(self) -> bool:
    """One extra amplifier setup try if the episode is failing and the next AMP_RETRY_AT_S time has come."""
    with self._cond:
      if (self._amp_fn is None or self._amp_since is None or self._amp_ok or self._amp_tries >= len(AMP_RETRY_AT_S)
          or self._clock() - self._amp_since < AMP_RETRY_AT_S[self._amp_tries]):
        return False
      self._amp_tries += 1
    self._enable_result(self._run("amplifier setup retry", self._amp_fn))
    return True

  def _loop(self, end_event: threading.Event) -> None:
    self.run_init()
    while not end_event.is_set():
      self.run_pending(timeout=DT_HW)
      self.run_retry()

  def start(self, end_event: threading.Event) -> threading.Thread:
    self.thread = threading.Thread(target=self._loop, args=(end_event,), name="hardwared-power-save", daemon=True)
    self.thread.start()
    return self.thread


# A Params write slower than this is logged by key.
SLOW_PARAMS_WRITE_S = 0.25


class ParamsWriteWorker:
  """hardwared's lock-taking Params writes, on one daemon thread, so a storage stall never holds deviceState.

  Params.put(block=True) and Params.remove() take the params directory lock, and a writer holds that lock across its
  fsync. During an ext4 journal stall one writer stuck in fsync makes every other put/remove (in every process) wait on
  that lock: a Model X tester log showed hardwared's loop held 8 s inside the temperature offroad alert's
  Params().remove(), deviceState stopped and selfdrived raised commIssue. Here the loop only posts the write it wants
  and never waits, as with PowerSaveWorker: one pending write per key, the latest post for a key wins (an older one not
  yet written is dropped), and keys are written in the order they were last posted. A write that raises is logged and
  the thread keeps going. When hardwared stops, whatever is still pending is written once. Params reads stay on the
  loop (lock-free).
  """

  def __init__(self, slow_s: float = SLOW_PARAMS_WRITE_S, clock: Callable[[], float] = time.monotonic):
    self._slow_s = slow_s
    self._clock = clock
    self._cond = threading.Condition()
    self._pending: dict[str, Callable[[], Any]] = {}
    self.thread: threading.Thread | None = None

  def post(self, key: str, write: Callable[[], Any]) -> None:
    """Queue write() as the latest wanted write for key. Never blocks on Params or the disk."""
    with self._cond:
      self._pending.pop(key, None)
      self._pending[key] = write
      self._cond.notify()

  @property
  def pending(self) -> list[str]:
    with self._cond:
      return list(self._pending)

  def run_pending(self, timeout: float | None = 0.0) -> bool:
    """Do the oldest pending write, waiting up to timeout for one. Returns True if a write ran."""
    with self._cond:
      if not self._pending:
        self._cond.wait(timeout)
      if not self._pending:
        return False
      key = next(iter(self._pending))
      write = self._pending.pop(key)
    t0 = self._clock()
    try:
      write()
    except Exception:
      cloudlog.exception(f"hardwared params write failed: {key}")
    dt = self._clock() - t0
    if dt > self._slow_s:
      cloudlog.event("hardwared slow params write", error=True, key=key, ms=round(dt * 1e3, 1))
    return True

  def flush(self) -> None:
    while self.run_pending():
      pass

  def _loop(self, end_event: threading.Event) -> None:
    while not end_event.is_set():
      self.run_pending(timeout=DT_HW)
    self.flush()

  def start(self, end_event: threading.Event) -> threading.Thread:
    self.thread = threading.Thread(target=self._loop, args=(end_event,), name="hardwared-params-writer", daemon=True)
    self.thread.start()
    return self.thread
