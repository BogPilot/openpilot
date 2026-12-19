"""Uploaded-segments ledger, server-side upload list (GET /v1/uploads), upload speed on the status line and the
scrub child parent-pid check. Synthetic identifiers only."""
import hashlib
import hmac
import json
import os
import stat
import subprocess
import sys

import pytest

from openpilot.system.bogpilot.log_upload import client as CL
from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import uploaderd as U
from openpilot.system.bogpilot.log_upload.tests import synth
from openpilot.system.bogpilot.log_upload.tests.test_uploader import env, inproc_scrub, link, make, run  # noqa: F401

ROUTE = "synthroute"


def seg_name(i, route=ROUTE):
  return f"{route}--{i}"


def upload_all(up, clock):
  C.queue_upload("all_rlogs")
  r = run(up, clock, 30, until="done")
  assert r[-1] == "done", r
  return C.read_status()


def ledger():
  return C.load_uploaded()


# ------------------------------------------------------------------ local ledger

def test_ledger_records_finished_rlogs_privately(env):
  tmp, st = env
  for i in range(3):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=200 + 50 * i)
  up, clock = make()
  link(up, clock)
  s = upload_all(up, clock)
  assert s["items_done"] == 3 and s["message"] == "Done"
  led = ledger()
  assert sorted(led) == sorted(seg_name(i) for i in range(3))
  for i in range(3):
    f = tmp / "realdata" / seg_name(i) / "rlog.zst"
    assert led[seg_name(i)]["size"] == f.stat().st_size
    assert led[seg_name(i)]["mtime"] == C.mtime_key(f.stat().st_mtime)
  assert stat.S_IMODE(os.stat(C.uploaded_path()).st_mode) == 0o600
  tok = C.token_path().read_text()
  assert tok not in C.uploaded_path().read_text()


def test_all_rlogs_skips_already_uploaded_before_scrubbing(env):
  tmp, st = env
  for i in range(3):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=200 + 50 * i)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  assert st.completes == 3
  scrubbed = []
  orig = up.scrub

  def spy(args):
    scrubbed.append(args)
    return orig(args)
  up.scrub = spy
  # a new segment appears; only it should be sent
  synth.write_segment(tmp / "realdata", ROUTE, 3, n_can=200 + 50 * 3)
  s = upload_all(up, clock)
  assert st.completes == 4
  assert len(scrubbed) == 1 and scrubbed[0][1].endswith(f"{seg_name(3)}/rlog.zst")
  assert s["message"] == "Done (3 already uploaded)" and s["already_uploaded"] == 3
  # nothing new: clear message, nothing scrubbed or sent
  scrubbed.clear()
  n = len(st.requests)
  s = upload_all(up, clock)
  assert s["message"] == "All logs already uploaded" and s["state"] == "done"
  assert scrubbed == [] and st.completes == 4
  assert not any(p == "/v1/uploads" and m == "POST" for m, p in st.requests[n:])
  assert not any((tmp / "realdata").rglob(C.UPLOAD_LOCK))


def test_changed_or_grown_segment_is_uploaded_again(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200, lock=True)     # incomplete (power loss)
  synth.write_segment(tmp / "realdata", ROUTE, 1, n_can=200 + 50 * 1)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  assert st.completes == 2
  # segment 0 grows later (same name, new size and mtime)
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=900)
  s = upload_all(up, clock)
  assert st.completes == 3 and s["message"] == "Done (1 already uploaded)"
  # same size but different mtime also counts as changed
  f = tmp / "realdata" / seg_name(1) / "rlog.zst"
  t = f.stat().st_mtime + 120
  os.utime(f, (t, t))
  upload_all(up, clock)
  assert st.completes == 4


def test_explicit_single_segment_pick_is_never_skipped(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200 + 50 * 0)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  assert st.completes == 1
  C.queue_upload("rlog", [seg_name(0)])
  assert run(up, clock, 10, until="done")[-1] == "done"
  assert st.completes == 2
  assert C.read_status()["message"] == "Done"


def test_unlink_clears_ledger(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200 + 50 * 0)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  assert C.uploaded_path().exists()
  C.request_unlink()
  assert up.step() == "unlink"
  assert not C.uploaded_path().exists()


