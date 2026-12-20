"""Boot-time check for a Wi-Fi device that never shows up (BogPilot 1.0).

After the AGNOS 19.9 -> 20.8 upgrade the device warm-reboots into the new slot. On some boots the
Qualcomm Wi-Fi firmware handshake never completes, so the driver never registers wlan0, NetworkManager
has no Wi-Fi device and WifiManager waits for one forever while the Wi-Fi settings screen just says
"Scanning Wi-Fi networks...". A full power cycle (unplug power for 10 seconds) brings Wi-Fi back.

WifiBootCheck watches WifiManager's wait for the Wi-Fi device:
- Normal boot: the device shows up well inside the grace window (a cold boot registers wlan0 about
  7 s after power-on), so nothing happens apart from one or two cheap stale-alert checks.
- Comma hardware only, no Wi-Fi device after GRACE_SECONDS: try one bounded
  `sudo -n systemctl restart wifi.service` per boot (only if sudo would not prompt and the device is
  offroad), then wait another grace window.
- Still no Wi-Fi device: set the Offroad_WifiHardwareMissing offroad alert, which tells the driver to
  fully power cycle the device. The Wi-Fi settings screen shows the same explanation.
- As soon as a Wi-Fi device shows up, the alert is cleared (and a stale alert from a UI restart is
  cleared on the next boot).

Nothing here blocks: it runs on WifiManager's own init thread, never touches driving, and every
Params / sudo / systemctl call is wrapped so a failure is logged and ignored.
"""
import os
import subprocess
import time
from collections.abc import Callable

from openpilot.common.swaglog import cloudlog

ALERT_KEY = "Offroad_WifiHardwareMissing"
GRACE_SECONDS = 30.0
RECOVERY_TIMEOUT_SECONDS = 20.0
# Lives on tmpfs, so it is gone after a reboot but survives a UI restart within the same boot.
RECOVERY_MARKER = "/dev/shm/bogpilot_wifi_boot_recovery_attempted"
WIFI_SERVICE = "wifi.service"

MISSING_MESSAGE = ("Wi-Fi hardware didn't initialize on this boot. This can happen after an AGNOS update. "
                   "Unplug the power for 10 seconds, then plug it back in for a full power cycle.")

# check states
DISABLED = "disabled"      # not comma hardware: never checks, never alerts
WAITING = "waiting"        # inside the first grace window
RECOVERING = "recovering"  # recovery restart done, inside the second grace window
MISSING = "missing"        # still no Wi-Fi device: alert raised
FOUND = "found"            # Wi-Fi device present


def is_comma_hardware() -> bool:
  try:
    from openpilot.common.hardware import COMMA_HARDWARE
    return bool(COMMA_HARDWARE)
  except Exception:
    return False


def _default_set_alert(show: bool) -> None:
  from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
  set_offroad_alert(ALERT_KEY, show)


def _default_alert_is_set() -> bool:
  from openpilot.common.params import Params
  return Params().get(ALERT_KEY) is not None


def _default_is_offroad() -> bool:
  from openpilot.common.params import Params
  return Params().get_bool("IsOffroad")


