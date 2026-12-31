#!/usr/bin/env python3
"""bogpilot_mapd: installs + keeps the pinned mapd running and feeds it GPS.

Activation (ACTIVATION_POLICY, port-like-0.9.7 policy):
  "default_on" (default): the process exists when any map consumer is on (Speed Limit Controller OR Curve Speed
      Control + Map Curve Speed, registry defaults ON) AND at least one valid region is selected (the user's own Map
      Data choice). No region selected -> no process, no download, no network. Saved selections are honoured, never rewritten.
  "adoption": the earlier stock-equivalent mode: additionally requires the Phase3MapDataEnabled marker.
A binary is executed only after verify_installed() (hash + size + aarch64 ELF); a failed install retries with backoff and
never launches anything.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from openpilot.system.bogpilot import car_gps_check
from openpilot.system.bogpilot.osm import installer, regions
from openpilot.system.bogpilot.osm.downloads import DownloadController
from openpilot.system.bogpilot.osm.gps_feed import GpsFeed
from openpilot.system.bogpilot.osm.memparams import MemParams
from openpilot.system.bogpilot.osm.storage import OsmStorage

ADOPTION_MARKER = "Phase3MapDataEnabled"
ACTIVATION_POLICY = "default_on"
RESTART_BACKOFF_S = (2.0, 5.0, 15.0, 60.0)
INSTALL_RETRY_S = 60.0         # 0.9.7 mapd.py: `while not update_mapd(): time.sleep(60)`
INSTALL_LOG_INTERVAL_S = 300.0 # rate-limit repeated install failure warnings to once per 5 min
SCHEDULE_TICK_S = 60.0


def adopted(store) -> bool:
  """File-store marker; unreadable/absent -> False."""
  try:
    from openpilot.common import bogpilot_store as _bs
    return _bs.parse_bool(_bs.read_text(ADOPTION_MARKER), False)
  except Exception:
    return False


def wanted(selection_text, marker_adopted: bool, storage: OsmStorage, manifest: dict | None = None, cached: bool = False,
           require_binary: bool = True) -> bool:
  """marker_adopted = the policy's activation (marker under "adoption", SLC-on under "default_on")."""
  if not marker_adopted:
    return False
  if regions.parse_selection(selection_text).is_empty():
    return False
  if not require_binary:
    return True
  try:
    return installer.verify_installed(storage, manifest or installer.load_manifest(), cached=cached)
  except Exception:
    return False


_STORE_CACHE: tuple[object, object] | None = None


def _as_store(params_or_store):
  """Return a ParamStore for raw Params (which has get_bool but NOT toggle_bool/honoured/defaults).
  Caches the wrapper by exact object identity so manager_condition stays cheap without colliding across tests."""
  global _STORE_CACHE
  from openpilot.common.bogpilot_store import ParamStore
  if isinstance(params_or_store, ParamStore):
    return params_or_store
  # Test store doubles (either implementing toggle_bool, or minimal get_bool-only mocks without .get) pass through.
  if hasattr(params_or_store, "get_bool") and (hasattr(params_or_store, "toggle_bool") or not hasattr(params_or_store, "get")):
    return params_or_store
  if _STORE_CACHE is not None and _STORE_CACHE[0] is params_or_store:
    return _STORE_CACHE[1]
  store = ParamStore(params_or_store)
  _STORE_CACHE = (params_or_store, store)
  return store


def _toggle_on(store, key: str) -> bool:
  if hasattr(store, "toggle_bool"):
    return bool(store.toggle_bool(key))
  return bool(store.get_bool(key))


def slc_enabled(params, cp=None) -> bool:
  """Speed Limit Controller effective activation, matching phase3_speed_control + bogpilot_onroad_toggles.
  Checks SpeedLimitController, DisableOpenpilotLongitudinal, slc_adopted, and (when cp is provided) SLC_PLATFORMS
  plus openpilotLongitudinalControl. Any read problem -> False (fail closed)."""
  try:
    store = _as_store(params)
    if not _toggle_on(store, "SpeedLimitController"):
      return False
    from openpilot.common.bogpilot_store import ParamStore
    if isinstance(store, ParamStore) or hasattr(store, "toggle_bool"):
      if _toggle_on(store, "DisableOpenpilotLongitudinal"):
        return False
    from openpilot.selfdrive.controls.lib import phase3_speed_control as _psc
    if not _psc.slc_adopted(store):
      return False
    if cp is not None:
      from openpilot.common.bogpilot_onroad_toggles import SLC_PLATFORMS
      fp = str(getattr(cp, "carFingerprint", "") or "")
      if fp not in SLC_PLATFORMS or not bool(getattr(cp, "openpilotLongitudinalControl", False)):
        return False
    return True
  except Exception:
    return False


