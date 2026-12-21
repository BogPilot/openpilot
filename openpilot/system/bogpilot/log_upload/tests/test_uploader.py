"""Uploader end to end against the loopback fake server (same API as server/api.php), real client, real scrub."""
import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import scrub as S
from openpilot.system.bogpilot.log_upload import uploaderd as U
from openpilot.system.bogpilot.log_upload.tests import fake_server, synth



STAMP = "-".join(("1999", "11", "16")) + "--" + "-".join(("20", "00", "{}"))   # synthetic error-log time stamp, built at import

def inproc_scrub(args):
  if args[0] == "rlog":
    return S.scrub_rlog(Path(args[1]), Path(args[2]))
  return S.scrub_errorlogs([Path(a) for a in args[2:]], Path(args[1]), secrets=[synth.SYN_VIN])


@pytest.fixture
def env(tmp_path, monkeypatch):
  srv, st = fake_server.start()
  monkeypatch.setenv("BOGPILOT_UPLOAD_TEST_URL", f"http://127.0.0.1:{srv.server_address[1]}/v1")
  monkeypatch.setenv("BOGPILOT_UPLOAD_ROOT", str(tmp_path / "up"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(tmp_path / "status.json"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_LOG_ROOT", str(tmp_path / "realdata"))
  monkeypatch.setenv("BOGPILOT_ERROR_LOGS", str(tmp_path / "error_logs"))
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path / "params_bogpilot"))
  (tmp_path / "realdata").mkdir()
  yield tmp_path, st
  srv.shutdown()


class Net:
  def __init__(self, ok=True):
    self.ok = ok

  def __call__(self):
    return (self.ok, "" if self.ok else "Waiting for Wi-Fi")


def make(net=None, **kw):
  clock = [1000.0]
  up = U.Uploader(network=net or Net(), scrub=kw.pop("scrub", inproc_scrub), clock=lambda: clock[0], sleep=lambda s: None,
                  rate_cap=0, min_free=0, **kw)
  return up, clock


def run(up, clock, n=50, until=None):
  out = []
  for _ in range(n):
    r = up.step()
    out.append(r)
    clock[0] += 700      # jump past any backoff
    if until and r == until:
      break
  return out


def link(up, clock):
  assert C.request_link("ABCD-2345")
  assert up.step() == "link"
  assert C.linked() is not None


def test_link_token_private_and_one_time(env):
  tmp, st = env
  up, clock = make()
  link(up, clock)
  tok = C.token_path().read_text()
  assert stat.S_IMODE(os.stat(C.token_path()).st_mode) == 0o600
  assert hashlib.sha256(tok.encode()).hexdigest() in st.tokens
  # the token is in no status, journal, params or log file
  for p in tmp.rglob("*"):
    if p.is_file() and p != C.token_path():
      assert tok not in p.read_text(errors="replace"), p
  assert not C.link_request_path().exists()
  # the invite cannot be used twice
  up2, _ = make()
  C.request_link("ABCD-2345")
  up2.step()
  assert "not accepted" in up2.status["message"]


def test_nothing_sent_without_a_request(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  up, clock = make()
  link(up, clock)
  n = len(st.requests)
  assert run(up, clock, 10) == ["idle"] * 10
  assert len(st.requests) == n


def test_wifi_only_no_requests_on_cellular(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  net = Net(True)
  up, clock = make(net)
  link(up, clock)
  n = len(st.requests)
  net.ok = False
  C.queue_upload("all_rlogs")
  assert set(run(up, clock, 5)) == {"network"}
  assert len(st.requests) == n
  assert C.read_status()["state"] == "waiting_network"


def test_one_rlog_scrubbed_upload_lock_and_cleanup(env):
  tmp, st = env
  d = synth.write_segment(tmp / "realdata", "synthroute-a", 3)
  synth.write_segment(tmp / "realdata", "synthroute-a", 4)
  up, clock = make()
  link(up, clock)
  seen_lock = []
  orig = up.send
  def spy(*a, **k):
    seen_lock.append((d / C.UPLOAD_LOCK).exists())
    return orig(*a, **k)
  up.send = spy
  C.queue_upload("rlog", ["synthroute-a--3"])
  r = run(up, clock, 10, until="done")
  assert "done" in r and seen_lock == [True]
  assert len(st.done) == 1
  (data,) = st.done.values()
  import zstandard as zstd
  raw = zstd.ZstdDecompressor().decompress(data, max_output_size=1 << 26)
  assert synth.SYN_VIN.encode() not in raw and synth.SYN_VIN[:7].encode() not in raw
  assert synth.SYN_DONGLE.encode() not in raw
  from openpilot.cereal import log
  kinds = [e.which() for e in log.Event.read_multiple_bytes(raw)]
  assert "gpsLocationExternal" not in kinds and kinds.count("can") == 200
  (u,) = st.uploads.values()
  assert u["kind"] == "rlog" and u["meta"]["scrubbed"] is True and u["meta"]["segment"] == 3
  assert "synthroute-a" not in json.dumps(u["meta"]) and "synthroute" not in json.dumps(u["meta"])   # no route name sent
  assert not (d / C.UPLOAD_LOCK).exists()
  assert not C.staging_dir().exists() or not any(C.staging_dir().iterdir())
  assert C.read_status()["state"] == "done"


def test_resume_after_dropped_chunk_does_not_resend(env, monkeypatch):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0, n_can=40000)
  monkeypatch.setattr(U, "CHUNK_SIZE", 64 * 1024)
  up, clock = make()
  link(up, clock)
  st.fail_chunk_once = 2
  C.queue_upload("all_rlogs")
  r = run(up, clock, 20, until="done")
  assert "wait" in r and r[-1] == "done"
  (u,) = st.uploads.values()
  n_chunks = -(-u["size"] // u["chunk"])
  assert n_chunks >= 4
  assert st.chunk_posts == n_chunks + 1          # one dropped chunk is re-sent, nothing else
  (data,) = st.done.values()
  assert hashlib.sha256(data).hexdigest() == u["key"][1]


def test_pause_and_cancel(env, monkeypatch):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  synth.write_segment(tmp / "realdata", "synthroute-a", 1)
  up, clock = make()
  link(up, clock)
  C.queue_upload("all_rlogs")
  C.request_pause(True)
  assert run(up, clock, 3) == ["paused"] * 3 and not st.uploads
  C.request_pause(False)
  up.step()                       # scrub + send the first segment
  C.request_cancel()
  assert up.step() == "cancelled"
  assert not C.queue_path().exists() and not C.journal_path().exists()
  assert not any((tmp / "realdata").rglob(C.UPLOAD_LOCK))
  assert C.read_status()["state"] == "cancelled"


def test_privacy_failure_is_never_uploaded(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  up, clock = make(scrub=lambda a: {"ok": False, "hits": ["vin_regex"]})
  link(up, clock)
  C.queue_upload("all_rlogs")
  r = run(up, clock, 5, until="done")
  assert r[-1] == "done" and not st.uploads
  assert "1 not sent" in C.read_status()["message"]


def test_revoked_device_stops(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  up, clock = make()
  link(up, clock)
  st.tokens.clear()                # server revoked the device
  C.queue_upload("all_rlogs")
  r = run(up, clock, 3)
  assert "stop" in r and "not linked" in C.read_status()["message"]


def test_errorlogs_scrubbed(env):
  tmp, st = env
  e = tmp / "error_logs"
  e.mkdir()
  (e / (STAMP.format("00") + ".log")).write_text(
    f"Traceback\n  File \"/data/openpilot/x.py\"\nValueError: vin {synth.SYN_VIN} at {synth.SYN_LAT}, {synth.SYN_LON} from 192.168.1.20\n")
  up, clock = make()
  link(up, clock)
  C.queue_upload("errorlogs")
  r = run(up, clock, 6, until="done")
  assert r[-1] == "done"
  (data,) = st.done.values()
  import io, tarfile, zstandard as zstd
  tar = tarfile.open(fileobj=io.BytesIO(zstd.ZstdDecompressor().decompress(data, max_output_size=1 << 24)))
  (m,) = tar.getmembers()
  text = tar.extractfile(m).read().decode()
  assert synth.SYN_VIN not in text and str(synth.SYN_LAT) not in text and "192.168.1.20" not in text
  assert "Traceback" in text and m.name.endswith("_error_" + STAMP.format("00") + ".log")


def test_unlink_removes_token(env):
  tmp, st = env
  up, clock = make()
  link(up, clock)
  C.request_unlink()
  assert up.step() == "unlink"
  assert not C.token_path().exists() and C.linked() is None and not st.tokens


def test_deleter_skips_segment_being_uploaded(env, monkeypatch):
  tmp, st = env
  from openpilot.system.loggerd import deleter
  root = tmp / "realdata"
  a = synth.write_segment(root, "synthroute-a", 0)
  b = synth.write_segment(root, "synthroute-a", 1)
  monkeypatch.setenv("LOG_ROOT", str(root))
  monkeypatch.setattr(deleter, "get_available_bytes", lambda default=None: 0)
  monkeypatch.setattr(deleter, "get_available_percent", lambda default=None: 0)
  up, _ = make()
  assert up.lock("synthroute-a--0")
  deleter.deleter_step()
  assert a.exists() and not b.exists()


def test_scrub_child_process_runs(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute-a", 0)
  res = U.run_scrub_child(["rlog", str(tmp / "realdata/synthroute-a--0/rlog.zst"), str(tmp / "out")])
  assert res["ok"] is True and res["events"] == 204 and Path(res["output"]).is_file()
  assert synth.SYN_VIN not in json.dumps(res)


def test_network_from_device_state():
  class DS:
    def __init__(self, t, m):
      self.networkType, self.networkMetered = t, m
  assert U.network_ok_from_device_state(None)[0] is False
  assert U.network_ok_from_device_state(DS("wifi", False))[0] is True
  assert U.network_ok_from_device_state(DS("ethernet", False))[0] is True
  assert U.network_ok_from_device_state(DS("wifi", True))[0] is False        # metered hotspot
  for t in ("cell4G", "cell5G", "none"):
    assert U.network_ok_from_device_state(DS(t, False))[0] is False


def test_client_refuses_other_hosts(monkeypatch):
  from openpilot.system.bogpilot.log_upload import client
  monkeypatch.delenv("BOGPILOT_UPLOAD_TEST_URL", raising=False)
  assert client.base_url() == "https://realdata.bogpilot.app/v1"
  for bad in ("http://example.com/v1", "https://realdata.bogpilot.app.evil.example/v1", "ftp://127.0.0.1/v1"):
    monkeypatch.setenv("BOGPILOT_UPLOAD_TEST_URL", bad)
    with pytest.raises(client.UploadError):
      client.base_url()


def test_client_does_not_follow_redirects(env):
  import threading
  from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
  from openpilot.system.bogpilot.log_upload import client
  class R(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
      self.send_response(302); self.send_header("Location", "http://example.com/steal"); self.send_header("Content-Length", "0"); self.end_headers()
  srv = fake_server.QuickServer(("127.0.0.1", 0), R)
  threading.Thread(target=srv.serve_forever, daemon=True).start()
  os.environ["BOGPILOT_UPLOAD_TEST_URL"] = f"http://127.0.0.1:{srv.server_address[1]}/v1"
  try:
    with pytest.raises(client.UploadError) as ei:
      client.Client("t" * 40).complete("abcdef12")
    assert ei.value.status == 302
  finally:
    srv.shutdown()
