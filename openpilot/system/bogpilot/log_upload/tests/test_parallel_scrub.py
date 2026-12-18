"""Multi-threaded zstd output and 2-worker scrub-ahead pipelining. Synthetic identifiers only."""
import io
import os
import signal
import threading
import subprocess
import sys
import time
from pathlib import Path

import zstandard as zstd

from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import scrub as S
from openpilot.system.bogpilot.log_upload import uploaderd as U
from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as SR
from openpilot.system.bogpilot.log_upload.tests import synth
from openpilot.system.bogpilot.log_upload.tests.test_real_rlog_fixes import stream_compress
from openpilot.system.bogpilot.log_upload.tests.test_uploader import env, link, make, run  # noqa: F401  (fixture)

ROUTE = "synthroute"


def _scrub_children() -> list[int]:
  out = []
  for d in Path("/proc").iterdir():
    if d.name.isdigit():
      try:
        cmd = (d / "cmdline").read_bytes()
      except OSError:
        continue
      if b"openpilot.system.bogpilot.log_upload.scrub" in cmd:
        out.append(int(d.name))
  return out


def test_multithreaded_zst_output_reads_cleanly_and_passes_self_check(tmp_path):
  raw = synth.build_rlog(n_can=3000)
  comp = SR.compress(raw, "zst")
  assert zstd.get_frame_parameters(comp).content_size == len(raw)
  assert zstd.ZstdDecompressor().decompress(comp) == raw
  with zstd.ZstdDecompressor().stream_reader(io.BytesIO(comp)) as r:
    assert r.read() == raw
  assert 1 <= SR.zstd_threads() <= SR.ZSTD_MAX_THREADS
  # a real-style streaming input segment still scrubs, and its output is readable both ways
  d = tmp_path / f"{ROUTE}--0"
  d.mkdir()
  (d / "rlog.zst").write_bytes(stream_compress(synth.build_rlog()))
  (tmp_path / "out").mkdir()
  rec = SR.run_one(d / "rlog.zst", tmp_path / "out", schema=S._schema())
  assert rec["pass"] and rec["summary"]["pii_self_check"].get("hits", {}) == {}
  data = Path(rec["output_path"]).read_bytes()
  plain = zstd.ZstdDecompressor().stream_reader(io.BytesIO(data)).read()
  assert zstd.ZstdDecompressor().decompress(plain and data, max_output_size=1 << 26) == plain
  assert synth.SYN_VIN.encode() not in plain
  res = S.scrub_rlog(d / "rlog.zst", tmp_path / "out2")
  assert res["ok"] and res["hits"] == []


def test_errorlogs_archive_uses_same_compression(tmp_path):
  f = tmp_path / "errors.log"
  f.write_text("hello\n" * 100)
  res = S.scrub_errorlogs([f], tmp_path / "e" / "errorlogs.tar.zst", secrets=[])
  assert res["ok"]
  import tarfile
  tar = tarfile.open(fileobj=io.BytesIO(zstd.ZstdDecompressor().decompress((tmp_path / "e" / "errorlogs.tar.zst").read_bytes())))
  assert tar.getmembers()


def _segments(tmp, n, n_can=200):
  for i in range(n):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=n_can)


def test_parallel_scrub_ahead_uploads_all_segments_in_order(env):
  tmp, st = env
  for i in range(4):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=3000 + 10 * i)
  up, clock = make(scrub=U.run_scrub_child)
  link(up, clock)
  peak = []
  orig = up.send
  gate = threading.Event()          # opened by the first upload; holds the background scrubs until then
  bg_started = []
  bg_held = []
  real_init = U.ScrubHandle.__init__
  n_created = [0]

  def held_init(self, args, scrub):
    real_init(self, args, scrub)
    n_created[0] += 1
    if n_created[0] == 1:
      return                       # the first scrub is the current item: it must finish before the first upload
    bg_started.append(args[1])
    real_result = self.result

    def result():
      if not gate.is_set():        # still held: report "running" so it stays in up._bg (never block here: no deadlock)
        return None
      res = real_result()
      if res is not None and args[1] not in bg_held:
        bg_held.append(args[1])
      return res
    self.result = result
  U.ScrubHandle.__init__ = held_init

  def spy(*a, **k):
    peak.append(len(up._bg))
    gate.set()
    return orig(*a, **k)
  up.send = spy
  C.queue_upload("all_rlogs")
  try:
    r = run(up, clock, 30, until="done")
  finally:
    gate.set()
    U.ScrubHandle.__init__ = real_init
  assert r[-1] == "done"
  status = C.read_status()
  assert status["items_done"] == 4 and status["items_failed"] == 0 and status["message"] == "Done"
  assert len(st.done) == 4
  segs = [u["meta"]["segment"] for u in st.uploads.values()]
  assert sorted(segs) == [0, 1, 2, 3]
  assert max(peak) >= 1                      # scrub-ahead really ran during uploads
  assert len(bg_started) == 3                # the other 3 segments were scrubbed ahead in the background
  assert len(bg_held) >= 1                   # at least one background scrub was still held when the first upload began
  assert up._bg == {} and _scrub_children() == []
  assert not any((tmp / "realdata").rglob(C.UPLOAD_LOCK))
  assert not C.staging_dir().exists() or not any(C.staging_dir().iterdir())


