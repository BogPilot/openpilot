"""Jetlink (MIT, see jetlink/LICENSE; the vendored package is jetlink/) over BogPilot's openpilot.

Jetlink lets the comma run openpilot's large driving model on an attached computer over USB. It stays off, and costs
nothing but this module's import, until the JetlinkLink setting is turned on. When Jetlink fails in any way, every hook
answers as if the link were off, so Jetlink can never take manager, modeld, selfdrived, hardwared or the UI down.

manager imports this module to build its process list and runs it as the gadget daemon (jetlinkd), so the top level
imports the standard library only. The adapter class is defined lazily because jetlink/ may be missing or too old.
"""
import dataclasses
import functools
import os
import sys
import time

API = 4              # the jetlink.openpilot API this adapter is written to (Jetlink 0.10.0 and later)
DAEMON = 'jetlinkd'   # manager's name for the gadget daemon
PROVISION = 'jetlink.openpilot.provision'  # Jetlink's provisioning run, started as python -m
FETCH = 'jetlink.openpilot.fetch'  # Jetlink's fetch run (the comma's own download of the pick), started as python -m
CAMERA_CONNECT_S = 5.0  # the early warp's camera clients: how long a join waits for camerad
# Frames after a swap to the big model that a held frame does not count against it (Jetlink's own value is 3). The swap's
# first frame restarts the phone's history and costs a warm iPhone 50 to 63 ms, which leaves modeld a frame behind the
# camera; the next few frames then go back to back with no idle gap for the phone, and one or two of frames 4 to 6 come
# back just past the 46 ms hold. Those catch-up holds drop no camera frames, but Jetlink's proving rule counts a single
# one as the phone being behind and hands back before the driver can engage. 10 forgives the catch-up (about 8 frames in
# the logs) and still leaves frames 11 to 20 to prove the phone keeps up, inside the 1 s in which engaging is refused.
SWAP_CATCH_UP_FRAMES = 10


def _adapter_class():
  from jetlink.openpilot.stock import Stock

  class Adapter(Stock):
    """Stock openpilot's paths, plus BogPilot's four additions:

    - KEYS.big_model is JetlinkBigModel, the BogPilot menu's Jetlink model page (layouts/settings/bogpilot), so the
      comma's pick is the one Jetlink runs; unset, the attached computer's pick (or Jetlink's default) runs, and a newer
      pick made on the computer is written back here by Jetlink.
    - the comma-side download (the fallback when the computer is offline) is Jetlink's own, with Cancel / Resume and its
      state shown (jetlink_download), in the provisioning run and in Jetlink's fetch run alike. Jetlink's own fetch record (KEYS.fetch, JetlinkFetch) is not kept: JetlinkDownload already shows the
      download, and the prebuilt params library has no JetlinkFetch key. Without the key Jetlink writes no record.
    - the early warp (camera_clients): on by default on this test branch, off with the JetlinkEarlyWarp Developer toggle.
      Jetlink asks for the cameras only on a join, which needs the link on, and runs the warp only while the big model
      drives, so it costs nothing with the link off.
    - the settling after a swap (model_face, modeld only): SWAP_CATCH_UP_FRAMES instead of Jetlink's 3, so a phone that
      keeps up is not handed back for the catch-up holds that follow the swap's slow first frame."""

    KEYS = dataclasses.replace(Stock.KEYS, big_model='JetlinkBigModel', fetch=None)

    def model_face(self):
      # modeld alone asks for it, once, when the join is set up and before any big-model frame
      settle_swap_catch_up()
      return super().model_face()

    def camera_clients(self):
      if self.get('JetlinkEarlyWarp') is False:
        return None
      from msgq.visionipc import VisionIpcClient
      from openpilot.cereal.visionipc import VisionStreamType
      streams = VisionIpcClient.available_streams('camerad', block=False)
      if not streams:
        return None
      kinds = [k for k in (VisionStreamType.VISION_STREAM_NARROW_ROAD, VisionStreamType.VISION_STREAM_WIDE_ROAD) if k in streams]
      clients = [VisionIpcClient('camerad', k, True) for k in kinds]
      end = time.monotonic() + CAMERA_CONNECT_S
      for client in clients:
        while not client.connect(False):
          if time.monotonic() > end:
            return None
          time.sleep(0.05)
      return (clients[0], clients[-1]) if clients else None


    def in_control(self) -> bool:
      """Jetlink's is-openpilot-in-control check, reading carState and carControl from modeld's own SubMaster.
      Only selfdriveState gets a reader of its own, so Jetlink adds no carState reader. Same answer as Stock.in_control():
      True (in control, no swap) when any of the services is late or invalid or anything fails; never raises."""
      try:
        modeld_sm = _modeld_sm
        if modeld_sm is None or not all(s in modeld_sm.services for s in ('carState', 'carControl')):
          return True
        if self._sm is None:
          if time.monotonic() < self._sm_after:
            return True
          self._sm_after = time.monotonic() + 5.0
          from openpilot.cereal import messaging
          self._sm = messaging.SubMaster(['selfdriveState'])
        self._sm.update(0)
        shared = ('carState', 'carControl')
        fresh = all(modeld_sm.alive[s] and modeld_sm.valid[s] for s in shared) and \
          self._sm.all_alive(['selfdriveState']) and self._sm.all_valid(['selfdriveState'])
        engaged = any(getattr(modeld_sm['carControl'], f) for f in ('enabled', 'latActive', 'longActive')) or \
          any(getattr(self._sm['selfdriveState'], f) for f in ('enabled', 'active'))
        result = not fresh or engaged
      except Exception as e:
        if self._in_control_error != (text := f"{type(e).__name__}: {e}"):
          self._in_control_error = text
          try:
            self.log.error("jetlink: in_control() failed: %s", text)
          except Exception:
            pass
        return True
      self._in_control_error = None
      return bool(result)

  return Adapter


