"""CameraView keeps showing the last good frame and recovers when a frame's fd goes stale (EBADF), for example after
camerad restarts while the UI stays up. Covers the comma 3X and comma 4 camera views and the EGL helper."""
import errno
import importlib
from types import SimpleNamespace

import pytest

from openpilot.system.ui.lib import egl

MODULES = ["openpilot.selfdrive.ui.onroad.cameraview", "openpilot.selfdrive.ui.mici.onroad.cameraview"]


class FakeClient:
  created: list = []
  connect_ok = True

  def __init__(self, name, stream_type, conflate=False):
    self.name, self.stream_type = name, stream_type
    self.connected = False
    self.num_buffers = 0
    FakeClient.created.append(self)

  def connect(self, block):
    if FakeClient.connect_ok:
      self.connected, self.num_buffers = True, 5
    return self.connected

  def is_connected(self):
    return self.connected

  def available_streams(self, name, block=False):
    return ["road"]

  def recv(self, timeout_ms=0):
    return None


class Rig:
  """A CameraView on the EGL path with everything that touches GL or EGL replaced by recorders."""

  def __init__(self, mod, monkeypatch):
    self.mod = mod
    self.now = 100.0
    self.created, self.destroyed, self.drawn, self.fail = [], [], [], {}
    FakeClient.created, FakeClient.connect_ok = [], True

    monkeypatch.setattr(mod, "COMMA_HARDWARE", True)
    monkeypatch.setattr(mod, "VisionIpcClient", FakeClient)
    monkeypatch.setattr(mod, "create_egl_image", self._create)
    monkeypatch.setattr(mod, "destroy_egl_image", self.destroyed.append)
    monkeypatch.setattr(mod, "bind_egl_image_to_texture", lambda tex, image: self.drawn.append(image))
    for name in ("begin_shader_mode", "end_shader_mode", "draw_texture_pro"):
      monkeypatch.setattr(mod.rl, name, lambda *a, **k: None)
    monkeypatch.setattr(mod.rl, "get_time", lambda: self.now)

    class View(mod.CameraView):
      def __del__(self):  # built without __init__, there is no GL state to close
        pass

    v = View.__new__(View)
    v._name, v._stream_type = "camerad", mod.VisionStreamType.VISION_STREAM_NARROW_ROAD
    v.client = FakeClient("camerad", v._stream_type)
    v.client.connected, v.client.num_buffers = True, 5
    v.available_streams = []
    v._target_client, v._target_stream_type, v._switching = None, None, False
    v._texture_needs_update = True
    v.last_connection_attempt = 0.0
    v.frame = None
    v.shader = SimpleNamespace(id=0)
    v.texture_y = v.texture_uv = None
    v.egl_images = {}
    v.egl_texture = SimpleNamespace(id=1, width=0, height=0)
    v._last_egl_image, v._last_egl_orphaned = None, False
    v._last_stale_reconnect = -mod.STALE_FRAME_RECONNECT_INTERVAL
    v._update_texture_color_filtering = lambda: None
    self.view = v

  def _create(self, width, height, stride, fd, uv_offset):
    if self.fail.get(fd) == "stale":
      raise self.mod.StaleFrameFd("Bad file descriptor")
    if self.fail.get(fd) == "none":
      return None
    image = egl.EGLImage(egl_image=object(), fd=fd)
    self.created.append(image)
    return image

  def render(self, idx, fd=None):
    self.view.frame = SimpleNamespace(idx=idx, width=1928, height=1208, stride=2048, uv_offset=0, fd=idx + 10 if fd is None else fd)
    self.view._render_egl(None, None)


@pytest.fixture(params=MODULES)
def rig(request, monkeypatch):
  return Rig(importlib.import_module(request.param), monkeypatch)


def test_normal_frames_create_each_image_once_and_draw_it(rig):
  rig.render(0), rig.render(0), rig.render(1), rig.render(0)
  assert len(rig.created) == 2
  assert rig.drawn == [rig.created[0], rig.created[0], rig.created[1], rig.created[0]]
  assert rig.view.egl_texture.width == 1928 and rig.view.egl_texture.height == 1208
  assert rig.destroyed == [] and len(FakeClient.created) == 1


def test_stale_fd_draws_last_good_image_instead_of_blank(rig):
  rig.render(0)
  rig.fail[11] = "stale"
  rig.render(1)
  assert len(rig.drawn) == 2 and rig.drawn[1] is rig.created[0]


def test_stale_fd_with_no_good_image_yet_draws_nothing_and_does_not_crash(rig):
  rig.fail[10] = "stale"
  rig.render(0)
  assert rig.drawn == []
  assert len(FakeClient.created) == 2   # still reconnects


def test_stale_fd_flushes_cached_images_but_keeps_the_one_on_screen(rig):
  rig.render(0), rig.render(1), rig.render(2)
  img0, img1, img2 = rig.created
  rig.fail[13] = "stale"
  rig.render(3)
  assert rig.view.egl_images == {}
  assert rig.destroyed == [img0, img1]          # img2 was on screen: kept for the hold
  assert rig.view._last_egl_image is img2 and rig.view._last_egl_orphaned
  assert rig.drawn[-1] is img2


