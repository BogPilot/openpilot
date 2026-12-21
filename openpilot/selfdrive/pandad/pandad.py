#!/usr/bin/env python3
# simple pandad wrapper that updates the panda first
import os
import signal
import subprocess
import time

# comma 3: the internal panda is the F4 "dos" built from panda_tici (hw type 6 only)
from panda_tici.python import Panda, PandaDFU, PandaFirmwareMismatch, PandaRefused
try:
  from panda.python import Panda as ExternalPanda
  from panda.python.constants import FW_PATH
except Exception:
  ExternalPanda = Panda
  FW_PATH = ""
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.hardware import HARDWARE
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.pandad import usb_access


def record_panda_firmware(text: str) -> None:
  """Write what pandad found to the file-backed Pre-AP param the Vehicle screen shows. Never raises (a read-only /data must not stop pandad)."""
  try:
    from opendbc.car.tesla_ap1.preap import params as preap_params
    preap_params.set_str(preap_params.PreApParamKeys.PANDA_FIRMWARE, text)
  except Exception:
    cloudlog.exception("pandad.record_panda_firmware_failed")


def panda_firmware_text(version, bootstub: bool = False, up_to_date: bool = True) -> str:
  """The firmware version as shown to the driver: the version string, plus a note when the panda is not running the shipped app."""
  text = version.decode("utf-8", "replace") if isinstance(version, (bytes, bytearray)) else str(version)
  text = text.strip() or "unknown"
  if bootstub:
    return text + " (bootloader only)"
  if not up_to_date:
    return text + " (out of date)"
  return text


# Cold start. Upstream gives the panda 1 s to enumerate after the reset and otherwise goes straight to a DFU recover
# and a full reflash, then resets and tries again. A cold-powered panda can need longer than 1 s, so a cold start
# could loop through needless reflashes for tens of seconds before ./pandad ran (and the car stayed offroad).
# Here: the panda is polled (every 0.1 s, Panda.wait_for_panda) for up to COLD_START_WAIT_S on the first look and
# RETRY_WAIT_S on later ones, with a backoff between attempts. Only a panda that is found in its bootstub, on other
# firmware, or that cannot be read (old firmware, SPI protocol mismatch) is reflashed. A panda that is not found at
# all is only recovered through DFU after MISSING_BEFORE_RECOVER attempts in a row, so a dead or wedged panda is
# still recovered as upstream does; one that does not enter DFU either has no power yet and is waited for instead.
# The "Connecting to panda..." offroad alert is shown once the panda has not answered within ALERT_AFTER_S, and
# cleared as soon as it is ready.
COLD_START_WAIT_S = 10.0
RETRY_WAIT_S = 3.0
# Measured on 82 boots of one AP1 car, 67 on 0.9.7 and 15 on 0.11.2 (wrapper start to ./pandad start, so the reset and
# firmware check are included): p50 0.72 s, p90 2.98 s, then nothing between 3.02 s and 7.51 s; the 8 longer ones (p95
# 26.7 s, p99 82.0 s, max 87.7 s) are the slow cold power-ups. On 0.11.2, 12 of the 15 boots started in 0.78 s or less
# and the other 3 were slow cold power-ups (27 s to 88 s). At 2.0 s the alert showed on 16 of 82 boots, 8 of them normal
# starts, all on 0.9.7. 6.0 s is twice the slowest normal start and still below the quickest slow one.
ALERT_AFTER_S = 6.0
RETRY_BACKOFF_S = (0.5, 1.0, 2.0, 4.0)
MISSING_BEFORE_RECOVER = 3
# A missing panda that does not enter DFU either has no power yet (a cold start before the car's 12 V reaches it): there is
# nothing to flash, so pandad keeps polling for it as a missing panda and tries DFU again only after NO_POWER_DFU_RETRY_S
# more without it. A panda that answers but is in its bootstub, on other firmware or unreadable is still reflashed at once.
NO_POWER_DFU_RETRY_S = 60.0
CONNECTING_ALERT = "Offroad_ConnectingPanda"