def csc_map_enabled(params, cp=None) -> bool:
  """Curve Speed Control + Map Curve Speed effective state (same toggle_bool semantics as ap1_curve_speed).
  When cp is provided and csc_supported(cp) is False, CSC does not need map data on that car. Fail closed on error."""
  try:
    if cp is not None:
      from openpilot.selfdrive.controls.lib.csc_platform import csc_supported
      if not bool(csc_supported(cp)):
        return False
    store = _as_store(params)
    return _toggle_on(store, "CurveSpeedController") and _toggle_on(store, "CSCMapCurvature")
  except Exception:
    return False


def map_data_needed(params, cp=None) -> bool:
  """Shared definition of whether any enabled feature needs mapd v2 data (SLC or CSC + Map Curve Speed).
  Cheap on every manager tick: short-circuits on the first enabled consumer. Fail closed on read error."""
  if cp is None:
    slc = slc_enabled(params)
  else:
    try:
      slc = slc_enabled(params, cp=cp)
    except TypeError:
      slc = slc_enabled(params)
  return slc or csc_map_enabled(params, cp=cp)


def _read_selection(params) -> str:
  if hasattr(params, "raw"):
    v = params.raw("MapsSelected")
  elif hasattr(params, "get"):
    try:
      v = params.get("MapsSelected", "")
    except TypeError:
      v = params.get("MapsSelected")
  else:
    v = _as_store(params).get("MapsSelected", "")
  if isinstance(v, bytes):
    return v.decode("utf-8", errors="ignore")
  return "" if v is None else str(v)


def has_map_data(params, storage: OsmStorage | None = None) -> bool:
  """True when at least one valid map region is selected AND downloaded map files are present on disk."""
  try:
    sel = _read_selection(params)
    if regions.parse_selection(sel).is_empty():
      return False
    return bool((storage or OsmStorage()).has_maps())
  except Exception:
    return False


def activated(params, cp=None) -> bool:
  if ACTIVATION_POLICY == "default_on":
    return map_data_needed(params, cp=cp)
  return adopted(None)


def manager_condition(started, params, CP) -> bool:
  """process_config predicate (called every manager tick, cheap: cached ParamStore + short-circuiting reads).
  default_on: any map consumer on (SLC or CSC + Map Curve Speed on a CSC-supported car) + a region selected."""
  try:
    sel = params.get("MapsSelected")
    if ACTIVATION_POLICY == "default_on":
      return wanted(sel, map_data_needed(params, cp=CP), OsmStorage(), require_binary=False)
    return wanted(sel, adopted(None), OsmStorage(), cached=True)
  except Exception:
    return False


def backoff(n: int) -> float:
  return RESTART_BACKOFF_S[min(n, len(RESTART_BACKOFF_S) - 1)]


GPS_SERVICES = ("gpsLocation", "gpsLocationExternal")    # qcomgpsd (C3X) / ubloxd
CAR_GPS_SERVICE = "bogpilotCarGps"    # legacy Model S / X: the car's own GPS from card, about 1 Hz (car_gps_check.py)


def msg_time(sm, svc):
  """logMonoTime of the service's last message in seconds, or None (then the fix is not cross-checked)."""
  try:
    t = sm.logMonoTime[svc]
  except Exception:
    return None
  return t * 1e-9 if t else None


def feed_step(sm, feed: GpsFeed, now: float) -> None:
  """One gps -> LastGPSPosition step. sm is a SubMaster-like (updated/valid/[]); whichever receiver publishes is used.
  The car's GPS, when there is one, is read first, so the comma fix is checked against the newest car frame."""
  try:
    if sm.updated.get(CAR_GPS_SERVICE) and sm.valid.get(CAR_GPS_SERVICE):
      feed.car(now, sm[CAR_GPS_SERVICE])
  except Exception:
    pass
  for svc in GPS_SERVICES:
    try:
      if sm.updated[svc] and sm.valid[svc]:
        g = sm[svc]
        feed.update(now, g.latitude, g.longitude, g.hasFix, g.horizontalAccuracy, g.speed, g.bearingDeg, getattr(g, "source", None),
                    msg_time(sm, svc))
    except Exception:
      pass
  feed.tick(now)


ENGINE_POLL_S = 2.0          # how often the MapdV2 toggle is re-read (switching engines takes effect within this)
HEARTBEAT_S = 2.0            # BogPilotMapdHeartbeat refresh: the Map Data page tells a stopped downloader from a busy one
CRASH_RETRY_S = 5.0          # main(): run() raised; run it again after this (the manager never restarts a dead process)


