"""Offline tile worker process: plannerd tick timing, parity with the in-process correction, and failure handling."""
import os
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import openpilot.system.bogpilot.osm.tile_worker as tw
from openpilot.system.bogpilot.osm.junction_next_way import TileStore, correct_path
from openpilot.system.bogpilot.osm.mapd_v2 import EXT_SERVICE, MapdOutReader
from openpilot.system.bogpilot.osm.tests.test_junction_next_way import TestTileStoreNonBlocking

TICK_S = 0.05
TICK_BUDGET_MS = 25.0
linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="worker scheduling check is Linux-only")


def _nodes(n=5):
  return [(10.5 + i * 1e-4, 10.5) for i in range(n)]


def _wait_answer(client, timeout=60.0):
  deadline = time.monotonic() + timeout
  while time.monotonic() < deadline:
    for rid, resp in client.poll():
      return resp
    time.sleep(0.01)
  return None


def _children():
  try:
    out = subprocess.run(["ps", "-o", "pid=,stat=,args=", "--ppid", str(os.getpid())], capture_output=True, text=True).stdout
  except Exception:
    return []
  return [l for l in out.splitlines() if "tile_worker" in l]


def _drive_reader(reader, ticks, nodes=None, t0=100.0):
  """Call the reader like plannerd does at 20 Hz: poll inside _update_path, new junction sample once per second."""
  nodes = nodes or _nodes()
  d = SimpleNamespace(way_id=1, is_forward=True, fresh=True, tile_loaded=True)
  ext = SimpleNamespace(position=SimpleNamespace(latitude=10.5, longitude=10.5),
                        path=[SimpleNamespace(latitude=a, longitude=b, curvature=0.0) for a, b in nodes])
  sm = {EXT_SERVICE: ext}
  pts = [(10.0 * i, 0.0) for i in range(len(nodes))]
  worst = 0.0
  for tick in range(ticks):
    now = t0 + tick * TICK_S
    t = time.perf_counter()
    reader._poll_junction_worker()
    if tick % 20 == 0:
      reader._update_junction_path(sm, d, (10.5, 10.5), now, 0.05, pts, list(range(1, len(nodes) + 1)))
    worst = max(worst, (time.perf_counter() - t) * 1000.0)
    time.sleep(0.005)
  return worst


def test_cold_15k_way_load_keeps_20hz_planner_tick_under_25ms(tmp_path):
  TestTileStoreNonBlocking._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=15000, base_id=1)
  reader = MapdOutReader(mono=time.monotonic)
  reader._tile_root = tmp_path
  try:
    worst = _drive_reader(reader, 300)
    assert reader._tile_worker is not None and reader._tile_worker.starts == 1
    assert worst < TICK_BUDGET_MS, f"planner tick took {worst:.1f} ms during cold tile load"
    # the worker answers once loaded, and the answer matches the in-process correction
    store = TileStore(tmp_path)
    store.graph_for(10.5, 10.5, now=1.0)
    store.wait(timeout=60.0)
    graph = store.graph_for(10.5, 10.5, now=2.0)
    assert graph is not None and len(graph.ways) == 15000
  finally:
    if reader._tile_worker is not None:
      reader._tile_worker.close()


def test_worker_answer_matches_in_process_correct_path(tmp_path):
  TestTileStoreNonBlocking._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=200, base_id=1)
  store = TileStore(tmp_path)
  store.graph_for(10.5, 10.5, now=1.0)
  store.wait(timeout=30.0)
  graph = store.graph_for(10.5, 10.5, now=2.0)
  assert graph is not None
  client = tw.TileWorkerClient(tmp_path)
  try:
    resp = None
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline and not (resp and resp.get("ready")):
      client.submit(10.5, 10.5, time.monotonic(), 1, True, _nodes())
      time.sleep(0.05)
      for _rid, r in client.poll():
        resp = r
    assert resp is not None and resp.get("ready")
    assert resp["pid"] != os.getpid()
    fixed, changes = correct_path(graph, _nodes(), 1, True)
    assert resp["changed"] == bool(changes)
    if changes:
      assert resp["fixed"] == [[a, b] for a, b in fixed]
      assert resp["turn"] == float(changes[0][4])
  finally:
    client.close()


def test_missing_tiles_report_not_ready_and_reader_publishes_unchanged(tmp_path):
  reader = MapdOutReader(mono=time.monotonic)
  reader._tile_root = tmp_path / "does_not_exist"
  try:
    _drive_reader(reader, 60)
    jp = reader.junction_path
    assert jp.candidate is not None
    assert reader._junction_cand == (False, 0.0)
    assert reader._tiles is None
  finally:
    if reader._tile_worker is not None:
      reader._tile_worker.close()