def test_ledger_is_bounded_and_tolerates_garbage(env):
  tmp, st = env
  C.record_uploaded([(f"{ROUTE}--{i}", 100 + i, 1000.0 + i) for i in range(10)], when=1)
  old = C.LEDGER_MAX
  try:
    C.LEDGER_MAX = 5
    C.record_uploaded([(f"{ROUTE}--99", 1, 1.0)], when=5)
  finally:
    C.LEDGER_MAX = old
  led = ledger()
  assert len(led) == 5 and f"{ROUTE}--99" in led
  C.uploaded_path().write_text("not json")
  assert C.load_uploaded() == {}
  C.uploaded_path().write_text(json.dumps({"segments": [1, 2]}))
  assert C.load_uploaded() == {}


# ------------------------------------------------------------------ server list

def rkey(route=ROUTE):
  tok = C.token_path().read_text().strip()
  return hmac.new(tok.encode(), route.encode(), hashlib.sha256).hexdigest()[:16]


def test_client_list_uploads(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 2, n_can=200 + 50 * 2)
  up, clock = make()
  link(up, clock)
  cl = CL.Client(C.token_path().read_text().strip())
  assert cl.list_uploads() == {"ok": True, "uploads": []}
  upload_all(up, clock)
  assert cl.list_uploads()["uploads"] == [{"route_key": rkey(), "segment": 2}]
  with pytest.raises(CL.UploadError) as ei:
    CL.Client("x" * 43).list_uploads()
  assert ei.value.status == 401


def test_server_confirmed_uploads_skipped_with_empty_local_ledger(env):
  tmp, st = env
  for i in range(3):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=200 + 50 * i)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  assert st.completes == 3
  C.clear_uploaded()                       # e.g. reinstall / cleared local state
  synth.write_segment(tmp / "realdata", ROUTE, 3, n_can=200 + 50 * 3)
  s = upload_all(up, clock)
  assert st.completes == 4 and s["message"] == "Done (3 already uploaded)"
  assert st.list_calls >= 1
  assert sorted(ledger()) == sorted(seg_name(i) for i in range(4))   # backfilled from the server
  C.clear_uploaded()
  s = upload_all(up, clock)
  assert st.completes == 4 and s["message"] == "All logs already uploaded"


def test_server_list_does_not_skip_segment_changed_since_upload(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200, lock=True)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=900)   # grew after it was uploaded
  s = upload_all(up, clock)
  assert st.completes == 2 and s["message"] == "Done"


class NoListClient:
  """Wraps the real client; list_uploads fails the way an older server or a network problem would."""
  def __init__(self, inner, mode):
    self.inner, self.mode = inner, mode

  def __getattr__(self, name):
    return getattr(self.inner, name)

  def list_uploads(self):
    if self.mode == "network":
      raise CL.UploadError("network: ConnectionError")
    raise CL.UploadError(f"HTTP {self.mode}", self.mode, retry=False)


class NoListAttr:
  def __init__(self, inner):
    self.inner = inner

  def __getattr__(self, name):
    if name == "list_uploads":
      raise AttributeError(name)
    return getattr(self.inner, name)


@pytest.mark.parametrize("mode", [404, 405, "network"])
def test_graceful_fallback_to_local_ledger(env, mode):
  tmp, st = env
  for i in range(2):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=200 + 50 * i)
  up, clock = make()
  link(up, clock)
  upload_all(up, clock)
  synth.write_segment(tmp / "realdata", ROUTE, 2, n_can=200 + 50 * 2)
  base = up.client_factory
  up.client_factory = lambda tok: NoListClient(base(tok), mode)
  s = upload_all(up, clock)
  assert st.completes == 3 and s["message"] == "Done (2 already uploaded)"