def _log_install_failure(version: str, exc: Exception) -> None:
  try:
    from openpilot.common.swaglog import cloudlog
    cloudlog.warning("bogpilot_mapd install failed (%s): %s", version, exc)
  except Exception:
    pass


def _car_parked(sm) -> bool:
  """True when carState reports Park. Missing/invalid/unreadable -> False (fail closed)."""
  if sm is None:
    return False
  try:
    if not sm.valid.get("carState", False) or sm.recv_frame.get("carState", 0) <= 0:
      return False
    gear = getattr(sm["carState"], "gearShifter", None)
    if str(gear).lower().endswith("park"):
      return True
    try:
      from opendbc.car.structs import car
      return gear == car.CarState.GearShifter.park
    except Exception:
      return False
  except Exception:
    return False


def _swap_safe(onroad_fn, sm=None) -> bool:
  """Allow swapping a running compatible mapd binary only while offroad or parked (fail closed -> keep old running)."""
  try:
    if not bool(onroad_fn()):
      return True
  except Exception:
    return False
  return _car_parked(sm)


_IOPRIO_WHO_PROCESS = 1
_IOPRIO_CLASS_IDLE = 3
_IOPRIO_IDLE_VAL = _IOPRIO_CLASS_IDLE << 13
_SYS_IOPRIO_SET = {"aarch64": 30, "arm64": 30, "x86_64": 251}


def _set_bg_staging_priority() -> tuple[int | None, int | None]:
  """Lower ONLY the calling staging thread to nice 19 and idle I/O priority on Linux (never the supervisor process)."""
  nice_val: int | None = None
  ioprio_rc: int | None = None
  if sys.platform.startswith("linux"):
    try:
      import ctypes, platform, threading
      tid = threading.get_native_id()
      libc = ctypes.CDLL("libc.so.6", use_errno=True)
      if int(libc.setpriority(os.PRIO_PROCESS, tid, 19)) == 0:
        nice_val = os.getpriority(os.PRIO_PROCESS, tid)
      nr = _SYS_IOPRIO_SET.get(platform.machine())
      if nr is not None:
        ioprio_rc = int(libc.syscall(nr, _IOPRIO_WHO_PROCESS, tid, _IOPRIO_IDLE_VAL))
    except Exception:
      pass
  return nice_val, ioprio_rc


