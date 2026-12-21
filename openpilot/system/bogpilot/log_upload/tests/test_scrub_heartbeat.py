"""Verify uploaderd keeps status.json fresh during long scrubs so hardwared holds big cores online."""
import json
import os
import time
from pathlib import Path

from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import uploaderd as U


def test_sync_prepare_heartbeat_refreshes_status_mtime(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_UPLOAD_ROOT", str(tmp_path / "up"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(tmp_path / "status.json"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_LOG_ROOT", str(tmp_path / "realdata"))
  monkeypatch.setenv("BOGPILOT_ERROR_LOGS", str(tmp_path / "err"))

  err_dir = tmp_path / "err"
  err_dir.mkdir()
  log_file = err_dir / ("--".join(("2000-01-01", "00-00-00")) + ".log")
  log_file.write_text("hello error\n", encoding="utf-8")

  seen_mtimes = []
  seen_active = []

  def slow_scrub(args):
    out_file = Path(args[1])
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_bytes(b"scrubbed")
    for _ in range(6):
      time.sleep(0.05)
      st = C.status_path()
      if st.exists():
        seen_mtimes.append(os.stat(st).st_mtime_ns)
        doc = json.loads(st.read_text(encoding="utf-8"))
        seen_active.append(doc.get("scrubbing_active"))
    return {"ok": True, "output": str(out_file), "elapsed_s": 0.3}

  up = U.Uploader(scrub=slow_scrub, scrub_workers=1, min_free=0, heartbeat_s=0.05)
  job = {"id": "job1", "items": [{"type": "errorlogs", "files": [str(log_file)], "state": "pending"}]}
  up._job = job
  assert up.prepare(job, 0, job["items"][0]) is True

  assert len(set(seen_mtimes)) >= 3, f"expected repeated mtime refreshes during scrub, got {seen_mtimes}"
  assert seen_active and all(seen_active), f"expected scrubbing_active=True during scrub, got {seen_active}"

  final_doc = json.loads(C.status_path().read_text(encoding="utf-8"))
  assert final_doc.get("scrubbing_active") is False


def test_send_heartbeat_keeps_status_fresh_while_bg_scrub_runs(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_UPLOAD_ROOT", str(tmp_path / "up"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(tmp_path / "status.json"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_LOG_ROOT", str(tmp_path / "realdata"))

  staged = tmp_path / "staged.zst"
  staged.write_bytes(b"x" * 1024)

  seen_mtimes = []
  seen_active = []

  class FakeClient:
    def init_upload(self, kind, size, sha, chunk_size, meta):
      return {"upload_id": "abcd1234", "chunk_size": 65536, "received": []}

    def put_chunk(self, up_id, n, data):
      for _ in range(5):
        time.sleep(0.05)
        st = C.status_path()
        if st.exists():
          seen_mtimes.append(os.stat(st).st_mtime_ns)
          doc = json.loads(st.read_text(encoding="utf-8"))
          seen_active.append(doc.get("scrubbing_active"))

    def complete(self, up_id):
      return {}

  class FakeBgHandle:
    t0 = time.monotonic()

    def alive(self):
      return True

    def done(self):
      return False

    def result(self):
      return None

    def stop(self):
      pass

  up = U.Uploader(client_factory=lambda tok: FakeClient(), network=lambda: (True, ""),
                  rate_cap=0, min_free=0, heartbeat_s=0.05)
  job = {"id": "job2", "items": [
    {"type": "errorlogs", "state": "staged", "staged": str(staged), "size": 1024, "sha256": "0" * 64},
    {"type": "errorlogs", "state": "pending"},
  ]}
  up._job = job
  up._bg[1] = (FakeBgHandle(), tmp_path / "bg1")
  up.set_status("uploading", "Uploading 1/2")

  assert up.send(job, 0, job["items"][0], "t" * 40) == "sent"
  assert len(set(seen_mtimes)) >= 3, f"expected heartbeat mtime refreshes during send, got {seen_mtimes}"
  assert seen_active and all(seen_active), f"expected scrubbing_active=True while bg scrub alive, got {seen_active}"

  up.stop_scrubs()
  after = json.loads(C.status_path().read_text(encoding="utf-8"))
  assert after.get("scrubbing_active") is False