READY, MISSING, BOOTSTUB, OUT_OF_DATE, UNREADABLE = "ready", "missing", "bootstub", "out_of_date", "unreadable"
NEEDS_FLASH = (BOOTSTUB, OUT_OF_DATE, UNREADABLE)
# comma 3: a panda that answered but is not the internal F4 hw type 6 is never flashed, recovered or used
REFUSED = "refused"
# comma 3: the panda is on the USB bus but this process cannot open its device node (permission denied). Not a missing
# panda: it is never counted towards the DFU recovery, and never reflashed; pandad waits and checks again.
NO_ACCESS = "no_access"
# hw type the panda reported when it last answered (None until it has); handed to the DFU recovery check
last_hw_type = None


def log_step(step: str, t_step: float, t_start: float, **kw) -> None:
  """Per-step timing (ms) for the cold start, in the swaglog."""
  now = time.monotonic()
  cloudlog.event("pandad.timing", step=step, step_ms=round((now - t_step) * 1000), total_ms=round((now - t_start) * 1000), **kw)


def show_connecting_alert(show: bool) -> None:
  """Never raises: the alert is a hint for the driver, it must not stop pandad."""
  try:
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
    set_offroad_alert(CONNECTING_ALERT, show)
  except Exception:
    cloudlog.exception("pandad.connecting_alert_failed")


def wait_for_panda(wait_s: float, alert_after_s: float | None = None, on_slow=None) -> bool:
  """Poll for the panda for up to wait_s. on_slow() runs once if it has not answered within alert_after_s."""
  t0 = time.monotonic()
  first = wait_s if alert_after_s is None or on_slow is None else min(alert_after_s, wait_s)
  if Panda.wait_for_panda(None, timeout=first):
    return True
  if on_slow is not None:
    on_slow()
  remaining = wait_s - (time.monotonic() - t0)
  return remaining > 0 and bool(Panda.wait_for_panda(None, timeout=remaining))


def internal_panda_serial() -> str | None:
  """The serial of the internal comma 3 panda (F4 hw type 6), or None when it does not answer."""
  try:
    if hasattr(Panda, "spi_list"):
      serials = Panda.spi_list()
      return serials[0] if serials else None
    for s in Panda.list():
      try:
        with Panda(s, cli=False):
          return s
      except PandaFirmwareMismatch:
        return s
      except PandaRefused:
        continue
      except Exception:
        continue
    return None
  except Exception:
    return None


def external_panda_serials() -> list[str]:
  """Serials of USB pandas that are not the internal comma 3 panda. Empty on any error."""
  try:
    internal = internal_panda_serial()
    serials = Panda.usb_list() if hasattr(Panda, "usb_list") else Panda.list()
    return [s for s in serials if s != internal]
  except Exception:
    return []


def find_internal_panda(timeout: float) -> str | None:
  """The serial pandad checks and flashes. Only the internal comma 3 panda is ever checked or flashed by this path:
  an external panda must never be picked by 'the first panda'. None means no external panda is attached either."""
  serial = internal_panda_serial()
  if serial is not None:
    return serial
  if not external_panda_serials():
    return None
  t_start = time.monotonic()
  while serial is None and (time.monotonic() - t_start) < timeout:
    time.sleep(0.1)
    serial = internal_panda_serial()
  if serial is None:
    raise RuntimeError("internal panda not found, only an external panda is attached")
  return serial


def external_panda_report() -> list[str]:
  """One line per external panda: its type and whether it runs the shipped firmware. Read only, nothing is flashed or changed."""
  lines = []
  for s in external_panda_serials():
    try:
      with ExternalPanda(s, cli=False) as p:
        state = "bootloader only" if p.bootstub else ("up to date" if p.up_to_date() else "out of date, not used")
        lines.append(f"{s}: {p.get_type()} {state}")
    except Exception:
      lines.append(f"{s}: could not be read")
  return lines


