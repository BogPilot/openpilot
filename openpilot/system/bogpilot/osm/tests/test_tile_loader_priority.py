"""The background offline tile loader must not run with plannerd's SCHED_FIFO 51 priority on core 7."""
import os
import sys
import threading
import time

import pytest

import openpilot.system.bogpilot.osm.junction_next_way as jnw
from openpilot.system.bogpilot.osm.tests.test_junction_next_way import TestTileStoreNonBlocking

linux_sched = pytest.mark.skipif(not (sys.platform == "linux" and hasattr(os, "sched_getscheduler")),
                                reason="thread scheduling policy is Linux-only")


def _thread_state():
  return (os.sched_getscheduler(0), os.sched_getaffinity(0),
          os.getpriority(os.PRIO_PROCESS, threading.get_native_id()))


def test_loader_cores_exclude_driving_cores():
  assert 7 not in jnw.LOADER_CORES
  assert not (set(jnw.LOADER_CORES) & {3, 4, 5, 6, 7})


def _in_thread(fn):
  errors = []
  def run():
    try:
      fn()
    except BaseException as exc:
      errors.append(exc)
  t = threading.Thread(target=run)
  t.start()
  t.join(timeout=10)
  assert not t.is_alive()
  assert not errors, errors


def test_demote_is_safe_everywhere():
  # never raises, on any platform; only a separate thread is demoted
  _in_thread(jnw._demote_loader_thread)


def test_demote_survives_permission_errors(monkeypatch):
  def denied(*_a, **_k):
    raise PermissionError("denied")
  for name in ("sched_setscheduler", "setpriority", "sched_setaffinity"):
    if hasattr(os, name):
      monkeypatch.setattr(os, name, denied)
  _in_thread(jnw._demote_loader_thread)


def test_demote_moves_thread_inherited_from_core_7(monkeypatch):
  calls = []
  monkeypatch.setattr(jnw.os, "cpu_count", lambda: 8)
  monkeypatch.setattr(jnw.os, "sched_setscheduler", lambda *a: None, raising=False)
  monkeypatch.setattr(jnw.os, "SCHED_OTHER", 0, raising=False)
  monkeypatch.setattr(jnw.os, "sched_param", lambda p: p, raising=False)
  monkeypatch.setattr(jnw.os, "setpriority", lambda *a: None, raising=False)
  monkeypatch.setattr(jnw.os, "PRIO_PROCESS", 0, raising=False)
  monkeypatch.setattr(jnw.os, "sched_getaffinity", lambda _p: {7}, raising=False)
  monkeypatch.setattr(jnw.os, "sched_setaffinity", lambda p, c: calls.append((p, set(c))), raising=False)
  jnw._demote_loader_thread()
  assert calls == [(0, {0, 1, 2})]


@linux_sched
def test_loader_thread_runs_sched_other_off_core_7_and_main_thread_unchanged(tmp_path):
  TestTileStoreNonBlocking._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=2000, base_id=1)
  store = jnw.TileStore(tmp_path)
  seen = {}
  orig = store._load_sync

  def spy(lat, lon):
    seen["loader"] = _thread_state()
    seen["name"] = threading.current_thread().name
    return orig(lat, lon)
  store._load_sync = spy

  result = {}

  def planner_like_main():
    # stand in for plannerd: SCHED_FIFO 51 pinned to core 7 when permitted, otherwise whatever this process has
    try:
      if 7 in os.sched_getaffinity(0):
        os.sched_setaffinity(0, {7})
      os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(51))
      result["fifo"] = True
    except (PermissionError, OSError):
      result["fifo"] = False
    result["before"] = _thread_state()
    store.graph_for(10.5, 10.5, now=1.0)
    store.wait(timeout=20.0)
    result["after"] = _thread_state()

  t = threading.Thread(target=planner_like_main, name="planner-main")
  t.start()
  t.join(timeout=30.0)
  assert seen.get("name") == "bp-tile-load"
  policy, affinity, nice = seen["loader"]
  assert policy == os.SCHED_OTHER, f"loader policy {policy}"
  assert 7 not in affinity, f"loader affinity {affinity}"
  assert nice >= jnw.LOADER_NICE
  assert result["after"] == result["before"], (result["before"], result["after"])
  if result["fifo"]:
    assert result["after"][0] == os.SCHED_FIFO and result["after"][1] == {7}
  assert store.graph_for(10.5, 10.5, now=2.0) is not None


def test_road_graph_build_yields_only_when_asked(monkeypatch):
  sleeps = []
  monkeypatch.setattr(jnw.time, "sleep", lambda s: sleeps.append(s))
  ways = [{"id": i + 1, "name": "", "ref": "", "oneWay": False,
           "nodes": [(10.0 + i * 1e-4, 10.0), (10.0 + i * 1e-4, 10.001)]} for i in range(3 * jnw.LOAD_YIELD_EVERY)]
  g0 = jnw.RoadGraph(ways)
  assert sleeps == []
  g1 = jnw.RoadGraph(ways, yield_every=jnw.LOAD_YIELD_EVERY)
  assert len(sleeps) >= 4
  assert set(g0.ways) == set(g1.ways) and dict(g0.ends) == dict(g1.ends)


def test_cold_tile_load_keeps_planner_tick_under_25ms(tmp_path):
  TestTileStoreNonBlocking._write_synthetic_tile(tmp_path, (10.0, 10.0, 11.0, 11.0), n_ways=15000, base_id=1)
  store = jnw.TileStore(tmp_path)
  worst = 0.0
  graph = None
  for tick in range(400):
    t0 = time.monotonic()
    graph = store.graph_for(10.5, 10.5, now=100.0 + tick * 0.05)
    worst = max(worst, (time.monotonic() - t0) * 1000.0)
    if graph is not None:
      break
    time.sleep(0.01)
  store.wait(timeout=20.0)
  graph = store.graph_for(10.5, 10.5, now=200.0)
  assert graph is not None and len(graph.ways) == 15000
  assert worst < 25.0, f"planner tick blocked {worst:.1f} ms during cold tile load"
