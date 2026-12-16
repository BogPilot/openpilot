"""CameraView keeps showing the last good picture while its live buffer is gone (connection lost, camerad restarted
while the UI stayed up) and reconnects a live connection whose frames stopped, at most once per second. Covers the
comma 3X and comma four camera views (the comma four one is a subclass of the comma 3X one)."""
import importlib

import numpy as np
import pytest

MODULES = ["openpilot.selfdrive.ui.onroad.cameraview", "openpilot.selfdrive.ui.mici.onroad.cameraview"]


class FakeBuf:
  def __init__(self, value, width=8, height=4):
    self.width, self.height, self.stride, self.uv_offset = width, height, width, width * height
    self.data = np.full(width * height * 3 // 2, value, dtype=np.uint8)


class FakeClient:
  def __init__(self, name, stream_type, conflate=False):
    self.connected, self.num_buffers, self.queue, self.connects = False, 0, [], 0

  def connect(self, block):
    self.connects += 1
    self.connected, self.num_buffers = True, 4
    return True

  def is_connected(self):
    return self.connected

  def available_streams(self, name, block=False):
    return []

  def recv(self, timeout_ms=0):
    return self.queue.pop(0) if self.queue else None


class Rig:
  def __init__(self, modname, monkeypatch):
    base = importlib.import_module(MODULES[0])
    mod = importlib.import_module(modname)
    self.now, self.drawn, self.placeholders = 100.0, [], 0
    monkeypatch.setattr(base, "VisionIpcClient", FakeClient)
    monkeypatch.setattr(base.ui_state, "add_offroad_transition_callback", lambda cb: None)
    monkeypatch.setattr(base.rl, "get_time", lambda: self.now)
    monkeypatch.setattr(base.rl.cpu, "target_raylib", lambda: None)
    monkeypatch.setattr(base.rl.cpu, "nv12", lambda data, *a: self.drawn.append((int(np.asarray(data)[0]), a[-1])))
    if hasattr(mod, "frame_color"):
      monkeypatch.setattr(mod.CameraView, "_frame_color", lambda self: base.FRAME_COLOR)
    self.base = base
    self.view = mod.CameraView("camerad", base.VisionStreamType.VISION_STREAM_NARROW_ROAD)
    self.view._set_placeholder_color(base.rl.Color(0, 0, 0, 255))
    monkeypatch.setattr(self.view, "_draw_placeholder", lambda rect: setattr(self, "placeholders", self.placeholders + 1))
    self.rect = base.rl.Rectangle(0, 0, 80, 40)

  def frame(self, value, dt=0.05):
    self.view.client.queue.append(FakeBuf(value))
    self.tick(dt)

  def tick(self, dt=0.05):
    self.now += dt
    self.view.render(self.rect)


@pytest.mark.parametrize("modname", MODULES)
def test_connection_lost_keeps_the_last_picture_until_a_new_frame(modname, monkeypatch):
  r = Rig(modname, monkeypatch)
  r.frame(7)
  assert r.drawn[-1] == (7, True)
  r.view.client.connected = False          # camerad gone: the live buffer is dropped
  r.tick()
  assert r.view.frame is None and r.drawn[-1][0] == 7 and r.placeholders == 0
  r.frame(9, dt=0.25)                      # reconnected (retry is throttled to 0.2 s) and a new frame arrives
  assert r.drawn[-1][0] == 9


@pytest.mark.parametrize("modname", MODULES)
def test_stale_live_connection_reconnects_at_most_once_per_second(modname, monkeypatch):
  r = Rig(modname, monkeypatch)
  r.frame(5)
  connects = r.view.client.connects
  for _ in range(50):                      # 2.5 s with no frame on a connection that still says connected
    r.tick()
  assert r.view.client.connects - connects == 2       # after 1.0 s and 2.0 s, never every frame
  assert r.drawn[-1][0] == 5 and r.placeholders == 0   # the held picture stays on screen meanwhile


@pytest.mark.parametrize("modname", MODULES)
def test_new_drive_and_stream_switch_drop_the_held_picture(modname, monkeypatch):
  r = Rig(modname, monkeypatch)
  r.frame(3)
  r.view._offroad_transition()
  r.view.client.connected = False
  r.tick()
  assert r.placeholders == 1                # no picture from the previous drive
  r.frame(4, dt=0.25)
  r.view.switch_stream(r.base.VisionStreamType.VISION_STREAM_WIDE_ROAD)
  r.view._target_client.queue.append(FakeBuf(6))
  r.tick()
  assert r.drawn[-1][0] == 6 and r.view._held.data is None