def wait_for_internal_panda(wait_s: float, alert_after_s: float | None = None, on_slow=None) -> tuple[bool, str | None]:
  """wait_for_panda, but with an external USB panda attached only the internal comma 3 panda counts as found.
  Returns (found, serial). serial None means no external panda is attached, so the first panda is the internal one."""
  serial = internal_panda_serial()
  if serial is not None:
    return True, serial
  if not external_panda_serials():
    return wait_for_panda(wait_s, alert_after_s, on_slow), None
  t0 = time.monotonic()
  slow_called = False
  while time.monotonic() - t0 < wait_s:
    if on_slow is not None and not slow_called and alert_after_s is not None and time.monotonic() - t0 >= alert_after_s:
      on_slow()
      slow_called = True
    time.sleep(0.1)
    serial = internal_panda_serial()
    if serial is not None:
      return True, serial
  return False, None


def usb_check():
  """The panda USB access probe (usb_access.check). Never raises: the probe is a diagnosis, it must not stop pandad."""
  try:
    return usb_access.check(cloudlog)
  except Exception:
    cloudlog.exception("pandad.usb_access_check_failed")
    return None


def usb_wait():
  """usb_access.wait_for_access: wait, bounded, for a panda USB node that is on the bus but not usable yet. Never raises."""
  try:
    return usb_access.wait_for_access(cloudlog)
  except Exception:
    cloudlog.exception("pandad.usb_access_wait_failed")
    return None


def panda_state(wait_s: float = 1.0, alert_after_s: float | None = None, on_slow=None) -> str:
  """READY, MISSING, NO_ACCESS, BOOTSTUB, OUT_OF_DATE, UNREADABLE or REFUSED (records what it found for the Vehicle
  screen)."""
  global last_hw_type
  try:
    found, serial = wait_for_internal_panda(wait_s, alert_after_s, on_slow)
    if not found:
      access = usb_check()
      if access is not None and access.state in usb_access.WAITING_STATES:
        # Newer AGNOS (no udevadm, so no launch-time rule): the panda is on the bus but its node is not usable yet, and
        # the scan above cannot list a panda it cannot open. Wait, bounded, for the node, then look for the panda again.
        # On AGNOS 12.8 and 18.4 the node is usable at once, so this never runs. A timeout falls through to the same
        # NO_ACCESS or MISSING result as before.
        waited = usb_wait()
        if waited is not None and waited.state == usb_access.OK:
          found, serial = wait_for_internal_panda(RETRY_WAIT_S)
        if not found:
          access = usb_check()
    if not found:
      if access is not None and access.state == usb_access.PERMISSION_DENIED:
        cloudlog.error("panda found on USB but permission denied on its device node")
        record_panda_firmware("No USB access (permission denied)")
        return NO_ACCESS
      cloudlog.warning("no panda found")
      record_panda_firmware("Not found")
      return MISSING
    with (Panda(serial, cli=False) if serial is not None else Panda(cli=False)) as p:
      last_hw_type = getattr(p, "hw_type", None)
      record_panda_firmware(panda_firmware_text(p.get_version(), bootstub=bool(p.bootstub), up_to_date=bool(p.bootstub) or p.up_to_date()))
      if p.bootstub:
        cloudlog.warning(f"panda stuck in bootstub, version {p.get_version()}")
        return BOOTSTUB
      if not p.up_to_date():
        cloudlog.warning(f"panda firmware out of date, version {p.get_version()}")
        return OUT_OF_DATE
      return READY
  except PandaFirmwareMismatch as e:
    # the comma 3 internal panda on firmware with other packet versions: reflash it with the panda_tici image
    last_hw_type = e.hw_type
    cloudlog.warning(f"panda firmware does not match: {e}")
    record_panda_firmware("Other firmware (out of date)")
    return OUT_OF_DATE
  except PandaRefused as e:
    last_hw_type = e.hw_type
    cloudlog.error(f"pandad: refusing this panda: {e}")
    record_panda_firmware("Unsupported panda")
    return REFUSED
  except Exception:
    # e.g. SPI protocol mismatch with old firmware
    cloudlog.exception("pandad.panda_check_failed")
    return UNREADABLE


def panda_ready(wait_s: float = 1.0) -> bool:
  """Is the panda up and running the firmware we ship?"""
  return panda_state(wait_s) == READY


