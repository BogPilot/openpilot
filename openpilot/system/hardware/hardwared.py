#!/usr/bin/env python3
import fcntl
import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from collections import OrderedDict, namedtuple

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.cereal.services import SERVICE_LIST
from openpilot.common.utils import strip_deprecated_keys
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import DT_HW
from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
from openpilot.common.hardware import HARDWARE, COMMA_HARDWARE, PC
from openpilot.common.basedir import BASEDIR
from openpilot.common.git import get_short_branch
from openpilot.common.hardware.usb import CHESTNUT_FW_VERSION, CHESTNUT_USB_PRODUCT, get_usb_state, get_usb_topology, is_chestnut_usb_id, set_usb_state
from openpilot.common.linux import LinuxSystemStats
from openpilot.system.loggerd.config import get_available_percent
from openpilot.common.swaglog import cloudlog
from openpilot import jetlink_adapter
from openpilot.system.hardware.power_monitoring import PowerMonitoring
from openpilot.system.hardware.fan_controller import FanController
from openpilot.system.hardware.fan_rpm_match import FanRpmMatch
from openpilot.system.hardware.bg_reads import (BackgroundReads, LoopStepTimer, ParamsWriteWorker, PowerSaveWorker, ReadStaleness,
                                                StaleEntryGate, ThermalStaleness, ZoneThermalReads, fail_hot_thermal_status,
                                                power_draw_value, stale_thermal_policy)
from openpilot.system.hardware.chestnut.monitoring import chestnut_state_thread
from openpilot.system.hardware.chestnut.status import ChestnutStatus
from openpilot.common.version import terms_version, training_version
from openpilot.system.athena.registration import UNREGISTERED_DONGLE_ID

ThermalStatus = log.DeviceState.ThermalStatus
NetworkType = log.DeviceState.NetworkType
NetworkStrength = log.DeviceState.NetworkStrength
CURRENT_TAU = 15.   # 15s time constant
TEMP_TAU = 5.   # 5s time constant
DISCONNECT_TIMEOUT = 5.  # wait 5 seconds before going offroad after disconnect so you get an alert
PANDA_STATES_TIMEOUT = round(1000 / SERVICE_LIST['pandaStates'].frequency * 1.5)  # 1.5x the expected pandaState frequency
ONROAD_CYCLE_TIME = 1  # seconds to wait offroad after requesting an onroad cycle
JETLINK_SHUTDOWN_CAP_S = 30.  # Jetlink's SHUTDOWN_TIMEOUT of 25 s plus 5 s, written out so it holds without Jetlink
FIRST_READ_WAIT_S = 2.  # startup only: how long to wait for the first background reads before the loop starts