def test_stale_fd_reconnects_with_a_fresh_client_and_keeps_the_frame_up(rig):
  rig.render(0)
  old = rig.view.client
  rig.fail[11] = "stale"
  rig.render(1)
  assert len(FakeClient.created) == 2 and rig.view.client is FakeClient.created[1] and rig.view.client is not old
  assert rig.view.client.is_connected() and rig.view.available_streams == ["road"]
  assert rig.view.frame is not None


def test_held_image_is_destroyed_once_a_new_good_frame_draws(rig):
  rig.render(0)
  rig.fail[11] = "stale"
  rig.render(1)
  held = rig.created[0]
  assert held not in rig.destroyed
  rig.render(2)                       # new buffer ring, new good fd
  new = rig.created[1]
  assert rig.drawn[-1] is new and rig.destroyed == [held]
  assert rig.view._last_egl_image is new and not rig.view._last_egl_orphaned
  rig.render(2)
  assert rig.destroyed == [held]


def test_reconnects_are_rate_limited_while_fds_stay_bad(rig):
  rig.render(0)
  rig.fail.update({11: "stale", 12: "stale", 13: "stale"})
  rig.render(1), rig.render(2)
  assert len(FakeClient.created) == 2
  rig.now += rig.mod.STALE_FRAME_RECONNECT_INTERVAL + 0.01
  rig.render(3)
  assert len(FakeClient.created) == 3
  assert all(image is rig.created[0] for image in rig.drawn)   # never blank in between


def test_reconnect_to_a_camerad_that_is_down_falls_back_to_the_normal_retry(rig):
  rig.render(0)
  FakeClient.connect_ok = False
  rig.fail[11] = "stale"
  rig.render(1)
  assert not rig.view.client.is_connected()
  assert rig.view.last_connection_attempt == rig.now      # normal 0.2 s throttle applies from here
  rig.now += rig.mod.CONNECTION_RETRY_INTERVAL + 0.01
  FakeClient.connect_ok = True
  assert rig.view._ensure_connection()                     # next attempt connects and flushes everything
  assert rig.view.client.is_connected()
  assert rig.view.egl_images == {} and rig.view._last_egl_image is None


def test_other_import_failure_holds_last_image_without_reconnecting(rig):
  rig.render(0)
  rig.fail[11] = "none"
  rig.render(1)
  assert rig.drawn[-1] is rig.created[0]
  assert len(FakeClient.created) == 1 and rig.destroyed == [] and 1 not in rig.view.egl_images


def test_stream_reconnect_flushes_every_image_including_the_held_one(rig):
  rig.render(0), rig.render(1)
  rig.fail[12] = "stale"
  rig.render(2)                                   # held image now outside the cache
  rig.view.client.connected = False
  rig.now += 1.0
  assert rig.view._ensure_connection()
  assert sorted(map(id, rig.destroyed)) == sorted(map(id, rig.created))
  assert rig.view.egl_images == {} and rig.view._last_egl_image is None


def test_switching_streams_flushes_and_keeps_working(rig):
  rig.render(0), rig.render(1)
  rig.view.switch_stream(rig.mod.VisionStreamType.VISION_STREAM_WIDE_ROAD)
  target = rig.view._target_client
  target.connected, target.num_buffers = True, 5
  target.recv = lambda timeout_ms=0: SimpleNamespace(idx=0, width=1928, height=1208, stride=2048, uv_offset=0, fd=50)
  rig.view._handle_switch()
  assert rig.view.client is target and rig.view.stream_type == rig.mod.VisionStreamType.VISION_STREAM_WIDE_ROAD
  assert sorted(map(id, rig.destroyed)) == sorted(map(id, rig.created))
  rig.render(0, fd=60)
  assert len(rig.created) == 3 and rig.drawn[-1] is rig.created[2]


def test_close_destroys_every_image_exactly_once(rig):
  rig.render(0), rig.render(1), rig.render(2)
  rig.fail[13] = "stale"
  rig.render(3)
  rig.view._clear_textures()
  assert sorted(map(id, rig.destroyed)) == sorted(map(id, rig.created)) and len(rig.destroyed) == 3


def test_create_egl_image_raises_stale_on_ebadf(monkeypatch):
  monkeypatch.setattr(egl._egl, "initialized", True)
  def bad_dup(fd):
    raise OSError(errno.EBADF, "Bad file descriptor")
  monkeypatch.setattr(egl.os, "dup", bad_dup)
  with pytest.raises(egl.StaleFrameFd):
    egl.create_egl_image(1928, 1208, 2048, 7, 0)


def test_create_egl_image_other_dup_errors_still_return_none(monkeypatch):
  monkeypatch.setattr(egl._egl, "initialized", True)
  def full_dup(fd):
    raise OSError(errno.EMFILE, "Too many open files")
  monkeypatch.setattr(egl.os, "dup", full_dup)
  assert egl.create_egl_image(1928, 1208, 2048, 7, 0) is None