def next_action(state: str, missing_in_a_row: int, dfu_hold: bool = False) -> str:
  """What the loop does with a panda_state result: run ./pandad, reflash, or wait and retry.
  dfu_hold: a missing panda did not enter DFU less than NO_POWER_DFU_RETRY_S ago (no power yet), so keep waiting."""
  if state == READY:
    return "run"
  if state == REFUSED:
    return "refuse"
  if state == NO_ACCESS:
    return "retry"
  if state in NEEDS_FLASH:
    return "flash"
  return "flash" if missing_in_a_row >= MISSING_BEFORE_RECOVER and not dfu_hold else "retry"


class PandaNotPowered(AssertionError):
  """The panda did not enter DFU: nothing answers, so there is nothing to flash yet."""


def backoff_s(attempt: int) -> float:
  return RETRY_BACKOFF_S[min(max(attempt, 0), len(RETRY_BACKOFF_S) - 1)]


class C3FlashRefused(RuntimeError):
  """The comma 3 internal panda (F4) must not be flashed or recovered by this tree."""


def require_c3_flasher() -> None:
  """comma 3: the internal panda is an F4 built from panda_tici. Never flash or recover it unless the panda_tici
  python flasher is present and its self check passes; otherwise log and raise before any reset, DFU or write."""
  try:
    from panda_tici.python import flasher_problems
    problems = list(flasher_problems())
  except Exception as e:
    problems = [f"panda_tici python flasher unavailable: {type(e).__name__}: {e}"]
  if problems:
    cloudlog.error(f"pandad: refusing to flash the comma 3 panda: {'; '.join(problems)}")
    raise C3FlashRefused("; ".join(problems))


def flash_panda() -> None:
  """Reflash bootstub + app from the ST bootloader. Works from any state the panda can be in."""
  require_c3_flasher()
  cloudlog.warning("flashing panda")
  HARDWARE.recover_internal_panda()
  if not Panda.wait_for_dfu(None, timeout=5):
    raise PandaNotPowered("panda didn't enter DFU")
  with PandaDFU(None) as dfu:
    dfu.recover(hw_type_seen=last_hw_type)

  assert Panda.wait_for_panda(None, timeout=5), "panda didn't boot into bootstub"
  serial = find_internal_panda(timeout=5)
  with Panda(serial, cli=False) as p:
    p.flash()
  cloudlog.warning("done flashing panda")


# ---- Second panda (AP2 and AP2.5 powertrain bus) ----
# A second panda is used by ./pandad only when it runs the firmware this tree ships. A black panda (STM32F4) is the
# usual one on AP2 cars; external H7 pandas (red panda and the like) are accepted too and follow the same rule.
# An external second panda is flashed automatically ONLY when it has a development (-DEBUG) bootstub, the only kind that
# accepts BogPilot's debug-signed app. That is decided read-only first (second_panda_status: a bootstub reporting
# -DEBUG, or a running -DEBUG app, which that panda's bootstub must have accepted at boot), and checked again from the
# bootstub itself right before writing. Every one of these is also needed: the ignition known off, the app file for its
# MCU present (panda.bin.signed for F4, panda_h7.bin.signed for H7), and a try left (SECOND_PANDA_FLASH_TRIES per
# pandad.py start, shared by all external pandas). Only the app is written, through the panda's own
# bootstub (sector 0 is never erased); the bootstub is never erased or replaced and DFU recovery is never used.
# A panda with a retail (release) or unconfirmed bootstub is never flashed: it is logged, shown as an offroad alert
# saying it needs a development bootloader, and the car keeps its own cruise control, as does any panda not used.
SECOND_PANDA_AUTO_FLASH = True
SECOND_PANDA_FLASH_TRIES = 1            # per pandad.py start
SECOND_PANDA_ALERT = "Offroad_SecondPandaFirmware"

SP_READY, SP_OUT_OF_DATE, SP_BOOTSTUB, SP_NO_FIRMWARE, SP_UNSUPPORTED, SP_UNREADABLE = (
  "ready", "out_of_date", "bootstub", "no_firmware_file", "unsupported", "unreadable")