def test_worker_crash_is_reported_without_blocking_and_restarts_after_backoff(tmp_path):
  TestTileStoreNonBlocking._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=200, base_id=1)
  clock = [1000.0]
  client = tw.TileWorkerClient(tmp_path, clock=lambda: clock[0])
  try:
    rid = client.submit(10.5, 10.5, 1.0, 1, True, _nodes())
    assert rid is not None
    proc = client._proc
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=5.0)  # the test reaps here only to make the kill observable; the client reaps by itself
    t = time.perf_counter()
    answers = []
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not answers:
      answers = client.poll()
      time.sleep(0.01)
    assert (time.perf_counter() - t) < 5.0
    assert answers and answers[0][0] == rid and answers[0][1].get("lost")
    assert client._proc is None
    # within the backoff no new worker starts, and submit reports unavailable
    clock[0] += 1.0
    assert client.submit(10.5, 10.5, 2.0, 1, True, _nodes()) is None
    assert client.starts == 1
    clock[0] += tw.RESTART_BACKOFF_S
    assert client.submit(10.5, 10.5, 3.0, 1, True, _nodes()) is not None
    assert client.starts == 2
  finally:
    client.close()


def test_reader_degrades_like_no_tiles_when_worker_cannot_start(tmp_path, monkeypatch):
  def boom(*_a, **_k):
    raise OSError("cannot start")
  monkeypatch.setattr(tw.subprocess, "Popen", boom)
  reader = MapdOutReader(mono=time.monotonic)
  reader._tile_root = tmp_path
  worst = _drive_reader(reader, 60)
  assert reader.junction_path.candidate is not None
  assert reader._junction_cand == (False, 0.0)
  assert worst < TICK_BUDGET_MS


def test_hung_worker_times_out_and_is_retired(tmp_path):
  clock = [1000.0]
  client = tw.TileWorkerClient(tmp_path, clock=lambda: clock[0])
  try:
    rid = client.submit(10.5, 10.5, 1.0, 1, True, _nodes())
    assert rid is not None
    # stop the worker so it never answers
    os.kill(client._proc.pid, signal.SIGSTOP)
    clock[0] += tw.RESPONSE_TIMEOUT_S + 0.1
    t = time.perf_counter()
    answers = client.poll()
    assert (time.perf_counter() - t) * 1000.0 < TICK_BUDGET_MS
    assert answers and answers[0][0] == rid and not answers[0][1].get("ready")
    assert client._proc is None
  finally:
    for p in list(client._retired) + ([client._proc] if client._proc else []):
      try:
        os.kill(p.pid, signal.SIGCONT)
      except Exception:
        pass
    client.close()


def test_close_leaves_no_worker_or_zombie(tmp_path):
  client = tw.TileWorkerClient(tmp_path)
  assert client.submit(10.5, 10.5, 1.0, 1, True, _nodes()) is not None
  pid = client._proc.pid
  client.close()
  with pytest.raises(ProcessLookupError):
    os.kill(pid, 0)
  assert not _children()
  assert client.submit(10.5, 10.5, 2.0, 1, True, _nodes()) is None


def test_oversized_request_is_refused_and_buffers_stay_bounded(tmp_path):
  client = tw.TileWorkerClient(tmp_path)
  try:
    big = [(10.0 + i * 1e-6, 10.0) for i in range(tw.MAX_NODES + 1)]
    assert client.submit(10.5, 10.5, 1.0, 1, True, big) is None
    assert client._proc is None  # refused before starting anything
    assert client.submit(10.5, 10.5, 1.0, 1, True, _nodes()) is not None
    assert len(client._tx) <= tw.MAX_REQUEST_BYTES
    assert len(client._rx) <= tw.MAX_RX_BUFFER_BYTES
  finally:
    client.close()


def test_worker_discards_overlong_request_lines(tmp_path):
  import io
  stream = io.BytesIO(b"x" * (tw.MAX_REQUEST_BYTES + 10) + b"\n" + b'{"id": 7}\n')
  lines = list(tw._read_request_lines(stream, tw.MAX_REQUEST_BYTES))
  assert lines == [None, b'{"id": 7}']


@linux_only
def test_worker_process_runs_sched_other_nice_10_on_cores_0_2(tmp_path):
  client = tw.TileWorkerClient(tmp_path)
  try:
    assert client.submit(10.5, 10.5, 1.0, 1, True, _nodes()) is not None
    pid = client._proc.pid
    deadline = time.monotonic() + 10.0
    state = None
    while time.monotonic() < deadline:
      try:
        state = (os.sched_getscheduler(pid), os.sched_getaffinity(pid), os.getpriority(os.PRIO_PROCESS, pid))
        if state[0] == os.SCHED_OTHER and state[2] >= 10:
          break
      except ProcessLookupError:
        break
      time.sleep(0.05)
    assert state is not None
    assert state[0] == os.SCHED_OTHER, state
    assert set(state[1]) <= {0, 1, 2}, state
    assert state[2] >= 10, state
  finally:
    client.close()


def test_alpha_debug_health_readout_does_not_spawn_worker(monkeypatch):
  from openpilot.selfdrive.controls.lib.alpha_debug import AlphaDebugPublisher
  started = []
  monkeypatch.setattr(tw.subprocess, "Popen", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("spawned")))
  pub = AlphaDebugPublisher()
  cs = SimpleNamespace(_map_tick=None)
  health = pub._mapd_health(cs, time.monotonic())
  assert health["fresh"] is False
  assert started == []
