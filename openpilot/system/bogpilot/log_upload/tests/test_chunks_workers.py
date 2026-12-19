"""2 MB upload chunks (8 MB still accepted when resuming an older upload) and the per-thread status breakdown
published in status.json for the status window. Synthetic identifiers only."""
import json
import re

from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import uploaderd as U
from openpilot.system.bogpilot.log_upload.tests import synth
from openpilot.system.bogpilot.log_upload.tests.test_uploader import env, link, make, run  # noqa: F401

ROUTE = "synthroute"


def seg_name(i):
  return f"{ROUTE}--{i}"


def test_chunk_size_is_2mb_and_8mb_resume_accepted():
  assert U.CHUNK_SIZE == 2 * 1024 * 1024
  assert U.MAX_CHUNK_SIZE == 8 * 1024 * 1024


def _spy_init(up, reply_chunk=None):
  asked, used = [], []
  base = up.client_factory

  def factory(tok):
    cl = base(tok)
    orig = cl.init_upload

    def init(kind, size, sha, chunk_size, meta):
      asked.append(chunk_size)
      doc = orig(kind, size, sha, chunk_size, meta)
      if reply_chunk is not None:
        doc = dict(doc, chunk_size=reply_chunk)
      used.append(doc.get("chunk_size"))
      return doc
    cl.init_upload = init
    return cl
  up.client_factory = factory
  return asked, used


def test_requests_2mb_chunks(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=2000)
  up, clock = make()
  link(up, clock)
  asked, used = _spy_init(up)
  C.queue_upload("all_rlogs")
  assert run(up, clock, 20, until="done")[-1] == "done"
  assert asked == [2 * 1024 * 1024] and used == [2 * 1024 * 1024]
  assert st.completes == 1


def test_resumes_upload_started_with_8mb_chunks(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=2000)
  up, clock = make()
  link(up, clock)
  asked, used = _spy_init(up, reply_chunk=8 * 1024 * 1024)   # server returns the chunk size of the open upload
  C.queue_upload("all_rlogs")
  assert run(up, clock, 20, until="done")[-1] == "done"
  assert asked == [2 * 1024 * 1024] and st.completes == 1
  assert C.read_status()["state"] == "done"


def test_rejects_absurd_chunk_size(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", ROUTE, 0, n_can=2000)
  up, clock = make()
  link(up, clock)
  _spy_init(up, reply_chunk=64 * 1024 * 1024)
  C.queue_upload("all_rlogs")
  run(up, clock, 3)
  assert st.completes == 0


def test_workers_breakdown_is_published_and_private(env):
  tmp, st = env
  for i in range(3):
    synth.write_segment(tmp / "realdata", ROUTE, i, n_can=6000 + i)
  up, clock = make()
  link(up, clock)
  snaps = []
  orig = up.set_status

  def spy(state, message="", **kw):
    orig(state, message, **kw)
    snaps.append(json.loads(json.dumps(C.read_status())))
  up.set_status = spy
  C.queue_upload("all_rlogs")
  assert run(up, clock, 30, until="done")[-1] == "done"
  assert snaps and all(isinstance(s.get("workers"), dict) for s in snaps)
  ups = [s["workers"]["upload"] for s in snaps if s.get("state") == "uploading"]
  assert ups
  assert any(re.fullmatch(r"Uploading chunk \d+/\d+", u["step"]) for u in ups), [u["step"] for u in ups]
  for u in ups:
    assert re.fullmatch(r"Seg \d/\d", u["label"])
    assert u["chunks"] >= 1 and 0 <= u["chunk"] <= u["chunks"]
  assert any("Mbps" in u.get("rate", "") or "kbps" in u.get("rate", "") for u in ups)
  done = C.read_status()
  assert done["workers"]["upload"]["step"] == "Done"
  blob = json.dumps(snaps)
  assert ROUTE not in blob and "rlog" not in blob.replace("all_rlogs", "")
  for s in snaps:
    for w in s["workers"]["prep"]:
      assert w["step"] in ("Idle", "Preparing", "Ready")
      assert "label" not in w or re.fullmatch(r"Seg \d/\d", w["label"])


def test_workers_payload_idle_and_prep_slots(env):
  up, clock = make()
  p = up.workers_payload()
  assert p["upload"] == {"step": "Idle"}
  assert p["prep"] and all(w["step"] == "Idle" for w in p["prep"])
  job = {"id": "j", "kind": "all_rlogs", "items": [{"type": "rlog", "segment": seg_name(i), "state": "pending"} for i in range(5)]}
  up._job = job

  class H:
    t0 = 0.0

    def __init__(self, done):
      self._d = done

    def done(self):
      return self._d
  up._bg = {1: (H(False), None), 3: (H(True), None)}
  up._set_up("Uploading chunk 2/5", 0, job, chunk=2, chunks=5)
  p = up.workers_payload()
  assert p["upload"]["label"] == "Seg 1/5" and p["upload"]["chunk"] == 2 and p["upload"]["total"] == 5
  steps = {w["worker"]: w for w in p["prep"]}
  labels = sorted(w.get("label", "") + ":" + w["step"] for w in p["prep"])
  assert "Seg 2/5:Preparing" in labels and "Seg 4/5:Ready" in labels
  assert len(steps) == len(p["prep"])
  assert ROUTE not in json.dumps(p)
  # worker numbers stay stable while the same items are prepared
  first = {w.get("label"): w["worker"] for w in p["prep"] if w.get("label")}
  again = {w.get("label"): w["worker"] for w in up.workers_payload()["prep"] if w.get("label")}
  assert first == again
  up._bg = {}


def test_uploaderd_import_and_idle_status_in_fresh_process(env):
  # Regression: uploaderd must import cleanly in a fresh Python process and publish idle status.json.
  import os
  import subprocess
  import sys
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L

  code = (
    "from openpilot.system.bogpilot.log_upload import uploaderd as U; "
    "up = U.Uploader(network=lambda: (True, '')); "
    "up.release_stale_locks(); "
    "up.set_status('idle', '')"
  )
  proc = subprocess.run([sys.executable, "-c", code], env=os.environ.copy(), capture_output=True, text=True, timeout=30)
  assert proc.returncode == 0, proc.stderr
  st = C.read_status()
  assert st and st["state"] == "idle"
  assert isinstance(st.get("workers"), dict)
  assert L.status_text(st) == "Ready"