SP_NEEDS_DEV_BOOTSTUB = "needs_development_bootstub"
SP_FLASH_FAILED = "flash_failed"
BS_DEVELOPMENT, BS_RELEASE, BS_UNKNOWN = "development", "release", "unknown"

SECOND_PANDA_REASONS = {
  SP_OUT_OF_DATE: "its firmware does not match this BogPilot version",
  SP_BOOTSTUB: "it is in its bootloader with no working firmware",
  SP_NO_FIRMWARE: "this BogPilot version has no firmware file for it",
  SP_UNSUPPORTED: "this panda type is not supported as a second panda",
  SP_UNREADABLE: "it could not be read",
  SP_NEEDS_DEV_BOOTSTUB: ("its firmware does not match and it needs a development bootloader to be updated "
                          "automatically (a retail panda's release bootloader is never replaced)"),
  SP_FLASH_FAILED: "updating its firmware failed",
}

_second_alert_shown = False


def is_development_bootstub(version: str) -> bool:
  """comma's panda SConscript (and ours) ends every build's version with -DEBUG or -RELEASE. Only a -DEBUG bootstub accepts
  the debug-signed app BogPilot builds; anything else (a release bootstub or an old, unknown format) is treated as release."""
  return isinstance(version, str) and version.strip().endswith("-DEBUG")


def bootstub_kind(version: str, in_bootstub: bool) -> str:
  """Read only. In the bootstub the version is the bootstub's own. A running -DEBUG app is debug-signed, and the
  bootstub only starts an app whose signature it accepts, so that bootstub is a development one. A running -RELEASE or
  unknown app says nothing for sure about the bootstub; it is treated as not development (most are retail pandas)."""
  if is_development_bootstub(version):
    return BS_DEVELOPMENT
  if in_bootstub or (isinstance(version, str) and version.strip().endswith("-RELEASE")):
    return BS_RELEASE
  return BS_UNKNOWN


def show_second_panda_alert(show: bool, reason: str = "") -> None:
  """Never raises. The alert is only removed again if this process showed it."""
  global _second_alert_shown
  if not show and not _second_alert_shown:
    return
  try:
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
    set_offroad_alert(SECOND_PANDA_ALERT, show, extra_text=reason if show else None)
    _second_alert_shown = show
  except Exception:
    cloudlog.exception("pandad.second_panda_alert_failed")


def internal_ignition_on() -> bool | None:
  """Ignition as the internal panda sees it (line or CAN). None when it cannot be read."""
  try:
    serial = internal_panda_serial()
    if serial is None:
      return None
    with Panda(serial, cli=False) as p:
      h = p.health()
      return bool(h["ignition_line"] or h["ignition_can"])
  except Exception:
    return None


def second_panda_status(serial: str) -> dict:
  """Read only: type, firmware state and version of one external panda."""
  st = {"serial": serial, "hw_type": "", "version": "", "state": SP_UNREADABLE, "black_panda": False,
        "flashable": False, "bootstub_kind": BS_UNKNOWN}
  try:
    with ExternalPanda(serial, cli=False) as p:
      hw_type = p.get_type()
      st["hw_type"] = hw_type.hex() if isinstance(hw_type, (bytes, bytearray)) else str(hw_type)
      st["black_panda"] = hw_type == ExternalPanda.HW_TYPE_BLACK
      st["version"] = str(p.get_version())
      st["bootstub_kind"] = bootstub_kind(st["version"], bool(p.bootstub))
      # an external black panda (F4) or an external H7 panda; the app file is picked by MCU in ExternalPanda.flash
      st["flashable"] = hw_type in ExternalPanda.SUPPORTED_DEVICES and hw_type not in ExternalPanda.INTERNAL_DEVICES
      if hw_type not in ExternalPanda.SUPPORTED_DEVICES or hw_type in ExternalPanda.INTERNAL_DEVICES:
        st["state"] = SP_UNSUPPORTED
      elif not os.path.isfile(os.path.join(FW_PATH, p.get_mcu_type().config.app_fn)):
        st["state"] = SP_NO_FIRMWARE
      elif p.bootstub:
        st["state"] = SP_BOOTSTUB
      elif not p.up_to_date():
        st["state"] = SP_OUT_OF_DATE
      else:
        st["state"] = SP_READY
      if st["flashable"] and st["state"] in (SP_OUT_OF_DATE, SP_BOOTSTUB) and st["bootstub_kind"] != BS_DEVELOPMENT:
        st["state"] = SP_NEEDS_DEV_BOOTSTUB
  except Exception:
    cloudlog.exception("pandad.second_panda_read_failed")
  return st