def test_parallel_keeps_failure_reason_when_one_segment_fails(env):
  tmp, st = env
  for i in range(3):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=1000 + 10 * i)
  def scrub(args):
    if args[0] == "rlog" and args[1].endswith(f"{ROUTE}--1/rlog.zst"):
      return {"ok": False, "hits": ["email"]}
    return U.run_scrub_child(args)
  # route the real child through a wrapper, but keep child-process semantics for the others
  up, clock = make(scrub=U.run_scrub_child)
  link(up, clock)
  real_handle = U.ScrubHandle.__init__
  def init(self, args, _scrub):
    if args[0] == "rlog" and args[1].endswith(f"{ROUTE}--1/rlog.zst"):
      real_handle(self, args, lambda a: {"ok": False, "hits": ["email"]})
    else:
      real_handle(self, args, U.run_scrub_child)
  U.ScrubHandle.__init__ = init
  try:
    C.queue_upload("all_rlogs")
    r = run(up, clock, 30, until="done")
  finally:
    U.ScrubHandle.__init__ = real_handle
  assert r[-1] == "done"
  status = C.read_status()
  assert status["items_done"] == 2 and status["items_failed"] == 1
  assert status["last_error"] == "privacy check did not pass"
  assert status["message"] == "Done, 1 not sent: privacy check did not pass"
  assert len(st.done) == 2
  assert up._bg == {} and _scrub_children() == []
  assert not any((tmp / "realdata").rglob(C.UPLOAD_LOCK))


def test_cancel_stops_running_scrub_children(env):
  tmp, st = env
  _segments(tmp, 4, n_can=60000)
  up, clock = make(scrub=U.run_scrub_child)
  link(up, clock)
  C.queue_upload("all_rlogs")
  # drive steps until scrub children are running
  import threading
  result = []
  t = threading.Thread(target=lambda: result.append(up.step()))
  t.start()
  deadline = time.monotonic() + 20
  while time.monotonic() < deadline and len(_scrub_children()) < 2:
    time.sleep(0.05)
  running = _scrub_children()
  assert len(running) >= 1
  assert len(running) <= U.SCRUB_WORKERS
  C.request_cancel()
  t.join(timeout=30)
  assert not t.is_alive()
  assert result == ["cancelled"]
  time.sleep(0.3)
  assert _scrub_children() == [] and up._bg == {}
  assert not C.queue_path().exists() and not C.journal_path().exists()
  assert not any((tmp / "realdata").rglob(C.UPLOAD_LOCK))
  assert not C.staging_dir().exists() or not any(C.staging_dir().iterdir())
  assert not st.uploads or len(st.done) < 4
  assert C.read_status()["state"] == "cancelled"


DRIVER = """
import atexit, signal, sys
from openpilot.system.bogpilot.log_upload import uploaderd as U
up = U.Uploader(network=lambda: (True, ""), min_free=0)
atexit.register(up.stop_scrubs)
def on_stop(signum, frame):
  up.stop_scrubs()
  sys.exit(128 + signum)
signal.signal(signal.SIGINT, on_stop)
signal.signal(signal.SIGTERM, on_stop)
while True:
  r = up.step()
  __import__("time").sleep(0.2 if r in ("item", "sent") else 0.5)
"""


def _wait_children(n, timeout):
  deadline = time.monotonic() + timeout
  while time.monotonic() < deadline and len(_scrub_children()) < n:
    time.sleep(0.1)
  return _scrub_children()


def _gone(timeout=5):
  deadline = time.monotonic() + timeout
  while time.monotonic() < deadline and _scrub_children():
    time.sleep(0.1)
  return _scrub_children() == []


def test_sigterm_and_sigkill_stop_scrub_children(env):
  tmp, st = env
  _segments(tmp, 6, n_can=60000)
  up, clock = make()
  link(up, clock)
  for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGKILL):
    C.queue_upload("all_rlogs")
    proc = subprocess.Popen([sys.executable, "-c", DRIVER], env=os.environ.copy())
    try:
      kids = _wait_children(2, 60)
      assert len(kids) >= 2, sig
      assert len(kids) <= U.SCRUB_WORKERS
      proc.send_signal(sig)
      proc.wait(timeout=15)
      assert _gone(), sig
    finally:
      if proc.poll() is None:
        proc.kill()
        proc.wait()
    C.request_cancel()
    up.step()
    assert _gone()