class Chestnut:
  # flash before going onroad, modeld ignores chestnut until the product string matches
  MAX_ATTEMPTS = 3
  RETRY_INTERVAL = 20.
  STARTUP_TIMEOUT = 30.

  def __init__(self):
    self.thread: threading.Thread | None = None
    self.attempts = 0
    self.last_attempt = 0.
    self.flashed = False
    self.mismatch = False

  @property
  def flashing(self) -> bool:
    return self.thread is not None and self.thread.is_alive() and time.monotonic() - self.last_attempt < self.STARTUP_TIMEOUT

  @property
  def failed(self) -> bool:
    return self.mismatch and self.attempts >= self.MAX_ATTEMPTS and self.thread is not None and not self.thread.is_alive() and not self.flashed

  def flash(self) -> None:
    ret = subprocess.run(["sudo", sys.executable, os.path.join(BASEDIR, "openpilot/system/hardware/chestnut/flash.py"), CHESTNUT_FW_VERSION],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    cloudlog.event("chestnut flash done", returncode=ret.returncode, output=ret.stdout[-1000:], error=ret.returncode != 0)
    self.flashed = ret.returncode == 0

  def update(self, offroad: bool, usb_state: list[dict]) -> None:
    self.mismatch = any(is_chestnut_usb_id(d["vendorId"], d["productId"], include_bootloader=True) and
                        d["product"] != CHESTNUT_USB_PRODUCT for d in usb_state)
    if not self.mismatch:
      self.flashed = False
      return

    if not offroad or self.flashed or self.attempts >= self.MAX_ATTEMPTS:
      return
    if self.thread is not None and self.thread.is_alive():
      return
    if self.attempts > 0 and time.monotonic() - self.last_attempt < self.RETRY_INTERVAL:
      return

    self.attempts += 1
    self.last_attempt = time.monotonic()
    cloudlog.warning(f"chestnut firmware out of date, flashing (attempt {self.attempts})")
    self.thread = threading.Thread(target=self.flash, daemon=True)
    self.thread.start()


ThermalBand = namedtuple("ThermalBand", ['min_temp', 'max_temp'])
HardwareState = namedtuple("HardwareState", ['network_type', 'network_info', 'network_strength', 'network_stats',
                                             'network_metered', 'modem_temps', 'usb_state'])

# List of thermal bands. We will stay within this region as long as we are within the bounds.
# When exiting the bounds, we'll jump to the lower or higher band. Bands are ordered in the dict.
if HARDWARE.get_device_type() == "mici":
  THERMAL_BANDS = OrderedDict({
    ThermalStatus.ok: ThermalBand(None, 100.0),
    ThermalStatus.overheated: ThermalBand(92.0, 107.),
    ThermalStatus.critical: ThermalBand(98.0, None),
  })
else:
  THERMAL_BANDS = OrderedDict({
    ThermalStatus.ok: ThermalBand(None, 96.0),
    ThermalStatus.overheated: ThermalBand(88.0, 107.),
    ThermalStatus.critical: ThermalBand(94.0, None),
  })

# Override to highest thermal band when offroad and above this temp
OFFROAD_DANGER_TEMP = 85 if HARDWARE.get_device_type() == "mici" else 75

prev_offroad_states: dict[str, tuple[bool, str | None]] = {}

BOGPILOT_SCRUB_BOOST_MAX_AGE_S = 30.0
BOGPILOT_UPLOAD_STATUS_DEFAULT = "/dev/shm/bogpilot_upload_status.json"


def bogpilot_scrub_active(status_path: str | None = None,
                          max_age_s: float = BOGPILOT_SCRUB_BOOST_MAX_AGE_S,
                          now: float | None = None) -> bool:
  """Return True iff BogPilot uploaderd is actively scrubbing and its status file is fresh.

  Fails closed (False) on any missing file, I/O or JSON error, or stale mtime.
  """
  path = status_path or os.environ.get("BOGPILOT_UPLOAD_STATUS", BOGPILOT_UPLOAD_STATUS_DEFAULT)
  try:
    st = os.stat(path)
    cur = time.time() if now is None else now
    age = cur - st.st_mtime
    if age > max_age_s or age < -max_age_s:
      return False
    if st.st_size <= 0 or st.st_size > 65536:
      return False
    with open(path, "r", encoding="utf-8") as f:
      doc = json.load(f)
  except Exception:
    return False
  if not isinstance(doc, dict):
    return False
  explicit = doc.get("scrubbing_active")
  if isinstance(explicit, bool):
    return explicit
  if doc.get("state") == "scrubbing":
    return True
  workers = doc.get("workers")
  if isinstance(workers, dict):
    prep = workers.get("prep")
    if isinstance(prep, list):
      for row in prep:
        if isinstance(row, dict) and row.get("step") == "Preparing":
          return True
  return False


def should_cpu_power_save(should_pwrsave: bool, thermal_status,
                          status_path: str | None = None,
                          max_age_s: float = BOGPILOT_SCRUB_BOOST_MAX_AGE_S,
                          now: float | None = None) -> bool:
  """Decide CPU power-save state. Keeps the big cluster online offroad only while BogPilot
  is actively scrubbing with a fresh status file and thermals are cool (ThermalStatus.ok)."""
  if not should_pwrsave:
    return False
  if thermal_status != ThermalStatus.ok:
    return True
  if bogpilot_scrub_active(status_path=status_path, max_age_s=max_age_s, now=now):
    return False
  return True

# hardware_thread's Params writer: set, the alert writes below are posted to it and never wait on the Params lock
params_writer: ParamsWriteWorker | None = None


def set_offroad_alert_if_changed(offroad_alert: str, show_alert: bool, extra_text: str | None=None):
  if prev_offroad_states.get(offroad_alert, None) == (show_alert, extra_text):
    return
  prev_offroad_states[offroad_alert] = (show_alert, extra_text)
  if params_writer is None:
    set_offroad_alert(offroad_alert, show_alert, extra_text)
  else:
    params_writer.post(offroad_alert, lambda: set_offroad_alert(offroad_alert, show_alert, extra_text))

def temperature_alert_text(show_alert: bool, have_temps: bool, temp_c: float) -> str | None:
  """Offroad_TemperatureTooHigh's text: None while the alert is off, else the temperature in whole degrees (or "no reading").

  Whole degrees and None when off, so the alert is only rewritten when what it shows changes (a 0.1 C text changed on
  about every other loop, and each change was a Params write that takes the Params lock)."""
  if not show_alert:
    return None
  return f"{temp_c:.0f}C" if have_temps else "no reading"

def set_amp_offroad_alert(level: int):
  """Offroad_AudioAmpFailure from level 1 (amplifier setup not done for 120 s); from level 2 (300 s) it says so too."""
  try:
    set_offroad_alert_if_changed("Offroad_AudioAmpFailure", level >= 1, " Still not fixed after 5 minutes." if level >= 2 else None)
  except Exception:
    pass   # a libparams_c.so built before this key existed must never stop deviceState

def touch_thread(end_event):
  count = 0

  pm = messaging.PubMaster(["touch"])

  event_format = "llHHi"
  event_size = struct.calcsize(event_format)
  event_frame = []

  with open("/dev/input/by-path/platform-894000.i2c-event", "rb") as event_file:
    fcntl.fcntl(event_file, fcntl.F_SETFL, os.O_NONBLOCK)
    while not end_event.is_set():
      if (count % int(1. / DT_HW)) == 0:
        event = event_file.read(event_size)
        if event:
          (sec, usec, etype, code, value) = struct.unpack(event_format, event)
          if etype != 0 or code != 0 or value != 0:
            touch = log.Touch.new_message()
            touch.sec = sec
            touch.usec = usec
            touch.type = etype
            touch.code = code
            touch.value = value
            event_frame.append(touch)
          else: # end of frame, push new log
            msg = messaging.new_message('touch', len(event_frame), valid=True)
            msg.touch = event_frame
            pm.send('touch', msg)
            event_frame = []
          continue

      count += 1
      time.sleep(DT_HW)


def hw_state_thread(end_event, hw_queue):
  """Handles non critical hardware state, and sends over queue"""
  count = 0
  prev_hw_state = None
  prev_usb_topology = set()

  while not end_event.is_set():
    usb_topology = get_usb_topology()
    usb_changed = usb_topology != prev_usb_topology

    # these are expensive calls. update every 10s or when USB devices change
    if (count % int(10. / DT_HW)) == 0 or usb_changed:
      prev_usb_topology = usb_topology
      try:
        network_type = HARDWARE.get_network_type()
        modem_temps = HARDWARE.get_modem_temperatures()
        if len(modem_temps) == 0 and prev_hw_state is not None:
          modem_temps = prev_hw_state.modem_temps

        tx, rx = HARDWARE.get_modem_data_usage()

        hw_state = HardwareState(
          network_type=network_type,
          network_info=HARDWARE.get_network_info(),
          network_strength=HARDWARE.get_network_strength(network_type),
          network_stats={'wwanTx': tx, 'wwanRx': rx},
          network_metered=HARDWARE.get_network_metered(network_type),
          modem_temps=modem_temps,
          usb_state=get_usb_state(),
        )

        try:
          hw_queue.put_nowait(hw_state)
        except queue.Full:
          pass

        prev_hw_state = hw_state
      except Exception:
        cloudlog.exception("Error getting hardware state")

    count += 1
    time.sleep(DT_HW)


def device_reads(system_stats) -> tuple[dict, dict]:
  """Slow non-thermal device reads for the background reader, and the value each key holds until its first read."""
  booted = {"done": False}

  def read_booted() -> bool:
    # the onroad condition latches once this is True, so stop polling the encoder debugfs after that
    if not booted["done"]:
      booted["done"] = bool(HARDWARE.booted())
    return booted["done"]

  reads = {
    "free_space": lambda: get_available_percent(default=100.0),
    "memory": lambda: system_stats.memory_usage_percent() if system_stats is not None else 0.,
    "cpu": lambda: system_stats.cpu_usage_percent() if system_stats is not None else [],
    "gpu": lambda: HARDWARE.get_gpu_usage_percent(),
    "screen_brightness": lambda: HARDWARE.get_screen_brightness(),
    "booted": read_booted,
    "som_power_draw": lambda: HARDWARE.get_som_power_draw(),
  }
  # Before the first real read, free space and memory are fail-closed placeholders, never "healthy":
  # 0 % free blocks going onroad (free_space startup condition) and both make selfdrived refuse to engage.
  defaults = {
    "free_space": 0.0, "memory": 100.0, "cpu": [], "gpu": 0., "screen_brightness": 0,
    "booted": False, "som_power_draw": 0.,
  }
  return reads, defaults


def hardware_thread(end_event, hw_queue) -> None:
  system_stats = LinuxSystemStats() if sys.platform == "linux" else None
  pm = messaging.PubMaster(['deviceState'])
  sm = messaging.SubMaster(["peripheralState", "gpsLocationExternal", "selfdriveState", "pandaStates", "chestnutState"], poll="pandaStates")

  count = 0

  onroad_conditions: dict[str, bool] = {
    "ignition": False,
    "not_onroad_cycle": True,
    "device_temp_good": True,
  }
  startup_conditions: dict[str, bool] = {}
  startup_conditions_prev: dict[str, bool] = {}

  off_ts: float | None = None
  started_ts: float | None = None
  started_seen = False
  startup_blocked_ts: float | None = None
  thermal_status = ThermalStatus.ok

  last_hw_state = HardwareState(
    network_type=NetworkType.none,
    network_info=None,
    network_metered=False,
    network_strength=NetworkStrength.unknown,
    network_stats={'wwanTx': -1, 'wwanRx': -1},
    modem_temps=[],
    usb_state=get_usb_state(),
  )

  all_temp_filter = FirstOrderFilter(0., TEMP_TAU, DT_HW, initialized=False)
  offroad_temp_filter = FirstOrderFilter(0., TEMP_TAU, DT_HW, initialized=False)
  should_start_prev = False
  in_car = False
  engaged_prev = False
  pwrsave = False
  cpu_pwrsave: bool | None = None   # the CPU power save state last written (None: not written yet, or the write failed)
  offroad_cycle_count = 0
  shutdown_since: float | None = None   # Jetlink: when the power-off was first wanted

  params = Params()
  power_monitor = PowerMonitoring()
  # Params writes that take the Params lock (put block=True, remove) run on their own thread: during a storage stall a
  # writer stuck in fsync holds that lock for seconds, and the loop (deviceState) must never wait on it.
  global params_writer
  writer = ParamsWriteWorker()
  writer.start(end_event)
  params_writer = writer
  network_metered_prev: bool | None = None

  uptime_offroad: float = params.get("UptimeOffroad", return_default=True)
  uptime_onroad: float = params.get("UptimeOnroad", return_default=True)
  last_uptime_ts: float = time.monotonic()

  # The amplifier setup and its power save step talk to the speaker amplifier over I2C; a hung bus held this loop (no
  # deviceState) for tens of seconds. They run in order on their own thread; the loop only posts the wanted state.
  # The rest of the hardware init and the CPU power save step (big cluster online/offline, governors, IRQs) are sysfs
  # writes and stay inline, as stock: camerad and modeld pin to cores 6 and 7 when they start, so the cores must be
  # online before deviceState says started.
  HARDWARE.initialize_hardware_except_amp()
  power_save = PowerSaveWorker(HARDWARE.init_amplifier, HARDWARE.set_amp_power_save, amp_fn=HARDWARE.init_amplifier)
  power_save.start(end_event)
  thermal_config = HARDWARE.get_thermal_config()

  # Every slow device read runs on a background thread; the loop below only uses the cached values,
  # so a stalled sysfs read can't stop deviceState. Design from NAP, see bg_reads.py.
  # one reader per thermal zone: a stuck zone holds only its own temperature, the others stay fresh
  thermal_reads = ZoneThermalReads(thermal_config)
  thermal_reads.start(end_event)
  thermal_age = ThermalStaleness()
  dev_reads, dev_defaults = device_reads(system_stats)
  dev = BackgroundReads("device", dev_reads, dev_defaults)
  dev.start(end_event)
  dev_age = ReadStaleness("device")
  # The power monitor (INA231) shares an I2C bus with the speaker amplifier. Its own reader, so a hung bus only makes
  # the power reading unknown and never delays the other device reads; it is not an onroad entry condition.
  power = BackgroundReads("power", {"power_draw": HARDWARE.read_current_power_draw}, {})
  power.start(end_event)
  entry_gate = StaleEntryGate()
  # startup only: let the first readings land so the first deviceState isn't built from defaults
  first_wait_end = time.monotonic() + FIRST_READ_WAIT_S
  while time.monotonic() < first_wait_end and not end_event.is_set():
    if thermal_reads.has_value("temps") and all(dev.has_value(k) for k in dev_reads):
      break
    time.sleep(0.02)

  fan_controller = FanController(int(1./DT_HW))
  chestnut = Chestnut()
  chestnut_status = ChestnutStatus()
  branch = get_short_branch()
  device_type = HARDWARE.get_device_type()  # constant; reading it every tick was a sysfs read on the loop
  # 3X clones with a high-speed fan: trim the duty so the measured RPM tracks a stock 3X fan (never on a stock fan)
  fan_rpm_match = FanRpmMatch(int(1./DT_HW), enabled=device_type == "tizi")
  # read once at start, never in the loop: "strict" goes overheated as soon as temperatures are stale, "nap" only if warm or 60 s more.
  # Per car (bg_reads.stale_thermal_policy): nap on Pre-AP and AP1, strict on any other car and an unknown car.
  strict_stale = stale_thermal_policy(params) == "strict"
  no_temps_logged = False
  first_temps_logged = False
  loop_start = time.monotonic()
  cloudlog.event("hardwared stale thermal policy", policy="strict" if strict_stale else "nap")

  while not end_event.is_set():
    timer = LoopStepTimer()
    sm.update(PANDA_STATES_TIMEOUT)
    timer.mark("sm_update")

    pandaStates = sm['pandaStates']
    peripheralState = sm['peripheralState']

    # handle requests to cycle system started state
    if params.get_bool("OnroadCycleRequested"):
      params.put_bool("OnroadCycleRequested", False, block=True)
      offroad_cycle_count = sm.frame
    onroad_conditions["not_onroad_cycle"] = (sm.frame - offroad_cycle_count) >= ONROAD_CYCLE_TIME * SERVICE_LIST['pandaStates'].frequency
    timer.mark("onroad_cycle")

    if sm.updated['pandaStates'] and len(pandaStates) > 0:

      # Set ignition based on any panda connected
      onroad_conditions["ignition"] = any(ps.ignitionLine or ps.ignitionCan for ps in pandaStates if ps.pandaType != log.PandaState.PandaType.unknown)

      pandaState = pandaStates[0]

      in_car = pandaState.harnessStatus != log.PandaState.HarnessStatus.notConnected

    elif (time.monotonic() - sm.recv_time['pandaStates']) > DISCONNECT_TIMEOUT:
      if onroad_conditions["ignition"]:
        onroad_conditions["ignition"] = False
        cloudlog.error("panda timed out onroad")

    timer.mark("panda_state")

    # Run at 2Hz, plus either edge of ignition
    ign_edge = (started_ts is not None) != all(onroad_conditions.values())
    if (sm.frame % round(SERVICE_LIST['pandaStates'].frequency * DT_HW) != 0) and not ign_edge:
      timer.report_if_slow()
      continue

    msg = messaging.new_message('deviceState', valid=True)
    # one snapshot: the temperatures and whether they are a real reading must come from the same moment
    temps, have_temps = thermal_reads.snapshot("temps", {})
    if not have_temps and not no_temps_logged:
      cloudlog.event("hardwared no thermal reading yet: offroad, fan 100 % until it arrives", error=True)
      no_temps_logged = True
    elif have_temps and no_temps_logged and not first_temps_logged:
      cloudlog.event("hardwared first thermal reading", wait_s=round(time.monotonic() - loop_start, 1))
      first_temps_logged = True
    thermal_age.update(thermal_reads.age_s("temps"))
    thermal_reads.log_stale_zones()  # names the silent zone(s); the others keep publishing fresh temperatures
    msg.deviceState = temps
    msg.deviceState.deviceType = device_type
    timer.mark("thermal")

    try:
      last_hw_state = hw_queue.get_nowait()
    except queue.Empty:
      pass
    timer.mark("hw_queue")

    # stale device reads keep their last real value (logged once by ReadStaleness)
    dev_ages = {k: dev.age_s(k) for k in dev_reads}
    dev_age.update(dev_ages)
    memory_usage = dev.get("memory")
    cpu_usage = dev.get("cpu", [])

    msg.deviceState.freeSpacePercent = dev.get("free_space")
    msg.deviceState.memoryUsagePercent = int(round(memory_usage))
    msg.deviceState.gpuUsagePercent = int(round(dev.get("gpu", 0.)))
    online_cpu_usage = [int(round(n)) for n in cpu_usage]
    offline_cpu_usage = [0., ] * (len(msg.deviceState.cpuTempC) - len(online_cpu_usage))
    msg.deviceState.cpuUsagePercent = online_cpu_usage + offline_cpu_usage

    msg.deviceState.networkType = last_hw_state.network_type
    msg.deviceState.networkMetered = last_hw_state.network_metered
    msg.deviceState.networkStrength = last_hw_state.network_strength
    msg.deviceState.networkStats = last_hw_state.network_stats
    if last_hw_state.network_info is not None:
      msg.deviceState.networkInfo = last_hw_state.network_info

    msg.deviceState.modemTempC = last_hw_state.modem_temps

    msg.deviceState.screenBrightnessPercent = dev.get("screen_brightness", 0)
    timer.mark("device_reads")

    set_usb_state(msg.deviceState, last_hw_state.usb_state)
    chestnut.update(started_ts is None, last_hw_state.usb_state)
    chestnut_state = sm["chestnutState"]
    chestnut_valid = sm.alive["chestnutState"] and sm.valid["chestnutState"]
    chestnut_status.update(started_ts is None or not onroad_conditions["ignition"], branch, last_hw_state.usb_state, chestnut.failed,
                           params.get_bool("ChestnutLoading"), params.get("ChestnutActive"),
                           chestnut_state if chestnut_valid else None, set_offroad_alert_if_changed)
    timer.mark("usb_chestnut")
    # this subset is only used for offroad
    temp_sources = [
      msg.deviceState.memoryTempC,
      max(msg.deviceState.cpuTempC, default=0.),
      max(msg.deviceState.gpuTempC, default=0.),
    ]
    # Before the first real thermal reading there are no temperatures: don't feed the filters (they would seed at 0 C
    # and lag the real reading by ~10 s), so they seed from the first real reading like stock.
    offroad_comp_temp = offroad_temp_filter.update(max(temp_sources)) if have_temps else offroad_temp_filter.x

    # this drives the thermal status while onroad
    temp_sources.append(max(msg.deviceState.pmicTempC, default=0.))
    all_comp_temp = all_temp_filter.update(max(temp_sources)) if have_temps else all_temp_filter.x
    msg.deviceState.maxTempC = all_comp_temp

    fan_percent = fan_controller.update(all_comp_temp, onroad_conditions["ignition"])
    fan_rpm = peripheralState.fanSpeedRpm if sm.alive['peripheralState'] else None
    fan_match_was_detected = fan_rpm_match.detected
    msg.deviceState.fanSpeedPercentDesired = fan_rpm_match.update(fan_percent, fan_rpm)
    if fan_rpm_match.detected and not fan_match_was_detected:
      cloudlog.event("hardwared high-speed fan: matching stock 3X fan RPM", rpm=fan_rpm, percent=fan_percent)
    if thermal_age.stale or not have_temps:
      # no fresh temperatures: assume the worst for cooling
      msg.deviceState.fanSpeedPercentDesired = 100

    is_offroad_for_5_min = (started_ts is None) and ((not started_seen) or (off_ts is None) or (time.monotonic() - off_ts > 60 * 5))
    if not have_temps:
      # no temperatures yet: never an engageable band (also blocks going onroad)
      thermal_status = max(thermal_status, ThermalStatus.overheated)
    elif is_offroad_for_5_min and offroad_comp_temp > OFFROAD_DANGER_TEMP:
      # if device is offroad and already hot without the extra onroad load,
      # we want to cool down first before increasing load
      thermal_status = ThermalStatus.critical
    else:
      current_band = THERMAL_BANDS[thermal_status]
      band_idx = list(THERMAL_BANDS.keys()).index(thermal_status)
      if current_band.min_temp is not None and all_comp_temp < current_band.min_temp:
        thermal_status = list(THERMAL_BANDS.keys())[band_idx - 1]
      elif current_band.max_temp is not None and all_comp_temp > current_band.max_temp:
        thermal_status = list(THERMAL_BANDS.keys())[band_idx + 1]
    # stale temperatures: the bands above ran on the held readings; fail hot if they were already warm or stale too long
    # (or, with the strict policy, as soon as they are stale)
    thermal_status = fail_hot_thermal_status(thermal_status, thermal_age.stale, thermal_age.stale_s, all_comp_temp,
                                             THERMAL_BANDS[ThermalStatus.overheated].min_temp, ThermalStatus.ok, ThermalStatus.overheated,
                                             strict=strict_stale)
    timer.mark("thermal_status")

    # **** starting logic ****

    startup_conditions["up_to_date"] = params.get("Offroad_ConnectivityNeeded") is None or params.get_bool("DisableUpdates") or params.get_bool("SnoozeUpdate")
    startup_conditions["no_excessive_actuation"] = params.get("Offroad_ExcessiveActuation") is None
    startup_conditions["not_uninstalling"] = not params.get_bool("DoUninstall")
    startup_conditions["accepted_terms"] = params.get("HasAcceptedTerms") == terms_version

    # with 2% left, we killall, otherwise the phone will take a long time to boot
    startup_conditions["free_space"] = msg.deviceState.freeSpacePercent > 2
    # free space / memory stale > 60 s after their first read: no NEW onroad entry; never forces offroad mid-drive
    startup_conditions["device_reads_fresh"] = entry_gate.update(dev_ages, onroad=started_ts is not None)
    startup_conditions["completed_training"] = params.get("CompletedTrainingVersion") == training_version
    startup_conditions["not_driver_view"] = not params.get_bool("IsDriverViewEnabled")

    # must be at an engageable thermal band to go onroad
    startup_conditions["device_temp_engageable"] = thermal_status < ThermalStatus.overheated

    startup_conditions["not_flashing_chestnut"] = not chestnut.flashing

    # Jetlink: the setting read at most once a second (jetlink_adapter.link_on_cached). With it off, none of the Jetlink hooks run
    jetlink_on = jetlink_adapter.link_on_cached()
    startup_conditions["not_powering_off"] = not (jetlink_on and shutdown_since is not None)
    try:
      reason = jetlink_adapter.hooks().reason() if jetlink_on else None   # why the link the user turned on cannot run
      if jetlink_on and reason is None:
        from openpilot.jetlink_offline import index_notice
        reason = index_notice(jetlink_on)   # Jetlink on, model list never fetched: clears once index.json is there
      set_offroad_alert_if_changed("Offroad_JetlinkUnavailable", reason is not None, extra_text=reason)
    except Exception:
      pass   # a libparams_c.so built before this key existed, or Jetlink failing, must never stop deviceState

    # never go onroad without at least one real thermal reading
    startup_conditions["thermal_read"] = have_temps

    # ensure device is fully booted
    startup_conditions["device_booted"] = startup_conditions.get("device_booted", False) or dev.get("booted", False)

    # if the temperature enters the danger zone, go offroad to cool down
    onroad_conditions["device_temp_good"] = thermal_status < ThermalStatus.critical
    show_alert = (not onroad_conditions["device_temp_good"] or not startup_conditions["device_temp_engageable"]) and onroad_conditions["ignition"]
    set_offroad_alert_if_changed("Offroad_TemperatureTooHigh", show_alert,
                                 extra_text=temperature_alert_text(show_alert, have_temps, offroad_comp_temp))

    if show_alert:
      msg.deviceState.fanSpeedPercentDesired = 100
    timer.mark("startup_conditions")

    # *** registration check ***
    if not PC:
      # we enforce this for our software, but you are welcome
      # to make a different decision in your software
      startup_conditions["registered_device"] = PC or (params.get("DongleId") != UNREGISTERED_DONGLE_ID)

    # Power save, before the onroad decision: the CPU step is written inline here, so going onroad below always sees the
    # big cluster online. The amplifier step is only posted to the power save thread and never waits on its I2C bus.
    should_pwrsave = not onroad_conditions["ignition"] and msg.deviceState.screenBrightnessPercent < 1e-3
    should_cpu_pwrsave = should_cpu_power_save(should_pwrsave, thermal_status)
    if should_cpu_pwrsave != cpu_pwrsave or (count == 0) or cpu_pwrsave is None:
      try:
        HARDWARE.set_cpu_power_save(should_cpu_pwrsave)
        cpu_pwrsave = should_cpu_pwrsave
      except Exception:
        cloudlog.exception("hardwared CPU power save step failed")
        cpu_pwrsave = None              # unknown core state: tried again next loop, and no onroad until it works
    if should_pwrsave != pwrsave or (count == 0):
      power_save.request(should_pwrsave)
    pwrsave = should_pwrsave
    timer.mark("power_save")

    # Handle offroad/onroad transition
    should_start = all(onroad_conditions.values())
    if started_ts is None:
      should_start = should_start and all(startup_conditions.values())
    # never onroad (or stay onroad) while the big cluster is offline or in an unknown state
    should_start = should_start and cpu_pwrsave is False

    if should_start != should_start_prev or (count == 0):
      writer.post("IsEngaged", lambda: params.put_bool("IsEngaged", False, block=True))
      engaged_prev = False

    if sm.updated['selfdriveState']:
      engaged = sm['selfdriveState'].enabled
      if engaged != engaged_prev:
        writer.post("IsEngaged", lambda v=engaged: params.put_bool("IsEngaged", v, block=True))
        engaged_prev = engaged

      try:
        with open('/dev/kmsg', 'w') as kmsg:
          kmsg.write(f"<3>[hardware] engaged: {engaged}\n")
      except Exception:
        pass

    timer.mark("engaged")

    if should_start:
      off_ts = None
      if started_ts is None:
        started_ts = time.monotonic()
        started_seen = True
        if startup_blocked_ts is not None:
          cloudlog.event("Startup after block", block_duration=(time.monotonic() - startup_blocked_ts),
                         startup_conditions=startup_conditions, onroad_conditions=onroad_conditions,
                         startup_conditions_prev=startup_conditions_prev, error=True)
      startup_blocked_ts = None
    else:
      if onroad_conditions["ignition"] and (startup_conditions != startup_conditions_prev):
        cloudlog.event("Startup blocked", startup_conditions=startup_conditions, onroad_conditions=onroad_conditions, error=True)
        startup_conditions_prev = startup_conditions.copy()
        startup_blocked_ts = time.monotonic()

      started_ts = None
      if off_ts is None:
        off_ts = time.monotonic()
    timer.mark("power_save_transition")

    # Offroad power monitoring
    voltage = None if peripheralState.pandaType == log.PandaState.PandaType.unknown else peripheralState.voltage
    power_raw, power_read = power.snapshot("power_draw")
    power_age = power.age_s("power_draw")
    power_w = power_draw_value(power_raw, power_read, power_age)
    power_monitor.calculate(voltage, onroad_conditions["ignition"], current_power=power_w)
    msg.deviceState.offroadPowerUsageUwh = power_monitor.get_power_used()
    msg.deviceState.carBatteryCapacityUwh = max(0, power_monitor.get_car_battery_capacity())
    # NaN when the power monitor can't be read (or its last reading is older than POWER_FRESH_S): unknown, never 0 W
    msg.deviceState.powerDrawW = float("nan") if power_w is None else power_w
    msg.deviceState.somPowerDrawW = dev.get("som_power_draw", 0.)

    # Speaker amplifier setup not done (the power save worker tracks it): a failed setup leaves it silent. Level 1 from 120 s,
    # 2 from 300 s, 0 as soon as the setup succeeds. Only a clock comparison here, never the I2C bus.
    amp_level = power_save.fault_level()
    msg.deviceState.audioAmpFault = amp_level >= 1
    msg.deviceState.audioAmpFaultEscalated = amp_level >= 2
    set_amp_offroad_alert(amp_level)

    # Check if we need to shut down
    should_shutdown = power_monitor.should_shutdown(onroad_conditions["ignition"], in_car, off_ts, started_seen)
    if not should_shutdown:
      shutdown_since = None
    elif shutdown_since is None:
      shutdown_since = time.monotonic()
    capped = shutdown_since is not None and time.monotonic() - shutdown_since > JETLINK_SHUTDOWN_CAP_S
    # Jetlink powers off an attached computer that is always on, with the comma and never on a reboot. Only asked while the
    # link is on (with it off this is the stock test), and it says yes on any failure, so it can never keep the comma on
    if (jetlink_adapter.hooks().shutdown_step(should_shutdown, f"offroad since {off_ts}") if jetlink_on else should_shutdown) or (capped and jetlink_on):
      cloudlog.warning(f"shutting device down, offroad since {off_ts}")
      params.put_bool("DoShutdown", True, block=True)

    msg.deviceState.started = started_ts is not None
    msg.deviceState.startedMonoTime = int(1e9*(started_ts or 0))

    last_ping = params.get("LastAthenaPingTime")
    if last_ping is not None:
      msg.deviceState.lastAthenaPingTime = last_ping

    msg.deviceState.thermalStatus = thermal_status
    timer.mark("power_monitor")
    pm.send("deviceState", msg)
    timer.mark("send")

    # report to server once every 10 minutes, or every 1s when thermally blocked
    rising_edge_started = should_start and not should_start_prev
    status_packet_interval = 1. if show_alert else 600.
    if rising_edge_started or (count % int(status_packet_interval / DT_HW)) == 0:
      dat = {
        'count': count,
        'pandaStates': [strip_deprecated_keys(p.to_dict()) for p in pandaStates],
        'peripheralState': strip_deprecated_keys(peripheralState.to_dict()),
        'location': (strip_deprecated_keys(sm["gpsLocationExternal"].to_dict()) if sm.alive["gpsLocationExternal"] else None),
        'deviceState': strip_deprecated_keys(msg.to_dict())
      }
      cloudlog.event("STATUS_PACKET", **dat)

      # save last one before going onroad
      if rising_edge_started:
        writer.post("LastOffroadStatusPacket", lambda d=dat: params.put("LastOffroadStatusPacket", d, block=True))

    # only on a change: every write is an fsync on Params' helper thread, and it holds the Params lock while it runs
    network_metered = bool(msg.deviceState.networkMetered)
    if network_metered != network_metered_prev:
      params.put_bool("NetworkMetered", network_metered)
      network_metered_prev = network_metered

    now_ts = time.monotonic()
    if off_ts:
      uptime_offroad += now_ts - max(last_uptime_ts, off_ts)
    elif started_ts:
      uptime_onroad += now_ts - max(last_uptime_ts, started_ts)
    last_uptime_ts = now_ts

    if (count % int(60. / DT_HW)) == 0:
      writer.post("UptimeOffroad", lambda v=uptime_offroad: params.put("UptimeOffroad", v, block=True))
      writer.post("UptimeOnroad", lambda v=uptime_onroad: params.put("UptimeOnroad", v, block=True))

    count += 1
    should_start_prev = should_start
    timer.mark("status_params")
    timer.report_if_slow()


def main():
  hw_queue = queue.Queue(maxsize=1)
  end_event = threading.Event()

  threads = [
    threading.Thread(target=hw_state_thread, args=(end_event, hw_queue)),
    threading.Thread(target=hardware_thread, args=(end_event, hw_queue)),
  ]

  if COMMA_HARDWARE:
    threads.append(threading.Thread(target=touch_thread, args=(end_event,)))
    threads.append(threading.Thread(target=chestnut_state_thread, args=(end_event,)))

  for t in threads:
    t.start()

  try:
    while True:
      time.sleep(1)
      if not all(t.is_alive() for t in threads):
        break
  finally:
    end_event.set()

  for t in threads:
    t.join()


if __name__ == "__main__":
  main()