def second_panda_action(st: dict, auto_flash: bool, tries_left: int, ignition_on: bool | None) -> str:
  """'use', 'flash' or 'alert'. Flashing needs every one of: the switch on, a supported external panda (black or H7), a
  development bootstub (read only, see bootstub_kind), a firmware file, tries left and the ignition known to be off."""
  if st["state"] == SP_READY:
    return "use"
  if (st["state"] in (SP_OUT_OF_DATE, SP_BOOTSTUB) and st.get("flashable") and st.get("bootstub_kind") == BS_DEVELOPMENT
      and auto_flash and tries_left > 0 and ignition_on is False):
    return "flash"
  return "alert"


def flash_second_panda(serial: str) -> bool:
  """Write the shipped app for this panda's MCU (F4 black panda or external H7) through its own bootstub. Never erases
  sector 0 and never uses DFU. Returns False without writing anything if the bootstub is not a development bootstub."""
  cloudlog.warning(f"second panda {serial}: flashing second panda app")
  with ExternalPanda(serial, cli=False) as p:
    hw_type = p.get_type()
    assert hw_type in ExternalPanda.SUPPORTED_DEVICES and hw_type not in ExternalPanda.INTERNAL_DEVICES and not p.is_internal(),       "only an external second panda is flashed here"
    if not p.bootstub:
      p.reset(enter_bootstub=True)
    bootstub_version = str(p.get_version())
    if not is_development_bootstub(bootstub_version):
      cloudlog.error(f"second panda {serial}: bootstub {bootstub_version!r} is not a development bootstub, it would refuse "
                     "BogPilot's debug-signed app; not flashing (replacing a bootstub is never done here)")
      p.reset()
      return False
    p.flash()
  cloudlog.warning(f"second panda {serial}: done flashing")
  return True


def check_second_pandas(tries_left: int = 0, auto_flash: bool | None = None) -> tuple[list[dict], int]:
  """Check every external panda before ./pandad starts. Returns (statuses, flash tries left). With no external panda
  nothing is opened and nothing changes, exactly as before."""
  if auto_flash is None:
    auto_flash = SECOND_PANDA_AUTO_FLASH
  serials = external_panda_serials()
  if not serials:
    show_second_panda_alert(False)
    return [], tries_left

  ignition_on = internal_ignition_on() if auto_flash else None
  statuses = []
  for s in serials:
    st = second_panda_status(s)
    action = second_panda_action(st, auto_flash, tries_left, ignition_on)
    if action == "flash":
      tries_left -= 1
      wrote = None
      try:
        wrote = flash_second_panda(s)
      except Exception:
        cloudlog.exception("pandad.second_panda_flash_failed")
      st = second_panda_status(s)
      action = "use" if st["state"] == SP_READY else "alert"
      if action == "alert" and st["state"] in (SP_OUT_OF_DATE, SP_BOOTSTUB, SP_UNREADABLE):
        st["state"] = SP_NEEDS_DEV_BOOTSTUB if wrote is False else SP_FLASH_FAILED
    st["action"] = action
    cloudlog.event("pandad.second_panda", serial=s, hw_type=st["hw_type"], version=st["version"], state=st["state"],
                   action=action, auto_flash=auto_flash)
    if action != "use":
      cloudlog.error(f"second panda {s} not used: {SECOND_PANDA_REASONS.get(st['state'], st['state'])} "
                     f"(type {st['hw_type'] or 'unknown'}, version {st['version'] or 'unknown'}); the car keeps its own cruise control")
    statuses.append(st)

  unused = [st for st in statuses if st["action"] != "use"]
  if unused:
    show_second_panda_alert(True, SECOND_PANDA_REASONS.get(unused[0]["state"], unused[0]["state"]))
  else:
    show_second_panda_alert(False)
  return statuses, tries_left