def test_old_server_405_from_http_and_missing_client_method(env):
  tmp, st = env
  for i in range(2):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=200 + 50 * i)
  up, clock = make()
  link(up, clock)
  st.list_status = 405
  upload_all(up, clock)
  assert st.completes == 2 and st.list_calls >= 1
  synth.write_segment(tmp / "realdata", ROUTE, 2, n_can=200 + 50 * 2)
  s = upload_all(up, clock)
  assert st.completes == 3 and s["message"] == "Done (2 already uploaded)"
  st.list_status = None
  C.clear_uploaded()        # server would know all 3, but the client cannot ask
  base = up.client_factory
  up.client_factory = lambda tok: NoListAttr(base(tok))
  synth.write_segment(tmp / "realdata", ROUTE, 3, n_can=200 + 50 * 3)
  upload_all(up, clock)
  assert st.completes == 7   # no ledger and no server list: all 4 sent again


def test_server_list_not_called_without_network(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200 + 50 * 0)
  net_ok = [True]
  up, clock = make(lambda: (net_ok[0], "" if net_ok[0] else "Waiting for Wi-Fi"))
  link(up, clock)
  n = st.list_calls
  C.queue_upload("all_rlogs")
  net_ok[0] = False
  up.step()                                  # expands? load_job happens before network check
  assert st.list_calls == n


# ------------------------------------------------------------------ upload speed

def test_fmt_rate():
  assert C.fmt_rate(1.4e6) == "11.2 Mbps"
  assert C.fmt_rate(1e6) == "8.0 Mbps"
  assert C.fmt_rate(640e3) == "5.1 Mbps"
  assert C.fmt_rate(125e3) == "1.0 Mbps"
  assert C.fmt_rate(106_250) == "850 kbps"
  assert C.fmt_rate(0) == "0 kbps"
  assert C.fmt_rate(12345).isascii()


def test_upload_speed_on_status_line(env, monkeypatch):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=40000)
  synth.write_segment(tmp / "realdata", ROUTE, 1, n_can=40010)
  monkeypatch.setattr(U, "CHUNK_SIZE", 64 * 1024)
  up, clock = make()
  link(up, clock)
  seen = []
  orig = up.set_status

  def spy(state, message="", **kw):
    if state == "uploading":
      seen.append((message, kw.get("rate_bps")))
    return orig(state, message, **kw)
  up.set_status = spy
  C.queue_upload("all_rlogs")
  assert run(up, clock, 20, until="done")[-1] == "done"
  assert len(seen) >= 4
  for msg, rate in seen:
    assert msg.startswith("Uploading ") and msg.endswith(("Mbps)", "kbps)")) and msg.isascii(), msg
    assert isinstance(rate, int) and rate > 0
  assert any(m.startswith("Uploading 2/2 (") for m, _ in seen)


def test_rate_ewma_smoothing(env):
  up, clock = make()
  up._note_rate(1000, 1.0)
  assert up._rate_bps == 1000
  up._note_rate(3000, 1.0)
  assert up._rate_bps == pytest.approx(0.3 * 3000 + 0.7 * 1000)
  up._note_rate(0, 1.0)
  up._note_rate(100, 0)
  assert up._rate_bps == pytest.approx(1600)


# ------------------------------------------------------------------ child parent-pid check

def _run_child_setup(parent_expr):
  code = ("import os, sys\n"
          "from openpilot.system.bogpilot.log_upload import uploaderd as U\n"
          f"U._child_setup({parent_expr})\n"
          "print('alive')\n")
  root = os.path.dirname(os.path.dirname(os.path.abspath(U.__file__)))
  envp = dict(os.environ)
  return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=envp)


def test_child_setup_compares_saved_parent_pid():
  ok = _run_child_setup("os.getppid()")
  assert ok.returncode == 0 and "alive" in ok.stdout, ok.stderr
  gone = _run_child_setup("os.getppid() + 100000")
  assert gone.returncode == 1 and "alive" not in gone.stdout


def test_child_setup_allows_uploader_as_pid_1():
  # container without an init: the uploader is PID 1, so the child's parent is pid 1 and must NOT be treated as dead
  src = open(U.__file__).read()
  assert "os.getppid() == 1" not in src
  assert "os.getppid() != parent_pid" in src
  if os.getpid() == 1:
    assert _run_child_setup("1").returncode == 0


def test_scrub_child_process_still_works(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=200 + 50 * 0)
  up, clock = make(scrub=U.run_scrub_child)
  link(up, clock)
  C.queue_upload("rlog", [seg_name(0)])
  assert run(up, clock, 10, until="done")[-1] == "done"
  assert st.completes == 1