# modeld's SubMaster (shared with Jetlink below)
_modeld_sm = None


def set_modeld_sm(sm) -> None:
  """modeld hands over its SubMaster, which already reads carState and carControl, so Jetlink's in_control() check reads
  those from it instead of opening a second carState reader."""
  global _modeld_sm
  _modeld_sm = sm

def settle_swap_catch_up() -> bool:
  """Raise Jetlink's settling frames after a swap to SWAP_CATCH_UP_FRAMES, in this process. Only ever raises it, and only
  to below its proving frames, so the proving rule still runs on the rest of them. Never raises; False if not applied."""
  try:
    from jetlink.openpilot import model_state
    if model_state.SETTLING_FRAMES < SWAP_CATCH_UP_FRAMES < model_state.PROVING_FRAMES:
      model_state.SETTLING_FRAMES = SWAP_CATCH_UP_FRAMES
    return model_state.SETTLING_FRAMES >= SWAP_CATCH_UP_FRAMES
  except Exception:
    return False


def adapter():
  made = _adapter_class()()
  run = _download_run()
  if run is not None:
    # the comma-side download's Cancel / Resume and state (jetlink_download), only in the two runs that download: the provisioning run and,
    # since Jetlink 0.11.0, the fetch run, which the gadget daemon starts parked or driving
    from openpilot import jetlink_download
    jetlink_download.install(fetch_run=run == FETCH)
  return made


def _download_run() -> str | None:
  """PROVISION or FETCH when this process is that Jetlink run, else None."""
  spec = getattr(sys.modules.get('__main__'), '__spec__', None)
  name = getattr(spec, 'name', None)
  return name if name in (PROVISION, FETCH) else None


def _provisioning() -> bool:
  return _download_run() == PROVISION


def owner_config():
  return _adapter_class().owner_config()


def main():
  _adapter_class().main()


def link_on() -> bool:
  """The Jetlink setting, read as a file, so it works with no jetlink at all."""
  prefix = os.environ.get('OPENPILOT_PREFIX', '')
  root = os.environ.get('PARAMS_ROOT') or ('/data/params' if os.path.isfile('/AGNOS') else
                                           os.path.expanduser(f'~/.comma{prefix}/params'))
  try:
    with open(os.path.join(root, os.environ.get('OPENPILOT_PREFIX', 'd'), 'JetlinkLink')) as f:
      return f.read().strip() not in ('', '0')
  except OSError:
    return False


_LINK_TTL_S = 1.0
_link_seen = (-1e9, False)


def link_on_cached() -> bool:
  """link_on(), read at most once a second per process. manager asks on every loop for the daemon's should_run, and
  hardwared and selfdrived ask on their loops: this keeps the link-off cost at one small file read a second."""
  global _link_seen
  now = time.monotonic()
  if now - _link_seen[0] >= _LINK_TTL_S:
    _link_seen = (now, link_on())
  return _link_seen[1]


def _cloudlog():
  from openpilot.common.swaglog import cloudlog
  return cloudlog


class _NoJetlink:
  """The hooks with no usable jetlink checkout: the link off on every one."""
  def __init__(self, why): self._why = why
  def should_run(self, started, params, CP): return False
  def status(self): return None
  def reason(self): return self._why if link_on() else None
  def prepare(self, chestnut): return False
  def attach(self, model, small, cam_w, cam_h): return model
  def handed_over(self, model): return False
  def state(self, model): return 'none'
  def shutdown_step(self, should_shutdown, reason=''): return should_shutdown
  def runtime(self): return None
  def swap_events(self, tick_s): return None


@functools.cache
def hooks():
  """What every hook line calls, one per process. Never raises."""
  try:
    from jetlink.openpilot.hooks import Hooks
    return Hooks(API, adapter, link_on=link_on_cached, log=_cloudlog)
  except Exception as e:
    try:
      from jetlink.openpilot.hooks import Off
    except Exception:
      return _NoJetlink(f"jetlink is missing: {e}")
    return Off(str(e), link_on=link_on_cached)


def should_run(started, params, CP) -> bool:
  return hooks().should_run(started, params, CP)
