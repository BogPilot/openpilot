"""Out-of-process offline tile worker for the current-road junction lookahead.

The background tile loader used to be a Python thread inside plannerd. Moving it to SCHED_OTHER nice 10 on cores 0-2
stopped it from starving dmonitoringmodeld, but it still shared CPython's GIL with plannerd's 20 Hz main thread. On an afternoon drive, while the loader ran (about 32 s), longitudinalPlan, bogpilotPlan and driverAssistance stalled
for up to about 0.46 s at a time and selfdrived raised commIssue / commIssueAvgFreq.

This module runs the offline TileStore and correct_path() in a separate non-real-time process (SCHED_OTHER, nice 10,
cores 0-2). plannerd talks to it over non-blocking pipes, so plannerd never shares a GIL with tile parsing, never holds
the road graph, and never waits for the worker.

Protocol: one JSON object per line in each direction.
  request  {"id": int, "lat": float, "lon": float, "now": float, "way_id": int, "is_forward": bool, "nodes": [[lat, lon], ...]}
  response {"id": int, "ready": bool, "changed": bool, "turn": float, "fixed": [[lat, lon], ...], "pid": int}
ready is false while the tiles for (lat, lon) are not loaded (still loading, missing, or unreadable); the caller then
behaves exactly as it does with no tiles.
"""
from __future__ import annotations

import atexit
import fcntl
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

_LOG = logging.getLogger(__name__)

DEFAULT_ROOT = "/data/media/0/osm/offline"
MAX_REQUEST_BYTES = 256 * 1024     # one request line, newline included
MAX_RESPONSE_BYTES = 1024 * 1024   # one response line, newline included
MAX_NODES = 4000                   # path nodes per request
MAX_RX_BUFFER_BYTES = 2 * MAX_RESPONSE_BYTES
RESTART_BACKOFF_S = 30.0           # after a worker exit or failed start
RESPONSE_TIMEOUT_S = 10.0         # an in-flight request unanswered this long means the worker is hung
CLOSE_WAIT_S = 1.0                # shutdown only, never on the planner loop
PIPE_BYTES = 256 * 1024           # requested pipe capacity (Linux; best effort)

# Runs in the child before the worker module (and its openpilot imports) load, so the child never runs plannerd's
# inherited SCHED_FIFO 51 on core 7, not even during interpreter start-up.
_CHILD_BOOT = (
  "import sys\n"
  "from openpilot.system.bogpilot.osm.tile_worker import child_setup, worker_main\n"
  "child_setup()\n"
  "sys.exit(worker_main(sys.argv[1]))\n"
)


def child_setup() -> None:
  """Lower this process to SCHED_OTHER nice 10 on cores 0-2 and exit if plannerd (the parent) dies."""
  try:
    from openpilot.system.bogpilot.osm.junction_next_way import _demote_loader_thread
    _demote_loader_thread()
  except Exception:
    pass
  if sys.platform.startswith("linux"):
    try:
      import ctypes
      libc = ctypes.CDLL(None, use_errno=True)
      libc.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:
      pass
    # the parent may already have exited before prctl ran
    if os.getppid() == 1:
      os._exit(0)


def _read_request_lines(stream, max_bytes: int):
  """Yield complete request lines (without newline). An over-long line is discarded up to its newline and yielded as
  None, so a bad request never grows memory without bound and never desynchronizes the stream."""
  buf = bytearray()
  dropping = False
  while True:
    chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
    if not chunk:
      return
    buf.extend(chunk)
    while True:
      nl = buf.find(b"\n")
      if nl < 0:
        if dropping:
          buf.clear()
        elif len(buf) > max_bytes:
          buf.clear()
          dropping = True
        break
      line = bytes(buf[:nl])
      del buf[:nl + 1]
      if dropping:
        dropping = False
        yield None
      elif len(line) > max_bytes:
        yield None
      else:
        yield line


def _handle_request(store, line: bytes) -> dict:
  req_id = -1
  try:
    req = json.loads(line)
    req_id = int(req["id"])
    lat = float(req["lat"])
    lon = float(req["lon"])
    now = float(req["now"])
    way_id = int(req["way_id"])
    is_forward = bool(req["is_forward"])
    raw_nodes = req["nodes"]
    if not isinstance(raw_nodes, list) or len(raw_nodes) > MAX_NODES:
      return {"id": req_id, "ready": False, "error": "nodes"}
    nodes = [(float(a), float(b)) for a, b in raw_nodes]
    graph = store.graph_for(lat, lon, now)
    if graph is None:
      return {"id": req_id, "ready": False, "pid": os.getpid()}
    from openpilot.system.bogpilot.osm.junction_next_way import correct_path
    fixed, changes = correct_path(graph, nodes, way_id, is_forward)
    return {
      "id": req_id,
      "ready": True,
      "pid": os.getpid(),
      "changed": bool(changes),
      "turn": float(changes[0][4]) if changes else 0.0,
      "fixed": [[float(a), float(b)] for a, b in fixed] if changes else [],
    }
  except Exception as exc:
    return {"id": req_id, "ready": False, "error": type(exc).__name__}