def main() -> None:
  # signal pandad to close the relay and exit
  def signal_handler(signum, frame):
    cloudlog.info(f"Caught signal {signum}, exiting")
    nonlocal do_exit
    do_exit = True
    if process is not None:
      process.send_signal(signal.SIGINT)

  process = None
  do_exit = False
  signal.signal(signal.SIGINT, signal_handler)

  # comma 3: log who pandad runs as and whether it can open the panda's USB node, once at startup
  usb_check()

  # check health for lost heartbeat (internal comma 3 panda only; ignore external pandas)
  try:
    for s in Panda.list():
      try:
        with Panda(s) as p:
          health = p.health()
          if p.is_internal() and health["heartbeat_lost"]:
            Params().put_bool("PandaHeartbeatLost", True, block=True)
            cloudlog.event("heartbeat lost", deviceState=health)
      except PandaRefused:
        continue
  except Exception:
    cloudlog.exception("pandad.uncaught_exception")

  count = 0
  missing = 0
  failures = 0
  second_flash_tries = SECOND_PANDA_FLASH_TRIES
  no_dfu_at = None
  alert_shown = False
  t_start = time.monotonic()

  def set_alert(show: bool) -> None:
    nonlocal alert_shown
    if show != alert_shown:
      show_connecting_alert(show)
      alert_shown = show

  def sleep_unless_exit(seconds: float) -> None:
    end = time.monotonic() + seconds
    while not do_exit and time.monotonic() < end:
      time.sleep(min(0.1, max(0.0, end - time.monotonic())))

  while not do_exit:
    try:
      cloudlog.event("pandad.flash_and_connect", count=count)
      first = count == 0
      count += 1

      t = time.monotonic()
      HARDWARE.reset_internal_panda()
      log_step("reset", t, t_start, count=count)

      t = time.monotonic()
      state = panda_state(COLD_START_WAIT_S if first else RETRY_WAIT_S, ALERT_AFTER_S, lambda: set_alert(True))
      missing = missing + 1 if state == MISSING else 0
      if state != MISSING:
        no_dfu_at = None
      dfu_hold = no_dfu_at is not None and time.monotonic() - no_dfu_at < NO_POWER_DFU_RETRY_S
      action = next_action(state, missing, dfu_hold)
      log_step("wait_for_panda", t, t_start, count=count, state=state, action=action)

      if action == "refuse":
        set_alert(True)
        sleep_unless_exit(backoff_s(len(RETRY_BACKOFF_S)))
        continue
      if action == "retry":
        set_alert(True)
        sleep_unless_exit(backoff_s(len(RETRY_BACKOFF_S)) if state == NO_ACCESS else backoff_s(missing - 1))
        continue
      if action == "flash":
        set_alert(True)
        t = time.monotonic()
        try:
          flash_panda()
        except PandaNotPowered:
          if state != MISSING:
            raise
          no_dfu_at = time.monotonic()
          cloudlog.warning("panda not found and not in DFU: waiting for it to power up")
          log_step("no_power", t, t_start, count=count)
          sleep_unless_exit(backoff_s(missing - 1))
          continue
        missing = 0
        log_step("flash", t, t_start, count=count)
        assert panda_ready(RETRY_WAIT_S), "panda not ready after flashing"

      set_alert(False)
      failures = 0
      _, second_flash_tries = check_second_pandas(second_flash_tries)
      for line in external_panda_report():
        cloudlog.event("pandad.external_panda", panda=line)
      log_step("ready", t_start, t_start, count=count)

      # run real pandad
      os.environ['MANAGER_DAEMON'] = 'pandad'
      process = subprocess.Popen(["./pandad"], cwd=os.path.join(BASEDIR, "openpilot/selfdrive/pandad"))
      process.wait()
      t_start = time.monotonic()
    except Exception:
      cloudlog.exception("pandad.uncaught_exception")
      set_alert(True)
      sleep_unless_exit(backoff_s(failures))
      failures += 1

  set_alert(False)


if __name__ == "__main__":
  main()