def restart_wifi_service(marker: str = RECOVERY_MARKER, timeout: float = RECOVERY_TIMEOUT_SECONDS) -> bool:
  """Restart wifi.service once per boot as root via passwordless sudo. Returns True if the restart ran."""
  try:
    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    os.close(fd)
  except FileExistsError:
    cloudlog.warning("Wi-Fi boot check: wifi.service restart already attempted this boot")
    return False
  except Exception:
    cloudlog.exception("Wi-Fi boot check: could not record the recovery attempt")
    return False

  try:
    # -n: never prompt for a password; if sudo is not allowed this fails right away
    probe = subprocess.run(["sudo", "-n", "systemctl", "show", "--property=LoadState", "--value", WIFI_SERVICE],
                           capture_output=True, text=True, timeout=timeout)
    if probe.returncode != 0 or probe.stdout.strip() != "loaded":
      cloudlog.warning(f"Wi-Fi boot check: cannot restart {WIFI_SERVICE} (sudo rc={probe.returncode}, "
                       f"LoadState={probe.stdout.strip()!r}); skipping recovery")
      return False
    cloudlog.warning(f"Wi-Fi boot check: no Wi-Fi device, restarting {WIFI_SERVICE} once")
    res = subprocess.run(["sudo", "-n", "systemctl", "restart", WIFI_SERVICE],
                         capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
      cloudlog.warning(f"Wi-Fi boot check: restart of {WIFI_SERVICE} failed rc={res.returncode}: {res.stderr.strip()[:200]}")
      return False
    return True
  except Exception:
    cloudlog.exception(f"Wi-Fi boot check: restart of {WIFI_SERVICE} failed")
    return False


class WifiBootCheck:
  def __init__(self, enabled: bool | None = None, clock: Callable[[], float] = time.monotonic,
               grace: float = GRACE_SECONDS, recover: Callable[[], bool] | None = None,
               set_alert: Callable[[bool], None] | None = None,
               alert_is_set: Callable[[], bool] | None = None,
               is_offroad: Callable[[], bool] | None = None):
    self._enabled = is_comma_hardware() if enabled is None else enabled
    self._clock = clock
    self._grace = grace
    self._recover = recover or restart_wifi_service
    self._set_alert = set_alert or _default_set_alert
    self._alert_is_set = alert_is_set or _default_alert_is_set
    self._is_offroad = is_offroad or _default_is_offroad
    self._start = clock()
    self._recovery_done_at: float | None = None
    self._alert_shown = False
    self._stale_checked = False
    self.state = WAITING if self._enabled else DISABLED

  @property
  def missing(self) -> bool:
    """True while the Wi-Fi device is known to be missing on this boot (drives the settings message)."""
    return self.state == MISSING

  def on_missing(self) -> None:
    """Called about once a second while NetworkManager reports no Wi-Fi device."""
    if not self._enabled or self.state in (MISSING, FOUND):
      return
    now = self._clock()
    try:
      if self.state == WAITING:
        if now - self._start < self._grace:
          return
        if self._try_recovery():
          self._recovery_done_at = self._clock()
          self.state = RECOVERING
          return
        self._raise_alert()
      elif self.state == RECOVERING:
        if self._recovery_done_at is not None and now - self._recovery_done_at < self._grace:
          return
        self._raise_alert()
    except Exception:
      cloudlog.exception("Wi-Fi boot check failed")

  def on_found(self) -> None:
    """Called when NetworkManager reports a Wi-Fi device."""
    if not self._enabled:
      return
    was_missing = self.state == MISSING
    self.state = FOUND
    if was_missing or self._alert_shown or not self._stale_checked:
      self._stale_checked = True
      self._clear_alert()

  def _try_recovery(self) -> bool:
    try:
      if not self._is_offroad():
        cloudlog.warning("Wi-Fi boot check: device is onroad, not restarting wifi.service")
        return False
    except Exception:
      cloudlog.exception("Wi-Fi boot check: could not read offroad state, not restarting wifi.service")
      return False
    try:
      return bool(self._recover())
    except Exception:
      cloudlog.exception("Wi-Fi boot check: recovery attempt failed")
      return False

  def _raise_alert(self) -> None:
    self.state = MISSING
    cloudlog.error("Wi-Fi boot check: Wi-Fi hardware did not initialize on this boot; a full power cycle is needed")
    try:
      self._set_alert(True)
      self._alert_shown = True
    except Exception:
      cloudlog.exception("Wi-Fi boot check: could not set the offroad alert")

  def _clear_alert(self) -> None:
    try:
      if self._alert_shown or self._alert_is_set():
        self._set_alert(False)
        cloudlog.warning("Wi-Fi boot check: Wi-Fi device detected, cleared the missing Wi-Fi alert")
      self._alert_shown = False
    except Exception:
      cloudlog.exception("Wi-Fi boot check: could not clear the offroad alert")