def worker_main(root: str = DEFAULT_ROOT) -> int:
  from openpilot.system.bogpilot.osm.junction_next_way import TileStore
  store = TileStore(root)
  out = sys.stdout.buffer
  for line in _read_request_lines(sys.stdin.buffer, MAX_REQUEST_BYTES):
    if line is None:
      resp = {"id": -1, "ready": False, "error": "too_long"}
    elif not line.strip():
      continue
    else:
      resp = _handle_request(store, line)
    data = (json.dumps(resp, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > MAX_RESPONSE_BYTES:
      data = (json.dumps({"id": resp.get("id", -1), "ready": False, "error": "too_long"}, separators=(",", ":")) + "\n").encode("utf-8")
    try:
      out.write(data)
      out.flush()
    except (BrokenPipeError, OSError):
      break
  # stdin closed: plannerd is gone or shutting down. Exit without waiting for a background tile load.
  sys.stdout.flush()
  os._exit(0)


class TileWorkerClient:
  """Non-blocking client for the offline tile worker. Never raises into the planner loop and never waits for the
  worker: every call returns promptly, and any worker problem reads as "no answer", which the caller treats like no
  tiles."""

  def __init__(self, root: Path | str = DEFAULT_ROOT, popen=subprocess.Popen, clock=time.monotonic):
    self.root = str(root)
    self._popen = popen
    self._clock = clock
    self._proc = None
    self._retired: list = []          # exited-or-terminating workers not yet reaped
    self._last_fail = -1e9
    self._next_id = 1
    self._in_flight: int | None = None
    self._lost_id: int | None = None
    self._in_flight_t = 0.0
    self._tx = bytearray()            # request bytes not yet written (partial pipe writes)
    self._rx = bytearray()
    self._closed = False
    self.starts = 0
    self.failures = 0
    atexit.register(self.close)

  # -- process management -------------------------------------------------------------------------------
  def _reap_retired(self) -> None:
    keep = []
    for p in self._retired:
      try:
        if p.poll() is None:          # poll() reaps the child when it has exited
          keep.append(p)
      except Exception:
        pass
    self._retired = keep

  @property
  def retired_count(self) -> int:
    self._reap_retired()
    return len(self._retired)

  def alive(self) -> bool:
    return self._proc is not None and self._proc.poll() is None

  def _retire(self, failed: bool) -> None:
    if self._in_flight is not None:
      self._lost_id = self._in_flight
    proc = self._proc
    self._proc = None
    self._in_flight = None
    self._tx.clear()
    self._rx.clear()
    if failed:
      self._last_fail = self._clock()
      self.failures += 1
    if proc is None:
      return
    for pipe in (proc.stdin, proc.stdout):
      try:
        if pipe is not None:
          pipe.close()
      except Exception:
        pass
    try:
      if proc.poll() is None:
        proc.terminate()
    except Exception:
      pass
    self._retired.append(proc)
    self._reap_retired()

  @staticmethod
  def _nonblock(pipe) -> int:
    fd = pipe.fileno()
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)
    try:
      fcntl.fcntl(fd, 1031, PIPE_BYTES)  # F_SETPIPE_SZ (Linux)
    except Exception:
      pass
    return fd

  def _ensure_started(self) -> bool:
    if self._closed:
      return False
    self._reap_retired()
    if self._proc is not None:
      if self._proc.poll() is None:
        return True
      self._retire(failed=True)
    if self._clock() - self._last_fail < RESTART_BACKOFF_S:
      return False
    try:
      proc = self._popen(
        [sys.executable, "-c", _CHILD_BOOT, self.root],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        bufsize=0, close_fds=True,
      )
    except Exception as exc:
      self._last_fail = self._clock()
      self.failures += 1
      _LOG.warning("offline tile worker did not start: %s", exc)
      return False
    try:
      self._nonblock(proc.stdin)
      self._nonblock(proc.stdout)
    except Exception:
      self._proc = proc
      self._retire(failed=True)
      return False
    self._proc = proc
    self.starts += 1
    return True

  # -- requests -----------------------------------------------------------------------------------------
  def submit(self, lat: float, lon: float, now: float, way_id: int, is_forward: bool,
             nodes) -> int | None:
    """Queue one request without blocking. Returns its id, or None when the worker is unavailable or busy."""
    try:
      self._flush_tx()
      if self._in_flight is not None or self._tx:
        return None
      if len(nodes) > MAX_NODES:
        return None
      payload = (json.dumps({
        "id": self._next_id, "lat": float(lat), "lon": float(lon), "now": float(now),
        "way_id": int(way_id), "is_forward": bool(is_forward),
        "nodes": [[float(a), float(b)] for a, b in nodes],
      }, separators=(",", ":")) + "\n").encode("utf-8")
      if len(payload) > MAX_REQUEST_BYTES:
        return None
      if not self._ensure_started():
        return None
      req_id = self._next_id
      self._next_id += 1
      self._tx.extend(payload)
      self._in_flight = req_id
      self._in_flight_t = self._clock()
      self._flush_tx()
      if self._proc is None:
        return None
      return req_id
    except Exception:
      self._retire(failed=True)
      return None

  def _flush_tx(self) -> None:
    if not self._tx or self._proc is None or self._proc.stdin is None:
      return
    try:
      n = os.write(self._proc.stdin.fileno(), bytes(self._tx))
      del self._tx[:n]
    except BlockingIOError:
      return
    except (BrokenPipeError, OSError):
      self._retire(failed=True)

  def poll(self) -> list[tuple[int, dict]]:
    """Read whatever the worker has answered, without blocking. Returns [(id, response), ...], oldest first.
    Also notices a dead or hung worker, retires it (no blocking wait) and reports its in-flight request as
    unanswered with ready false."""
    out: list[tuple[int, dict]] = []
    try:
      self._reap_retired()
      if self._proc is None:
        return out
      self._flush_tx()
      if self._proc is None:
        return self._lost(out)
      fd = self._proc.stdout.fileno()
      eof = False
      for _ in range(64):
        try:
          chunk = os.read(fd, 65536)
        except BlockingIOError:
          break
        except OSError:
          eof = True
          break
        if not chunk:
          eof = True
          break
        self._rx.extend(chunk)
        if len(self._rx) > MAX_RX_BUFFER_BYTES:
          self._retire(failed=True)
          return self._lost(out)
      while True:
        nl = self._rx.find(b"\n")
        if nl < 0:
          break
        raw = bytes(self._rx[:nl])
        del self._rx[:nl + 1]
        if len(raw) > MAX_RESPONSE_BYTES:
          continue
        try:
          resp = json.loads(raw)
          rid = int(resp.get("id", -1))
        except Exception:
          continue
        if not isinstance(resp, dict):
          continue
        if self._in_flight == rid:
          self._in_flight = None
        out.append((rid, resp))
      if eof or self._proc.poll() is not None:
        self._retire(failed=True)
        return self._lost(out)
      if self._in_flight is not None and self._clock() - self._in_flight_t > RESPONSE_TIMEOUT_S:
        self._retire(failed=True)
        return self._lost(out)
      return out
    except Exception:
      self._retire(failed=True)
      return self._lost(out)

  def _lost(self, out: list) -> list:
    lost = self._in_flight if self._in_flight is not None else self._lost_id
    self._lost_id = None
    if lost is not None:
      out.append((lost, {"id": lost, "ready": False, "lost": True}))
      self._in_flight = None
    return out

  @property
  def in_flight(self) -> int | None:
    return self._in_flight

  # -- shutdown -----------------------------------------------------------------------------------------
  def close(self) -> None:
    """Stop the worker and reap it. Only for shutdown (atexit) and tests; it may wait up to CLOSE_WAIT_S."""
    self._closed = True
    procs = ([self._proc] if self._proc is not None else []) + list(self._retired)
    self._proc = None
    self._retired = []
    self._in_flight = None
    self._tx.clear()
    self._rx.clear()
    for p in procs:
      for pipe in (p.stdin, p.stdout):
        try:
          if pipe is not None:
            pipe.close()
        except Exception:
          pass
    deadline = time.monotonic() + CLOSE_WAIT_S
    for p in procs:
      try:
        if p.poll() is None:
          p.terminate()
      except Exception:
        pass
    for p in procs:
      try:
        p.wait(timeout=max(0.0, deadline - time.monotonic()))
      except Exception:
        try:
          p.kill()
          p.wait(timeout=CLOSE_WAIT_S)
        except Exception:
          pass


if __name__ == "__main__":
  child_setup()
  raise SystemExit(worker_main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ROOT))
