from __future__ import annotations
"""Jetlink without the model index: what the driver is told when the comma has never fetched Jetlink's model list.

The comma keeps its copy of Jetlink's model index (index.json under the model folder, /data/media/0/models/jetlink on the
device). It is fetched from the internet, so a comma that turned Jetlink on and never had internet has none. These helpers
say when that is so, for three driver-facing notices, all only while the Jetlink setting (JetlinkLink) is on:

- the join's progress record (JetlinkProgress) gets the code index_missing, so the Developer panel's Jetlink status says
  to connect to Wi-Fi once instead of "waiting for jetlink" (jetlink/openpilot/link.py);
- hardwared's offroad alert says the same while parked, and goes away once the index is there (index_notice);
- selfdrived shows one short, silent onroad banner per drive once a host is on the USB port (IndexMissingBanner).

Standard library only, and with the link off nothing here reads anything else.
"""
import os

CODE = 'index_missing'
TEXT = "Jetlink needs Wi-Fi once"
DETAIL = "Connect to Wi-Fi once to fetch the model list; driving on the small model"
STATUS = "Connect to Wi-Fi once to fetch model list"
OFFROAD = "connect to Wi-Fi once to fetch the model list"
BANNER_SECONDS = 6.0
CHECK_PERIOD_S = 2.0   # how often the index file and the USB port are looked at, not every 100 Hz frame


def link_on() -> bool:
  from openpilot import jetlink_adapter
  return jetlink_adapter.link_on_cached()


def index_path() -> str:
  """The comma's copy of Jetlink's model index, where Jetlink keeps it (stock.model_root() / 'jetlink' / 'index.json')."""
  try:
    from openpilot.common.hardware.hw import Paths
    if hasattr(Paths, 'model_root'):
      root = str(Paths.model_root())
    elif os.path.isfile('/AGNOS'):
      root = '/data/media/0/models'
    else:
      root = os.path.join(str(Paths.comma_home()), 'media', '0', 'models')
  except Exception:
    root = '/data/media/0/models'
  return os.path.join(root, 'jetlink', 'index.json')


def index_missing(path: str | None = None) -> bool:
  return not os.path.isfile(path or index_path())


def offline() -> bool:
  """No default route out of the comma. A machine without a route table (not Linux) is not called offline."""
  try:
    from jetlink.comma import network
    return network.route_kind() == network.NONE
  except Exception:
    return False


def host_on_usb() -> bool:
  """A host (the phone or computer) has enumerated and configured the comma's USB gadget."""
  try:
    from jetlink.comma import gadget
    return bool(gadget.host_attached())
  except Exception:
    return False


def index_notice(jetlink_on: bool, path: str | None = None) -> str | None:
  """hardwared's offroad text while Jetlink is on and the index is missing, else None. Never raises."""
  if not jetlink_on:
    return None
  try:
    return OFFROAD if index_missing(path) else None
  except Exception:
    return None


class IndexMissingBanner:
  """One onroad banner per drive: shown once, for BANNER_SECONDS, when Jetlink is on, a host is on the USB port, the
  index is missing and the comma has no internet. A new drive (started rising) arms it again."""

  def __init__(self, path: str | None = None, link=link_on, host=host_on_usb, offline=offline, clock=None):
    import time
    self.path = path
    self._link, self._host, self._offline = link, host, offline
    self._clock = clock or time.monotonic
    self._started = False
    self._shown = False
    self._until = 0.0
    self._checked = -1e9
    self._condition = False

  def update(self, started: bool) -> bool:
    """True while the banner should be on screen. Never raises."""
    try:
      return self._update(bool(started))
    except Exception:
      return False

  def _update(self, started: bool) -> bool:
    if started and not self._started:
      self._shown = False
      self._until = 0.0
      self._checked = -1e9
    self._started = started
    if not started:
      return False
    now = self._clock()
    if self._shown:
      return now < self._until and bool(self._link())
    if now - self._checked < CHECK_PERIOD_S:
      return False
    self._checked = now
    if not self._link():
      return False   # a link turned off never shows it, and nothing else is looked at
    if index_missing(self.path) and bool(self._host()) and bool(self._offline()):
      self._shown = True
      self._until = now + BANNER_SECONDS
      return True
    return False


def banner_alert(event_api=None):
  """The banner as an AlertManager entry: small, low priority, silent, no schema change."""
  if event_api is None:
    from openpilot.selfdrive.selfdrived import events as event_api
  a = event_api.Alert(TEXT, DETAIL, event_api.AlertStatus.normal, event_api.AlertSize.mid,
                      event_api.Priority.LOW, event_api.VisualAlert.none, event_api.AudibleAlert.none, BANNER_SECONDS)
  a.alert_type = "bogpilotJetlinkIndexMissing/permanent"
  a.event_type = event_api.ET.PERMANENT
  return a


def dispatch_banner(banner: IndexMissingBanner, am, frame: int, started: bool, event_api=None) -> None:
  """Add the banner to selfdrived's AlertManager while it is due. Never raises."""
  try:
    if banner.update(started):
      am.add_many(frame, [banner_alert(event_api)])
  except Exception:
    pass