def run(storage: OsmStorage | None = None, mem: MemParams | None = None, popen=subprocess.Popen, sm=None,
        sleep=time.sleep, monotonic=time.monotonic, max_ticks: int | None = None, fetch=None, scheduler=None,
        resumer=None, prioritize=None, preexec=None, engine=None, fetcher_factory=None, write_settings=None,
        bg_upgrade: bool = True, swap_allowed=None) -> dict:
  """Supervise mapd + GPS feed. Returns counters (launches, installs, ticks, restarts) for tests; loops forever in production.

  Map downloads run whether the car is parked or driving (pick a state at a charger, the download continues on the
  road over the hotspot). They are kept out of the way instead:
  scheduler: optional object with tick() (scheduler.UpdateScheduler): the "Automatically Update Maps" consumer, asked once a minute.
  resumer: optional resume.Resumer, stepped once a second: fills the cells a download missed, and returns "stalled" /
    "no_space" when mapd has to be restarted (a hung download, or free space under the floor).
  prioritize: optional callable(pid, downloading) that sets mapd's CPU / IO priority (priority.apply), called when the
    download state changes. preexec: popen preexec_fn (priority.preexec_low_priority in production).
  engine: optional callable -> bool, True = mapd v2 (param MapdV2, re-read every ENGINE_POLL_S). None = always v1.
    v2: the pinned v2 binary (osm/mapd_v2) runs with BogPilot's MapdSettings (mapd_v2.write_settings) and is never stopped
    for a download: the resumer gets fetcher_factory() (a resume.FetchProcess) and fetches cells out of process, and a
    stalled / no-space download only stops that fetch. Switching engines stops the running mapd and starts the other."""
  storage = storage or OsmStorage()
  mem = mem or MemParams()
  v2 = False
  if engine is not None:
    try:
      v2 = bool(engine())
    except Exception:
      v2 = False
  manifest = installer.load_engine_manifest(v2)
  next_engine = 0.0
  fetch = fetch or installer.urllib_fetch
  feed = GpsFeed(mem, car_gps_check.CarGpsCheck())
  import threading
  proc, launches, installs, ticks, next_start, next_install, next_schedule = None, 0, 0, 0, 0.0, 0.0, 0.0
  restarts, next_resume, downloading, next_beat = 0, 0.0, None, 0.0
  running_ver: str | None = None
  bg_thread: threading.Thread | None = None
  bg_err: list[Exception] = []
  last_fail_log = -1e9

  def _note_fail(now_t: float, exc: Exception) -> None:
    nonlocal last_fail_log
    if now_t - last_fail_log >= INSTALL_LOG_INTERVAL_S:
      last_fail_log = now_t
      _log_install_failure(str(manifest.get("version", "?")), exc)

  def _start_bg_upgrade(now_t: float) -> None:
    nonlocal bg_thread, next_install, installs
    if bg_thread is not None and bg_thread.is_alive():
      return
    if now_t < next_install:
      return
    next_install = now_t + INSTALL_RETRY_S
    installs += 1
    def _work():
      try:
        if bg_upgrade:
          _set_bg_staging_priority()
        installer.stage_resumable(storage, manifest, fetch)
      except installer.InstallBusyError:
        pass  # another downloader (e.g. updated prefetch) is already fetching this sha256
      except Exception as exc:
        bg_err.append(exc)
    if bg_upgrade:
      bg_thread = threading.Thread(target=_work, daemon=True)
      bg_thread.start()
    else:
      _work()
  dl = DownloadController(mem, storage)

  def set_fetcher(on):
    if resumer is None:
      return
    cur = getattr(resumer, "fetcher", None)
    if on and cur is None and fetcher_factory is not None:
      resumer.fetcher = fetcher_factory()
    elif not on and cur is not None:
      cur.stop()
      resumer.fetcher = None
  try:
    set_fetcher(v2)
    while max_ticks is None or ticks < max_ticks:
      ticks += 1
      now = monotonic()
      if now >= next_beat:
        next_beat = now + HEARTBEAT_S
        mem.put("BogPilotMapdHeartbeat", "1")     # the Map Data page reads the file age (MemParams.age_s), not the value
      if engine is not None and now >= next_engine:
        next_engine = now + ENGINE_POLL_S
        try:
          want = bool(engine())
        except Exception:
          want = False                         # unreadable toggle: the existing engine (v1)
        if want != v2:
          v2 = want
          manifest = installer.load_engine_manifest(v2)
          set_fetcher(v2)
          if proc is not None and proc.poll() is None:
            proc.terminate()                   # switch engines: the other binary starts right away
            try:
              proc.wait(timeout=5)
            except Exception:
              try:
                proc.kill()
              except Exception:
                pass
          proc, next_start, next_install, downloading = None, 0.0, 0.0, None
      if sm is not None:
        sm.update(100)                         # blocks up to 100 ms on the GPS poll service (no busy loop)
        feed_step(sm, feed, now)
      if scheduler is not None and now >= next_schedule:
        next_schedule = now + SCHEDULE_TICK_S
        try:
          scheduler.tick()
        except Exception:
          pass                                 # a scheduling problem must never stop mapd or the GPS feed
      if resumer is not None and now >= next_resume:
        next_resume = now + 1.0
        try:
          r = resumer.step()
        except Exception:
          r = "error"
        v1_pause = r == "paused_onroad" and bool(downloading)   # an automatic update still running in mapd v1 at drive off
        if (r in ("stalled", "no_space") or v1_pause) and not v2 and proc is not None and proc.poll() is None:
          proc.terminate()                     # mapd v1.12.0 has no cancel and no HTTP timeout: restart it without the request
          restarts += 1
        if prioritize is not None and not v2 and proc is not None and proc.poll() is None:
          try:
            busy = dl.progress().active and r != "paused_onroad"   # a paused update: mapd back to its normal priority
            if busy != downloading:
              downloading = busy
              prioritize(proc.pid, busy)
          except Exception:
            pass
      if bg_err:
        _note_fail(now, bg_err.pop(0))
      if proc is not None and proc.poll() is None and running_ver is not None and running_ver != manifest["version"]:
        # Running a verified compatible previous binary: stage the new pinned version in the background and swap
        # only when swap_allowed() permits so map curves never drop mid-drive.
        ready = (installer.verify_installed(storage, manifest, cached=True)
                 or installer.verify_staged(storage, manifest, cached=True))
        if ready:
          can_swap = True
          if swap_allowed is not None:
            try:
              can_swap = bool(swap_allowed())
            except Exception:
              can_swap = False
          if can_swap:
            if not installer.verify_installed(storage, manifest, cached=True):
              installer.adopt_staged(storage, manifest)
            if installer.verify_installed(storage, manifest, cached=False):
              proc.terminate()
              restarts += 1
              running_ver = None
              next_start = now
        else:
          _start_bg_upgrade(now)
      if proc is None or proc.poll() is not None:
        if now >= next_start:
          installer.adopt_staged(storage, manifest)
          ver = installer.verify_compatible(storage, manifest)
          if ver is None:
            # No pinned or compatible binary installed: try resumable install and log failures (rate-limited).
            if now >= next_install:
              next_install = now + INSTALL_RETRY_S
              installs += 1
              try:
                installer.install_resumable(storage, manifest, fetch)
              except Exception as exc:
                _note_fail(now, exc)
            if sm is None:
              sleep(0.1)
            continue
          running_ver = ver
          mem.root.mkdir(parents=True, exist_ok=True)
          mem.put("MapdLogLevel", "disabled")
          kw = {"preexec_fn": preexec} if (preexec is not None and not v2) else {}   # v2 never downloads: normal priority
          if v2:
            from openpilot.system.bogpilot.osm.mapd_v2 import launch_env
            kw["env"] = launch_env()           # openpilot msgq paths (/dev/shm/msgq_*) even before logmessaged is up
          if v2 and write_settings is not None:
            try:
              write_settings()                 # every mapd control off, BogPilot decides (mapd_v2.settings_json)
            except Exception:
              pass
          # mapd v1.12.0 writes ./offline and tmp/ relative to its cwd; v2 uses /data/media/0/osm, the same directory
          proc = popen([str(installer.binary_path(storage, manifest))], cwd=str(storage.root), **kw)
          downloading = None
          launches += 1
          next_start = now + backoff(launches - 1)
      if sm is None:
        sleep(0.1)
  finally:
    # also on an exception: never leave an orphan mapd / fetch behind (main() runs run() again)
    if proc is not None and proc.poll() is None:
      proc.terminate()
    f = getattr(resumer, "fetcher", None)
    if f is not None:
      try:
        f.stop()
      except Exception:
        pass
    g = getattr(resumer, "_gap", None)
    if g is not None:
      try:
        g.stop()
      except Exception:
        pass
    if bg_thread is not None and bg_thread.is_alive():
      bg_thread.join(timeout=1.0)
    mem.remove("BogPilotMapdHeartbeat")
  return {"launches": launches, "installs": installs, "ticks": ticks, "restarts": restarts}


def main():  # pragma: no cover - process entry
  from openpilot.cereal import messaging
  from openpilot.common.bogpilot_store import ParamStore
  from openpilot.system.bogpilot.osm import priority
  from openpilot.system.bogpilot.osm.resume import Resumer
  from openpilot.system.bogpilot.osm.scheduler import UpdateScheduler
  from openpilot.system.bogpilot.osm.map_data_controller import downloads_allowed
  storage, mem = OsmStorage(), MemParams()
  store = ParamStore()

  def prioritize(pid, downloading):
    # mapd v1 downloads inside mapd: while it does, every mapd thread is nice 19 on the non driving cores
    priority.apply(pid, priority.DOWNLOAD_NICE if downloading else priority.BASE_NICE,
                   cores=priority.MAP_CORES if downloading else priority.all_cores())

  from openpilot.system.bogpilot.osm import mapd_v2
  from openpilot.system.bogpilot.osm.cell_fetch import OnroadReader
  from openpilot.system.bogpilot.osm.resume import FetchProcess
  onroad_reader = OnroadReader()
  sm = messaging.SubMaster(list(GPS_SERVICES) + [CAR_GPS_SERVICE, "carState"], poll=GPS_SERVICES[0])
  while True:
    # The manager never restarts a process that died (process.py start() returns while proc is set), so one exception here
    # used to leave Map Data on "Waiting for the map downloader..." until a reboot. Log it and run again instead.
    try:
      run(storage=storage, mem=mem, sm=sm,
          scheduler=UpdateScheduler(store, mem=mem, storage=storage),
          resumer=Resumer(mem, storage, allowed=lambda: downloads_allowed(store),
                          gap_fetcher=FetchProcess(storage, preexec=priority.preexec_low_priority)),
          prioritize=prioritize, preexec=priority.preexec_low_priority,
          engine=lambda: mapd_v2.engine_v2(store),
          fetcher_factory=lambda: FetchProcess(storage, preexec=priority.preexec_low_priority),
          write_settings=mapd_v2.write_settings,
          swap_allowed=lambda: _swap_safe(onroad_reader, sm))
    except Exception:
      try:
        from openpilot.common.swaglog import cloudlog
        cloudlog.exception("bogpilot_mapd: supervisor loop failed, restarting")
      except Exception:
        pass
      time.sleep(CRASH_RETRY_S)


if __name__ == "__main__":
  main()
