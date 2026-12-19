#!/usr/bin/env python3
"""BogPilot log upload process ("bogpilot_log_uploadd"). Separate from the comma uploader (system/loggerd/uploader.py).

The manager starts it only while offroad AND Developer > Log Upload is on (common.manager_condition), and stops it
the moment the car turns on, so it never runs next to the driving processes. It also runs at nice 19 / idle I/O,
writes no Params (status goes to a small file in /dev/shm). Items are uploaded one at a time, in order; while one
item uploads, the next items are scrubbed ahead in up to SCRUB_WORKERS child processes (offroad only, like the rest
of this process). The scrub children are stopped when the job is cancelled or unlinked and when this process gets
SIGINT/SIGTERM (the manager stopping it when the car turns on) or is killed (PR_SET_PDEATHSIG).

Per item: lock the segment (deleter.py skips dirs with a *.lock) -> scrub in a child process -> sha256 ->
init upload -> 2 MB chunks (the server reports chunks it already has, so a reboot, Wi-Fi drop or car start
resumes) -> complete -> unlock and drop the staging copy. Nothing is sent unless the user queued it.
"""
from __future__ import annotations

import atexit
import contextlib
import hashlib
import hmac
import json
import os
import signal
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from openpilot.system.bogpilot.log_upload import common as C

CHUNK_SIZE = 2 * 1024 * 1024      # requested chunk: a 2 MB request finishes well inside the 60 s HTTP timeout on slow uplinks
MAX_CHUNK_SIZE = 8 * 1024 * 1024  # largest chunk accepted from the server (an upload started with 8 MB chunks resumes with 8 MB)
RATE_CAP_BPS = 2 * 1024 * 1024
MIN_FREE_BYTES = 6 * 1024 ** 3          # above deleter.py's 5 GB floor
SCRUB_TIMEOUT_S = 1800
ITEM_GIVE_UP_S = 24 * 3600
BACKOFF_S = (5, 15, 30, 60, 120, 300, 600)
ID_RE = re.compile(r"\A[A-Za-z0-9]{8,64}\Z")
TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{32,128}\Z")
WIFI_TYPES = ("wifi", "ethernet")
SCRUB_WORKERS = max(1, min(4, os.cpu_count() or 1))   # max scrub child processes at once (~190 MB RSS each)
SCRUB_POLL_S = 0.1
SCRUB_HEARTBEAT_S = 10.0   # refresh status.json mtime during long scrubs for hardwared big-core boost


def _now() -> float:
  return time.time()


def build_id() -> str:
  try:
    from openpilot.common.version import get_build_metadata
    return (get_build_metadata().openpilot.git_commit or "")[:9]
  except Exception:
    return ""


def car_profile() -> str:
  try:
    from openpilot.common.params import Params
    from openpilot.cereal import car
    raw = Params().get("CarParamsPersistent")
    if raw:
      with car.CarParams.from_bytes(raw) as cp:
        return str(cp.carFingerprint)[:40]
  except Exception:
    pass
  return "unknown"


def safe_error(text) -> str:
  """Short, privacy-safe failure reason for the status screen: plain ASCII words, no paths, addresses or tokens."""
  s = " ".join(str(text or "").split())
  s = re.sub(r"\S*/\S*", "<path>", s)                                  # anything with a slash (paths, URLs)
  s = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", "<redacted>", s)      # e-mail / SSH remote shapes
  s = re.sub(r"[A-Za-z0-9_-]{24,}", "<redacted>", s)                    # tokens, hashes, ids
  s = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in s)
  return s[:80].strip()


def sha256_file(p: Path) -> str:
  h = hashlib.sha256()
  with open(p, "rb") as f:
    for b in iter(lambda: f.read(1 << 20), b""):
      h.update(b)
  return h.hexdigest()


def network_ok_from_device_state(ds) -> tuple[bool, str]:
  """Wi-Fi (or Ethernet) and not metered. Anything else, including no deviceState yet, waits."""
  if ds is None:
    return False, "Waiting for Wi-Fi"
  try:
    t = str(ds.networkType)
    metered = bool(ds.networkMetered)
  except Exception:
    return False, "Waiting for Wi-Fi"
  if t not in WIFI_TYPES or metered:
    return False, "Waiting for Wi-Fi (cellular is not used)"
  return True, ""


def _child_setup(parent_pid: int) -> None:
  """In the scrub child before exec: die if the uploader dies (even on SIGKILL), and stay low priority.

  The parent is gone if our parent pid is no longer the uploader's pid (re-parented to init or a subreaper).
  Comparing with the saved pid also works when the uploader itself is PID 1 (container without an init),
  where the old 'getppid() == 1' check made every scrub exit."""
  try:
    import ctypes
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL, 0, 0, 0)   # PR_SET_PDEATHSIG
    if os.getppid() != parent_pid:
      os._exit(1)
  except Exception:
    pass
  try:
    os.nice(19)
  except OSError:
    pass


def _parse_scrub_output(stdout: str | None, returncode: int | None) -> dict:
  for line in reversed((stdout or "").strip().splitlines()):
    try:
      doc = json.loads(line)
      if isinstance(doc, dict):
        return doc
    except ValueError:
      continue
  return {"ok": False, "error": f"scrub failed rc={returncode}"}


def run_scrub_child(args: list[str]) -> dict:
  cmd = [sys.executable, "-m", "openpilot.system.bogpilot.log_upload.scrub", *args]
  parent_pid = os.getpid()
  try:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=SCRUB_TIMEOUT_S,
                       preexec_fn=lambda: _child_setup(parent_pid))
  except subprocess.TimeoutExpired:
    return {"ok": False, "error": "scrub timed out"}
  return _parse_scrub_output(p.stdout, p.returncode)


class ScrubHandle:
  """A scrub running in the background: either a child process (the real scrub) or a thread (an injected scrub,
  used by tests). result() returns the scrub's JSON dict once done, else None."""

  def __init__(self, args: list[str], scrub):
    self.t0 = time.monotonic()
    self.proc: subprocess.Popen | None = None
    self.thread = None
    self._res: dict | None = None
    self._collected = False
    if scrub is run_scrub_child:
      cmd = [sys.executable, "-m", "openpilot.system.bogpilot.log_upload.scrub", *args]
      parent_pid = os.getpid()
      self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                   preexec_fn=lambda: _child_setup(parent_pid))
    else:
      import threading
      def target():
        try:
          self._res = scrub(args)
        except Exception as e:   # a crashing scrub is a failed item, not a crashed uploader
          self._res = {"ok": False, "error": f"scrub failed: {type(e).__name__}"}
      self.thread = threading.Thread(target=target, daemon=True)
      self.thread.start()

  def done(self) -> bool:
    if self.proc is not None:
      return self.proc.poll() is not None
    return not self.thread.is_alive()

  def result(self) -> dict | None:
    if self._collected:
      return self._res
    if not self.done():
      if time.monotonic() - self.t0 > SCRUB_TIMEOUT_S:
        self.stop()
        return {"ok": False, "error": "scrub timed out"}
      return None
    if self.proc is not None:
      out, _ = self.proc.communicate()
      self._res = _parse_scrub_output(out, self.proc.returncode)
    elif not isinstance(self._res, dict):
      self._res = {"ok": False, "error": "scrub failed"}
    self._collected = True
    return self._res

  def alive(self) -> bool:
    return not self.done()

  def stop(self) -> None:
    if self.proc is None:
      return
    if self.proc.poll() is None:
      self.proc.terminate()
      try:
        self.proc.wait(timeout=3)
      except subprocess.TimeoutExpired:
        self.proc.kill()
        self.proc.wait()
    if not self._collected:
      try:
        out, _ = self.proc.communicate(timeout=1)
      except Exception:
        out = ""
      self._res = _parse_scrub_output(out, self.proc.returncode)
      self._collected = True


class Uploader:
  def __init__(self, client_factory=None, network=None, scrub=run_scrub_child, clock=_now, sleep=time.sleep,
               rate_cap=RATE_CAP_BPS, min_free=MIN_FREE_BYTES, scrub_workers=SCRUB_WORKERS,
               heartbeat_s=SCRUB_HEARTBEAT_S):
    from openpilot.system.bogpilot.log_upload import client as client_mod
    self.client_mod = client_mod
    self.client_factory = client_factory or (lambda token: client_mod.Client(token))
    self.network = network or (lambda: (False, "Waiting for Wi-Fi"))
    self.scrub = scrub
    self.clock = clock
    self.sleep = sleep
    self.rate_cap = rate_cap
    self.min_free = min_free
    self.scrub_workers = max(1, int(scrub_workers))
    self._bg: dict[int, tuple[ScrubHandle, Path]] = {}   # item index -> (running scrub, its staging dir)
    self._bg_job = None
    self.status: dict = {"state": "idle", "message": ""}
    self.retry_at = 0.0
    self.fail_count = 0
    self._build = None
    self._profile = None
    self._rate_bps: float | None = None    # EWMA of effective upload speed over chunk sends (incl. rate-cap pacing)
    # per-thread breakdown for the status window (status.json "workers"): generic labels only, never segment names
    self._job: dict | None = None
    self._up: dict = {"step": "Idle"}
    self._bg_worker: dict[int, int] = {}   # item index -> prep worker number (stable while that item is prepared)
    self._sync_prep: tuple[int, float] | None = None   # (item index, monotonic start) while prepared on this thread
    self._last_workers_pub = 0.0
    self.heartbeat_s = max(0.01, float(heartbeat_s))
    self._status_lock = threading.Lock()

  # ------------------------------------------------------------ per-thread status (status window)
  def _label(self, job: dict | None, idx: int) -> str:
    """Generic, privacy-safe item label: 'Seg 3/20' (position in this job), or 'Error logs'."""
    items = (job or {}).get("items") or []
    if 0 <= idx < len(items) and items[idx].get("type") == "errorlogs":
      return "Error logs"
    return f"Seg {idx + 1}/{len(items)}" if items else f"Seg {idx + 1}"

  def _set_up(self, step: str, idx: int | None = None, job: dict | None = None, **kw) -> None:
    d: dict = {"step": step}
    if idx is not None:
      d.update(item=idx + 1, label=self._label(job if job is not None else self._job, idx))
    for k in ("chunk", "chunks", "note"):
      if k in kw and kw[k] is not None:
        d[k] = kw[k]
      elif k in self._up and idx is not None and self._up.get("item") == idx + 1 and k != "note":
        d[k] = self._up[k]   # keep chunk progress across Paused / Waiting / Retrying of the same item
    self._up = d

  def _worker_no(self, idx: int) -> int:
    if idx in self._bg_worker:
      return self._bg_worker[idx]
    used = set(self._bg_worker.values())
    n = next(i for i in range(1, self.scrub_workers + 2) if i not in used)
    self._bg_worker[idx] = n
    return n

  def workers_payload(self) -> dict:
    """Lightweight per-thread breakdown for the status window: the upload thread and each prep worker, with generic
    labels ('Seg 3/20') and step names only. Never contains segment / route names, ids or tokens."""
    try:
      job = self._job
      items = (job or {}).get("items") or []
      total = len(items)
      up = dict(self._up)
      if items:
        up["queued"] = sum(1 for i in items if i.get("state") == "staged")
      if total:
        up["total"] = total
      if self._rate_bps:
        up["rate_bps"] = int(self._rate_bps)
        up["rate"] = C.fmt_rate(self._rate_bps)
      prep: dict[int, dict] = {}
      now = time.monotonic()
      live = set(self._bg)
      self._bg_worker = {i: w for i, w in self._bg_worker.items() if i in live}
      for idx, (h, _out) in sorted(self._bg.items()):
        w = self._worker_no(idx)
        step = "Ready" if h.done() else "Preparing"
        prep[w] = {"worker": w, "step": step, "item": idx + 1, "total": total, "label": self._label(job, idx),
                   "elapsed_s": int(max(0.0, now - h.t0))}
      if self._sync_prep is not None:
        idx, t0 = self._sync_prep
        prep[1] = {"worker": 1, "step": "Preparing", "item": idx + 1, "total": total, "label": self._label(job, idx),
                   "elapsed_s": int(max(0.0, now - t0))}
      n_workers = 1 if self.scrub_workers <= 1 or self.scrub is not run_scrub_child else self.scrub_workers
      rows = []
      for w in range(1, max(n_workers, max(prep, default=0)) + 1):
        rows.append(prep.get(w, {"worker": w, "step": "Idle"}))
      return {"upload": up, "prep": rows}
    except Exception:
      return {"upload": {"step": "Idle"}, "prep": []}

  def has_active_scrub(self) -> bool:
    """True while either a synchronous scrub or at least one background scrub child is running."""
    return self._sync_prep is not None or self.running_scrubs() > 0

  @contextlib.contextmanager
  def _scrub_heartbeat(self):
    """Keep status.json fresh while a blocking scrub or chunk upload runs alongside active scrubs."""
    stop = threading.Event()
    def beat():
      while not stop.wait(self.heartbeat_s):
        if self.has_active_scrub():
          self.publish_workers(force=True)
    th = threading.Thread(target=beat, name="bogpilot-scrub-heartbeat", daemon=True)
    th.start()
    try:
      yield
    finally:
      stop.set()
      th.join(timeout=1.0)

  def publish_workers(self, force: bool = False) -> None:
    """Refresh only the per-thread breakdown in status.json (at most every 0.5 s unless forced)."""
    with self._status_lock:
      now = time.monotonic()
      if not force and now - self._last_workers_pub < 0.5:
        return
      self._last_workers_pub = now
      if not self.status:
        return
      self.status["t"] = int(self.clock())
      self.status["scrubbing_active"] = self.has_active_scrub()
      self.status["workers"] = self.workers_payload()
      try:
        C.write_json_atomic(C.status_path(), self.status, mode=0o644)
      except OSError:
        pass

  # ------------------------------------------------------------ status / small helpers
  def set_status(self, state: str, message: str = "", **kw) -> None:
    with self._status_lock:
      dev = C.linked()
      self.status = {"state": state, "message": message, "linked": dev is not None,
                     "label": (dev or {}).get("label", ""), "t": int(self.clock()),
                     "scrubbing_active": self.has_active_scrub(), **kw}
      self.status["workers"] = self.workers_payload()
      try:
        C.write_json_atomic(C.status_path(), self.status, mode=0o644)
      except OSError:
        pass

  def token(self) -> str | None:
    try:
      fd = os.open(C.token_path(), os.O_RDONLY | os.O_NOFOLLOW)
      with os.fdopen(fd) as f:
        t = f.read(256).strip()
      return t if TOKEN_RE.match(t) else None
    except OSError:
      return None

  def _backoff(self) -> None:
    self.retry_at = self.clock() + BACKOFF_S[min(self.fail_count, len(BACKOFF_S) - 1)]
    self.fail_count += 1

  def build(self) -> str:
    if self._build is None:
      self._build = build_id()
    return self._build

  def profile(self) -> str:
    if self._profile is None:
      self._profile = car_profile()
    return self._profile

  # ------------------------------------------------------------ link / unlink
  def handle_unlink(self) -> bool:
    if not C.unlink_request_path().exists():
      return False
    tok = self.token()
    ok, _ = self.network()
    if tok and ok:
      try:
        self.client_factory(tok).unenroll()
      except self.client_mod.UploadError:
        pass   # local unlink still happens; the device can also be revoked on the server
    self.clear_job(cancel_remote=False)
    C.remove_quiet(C.token_path())
    C.remove_quiet(C.device_path())
    C.clear_uploaded()   # a new link gets a new token; the server check rebuilds what is already uploaded
    C.remove_quiet(C.unlink_request_path())
    self.set_status("idle", "Unlinked")
    return True

  def handle_link(self) -> bool:
    req = C.read_json(C.link_request_path())
    if req is None:
      return False
    code = C.normalize_invite(str(req.get("invite_code", ""))) if isinstance(req, dict) else None
    if code is None:
      C.remove_quiet(C.link_request_path())
      self.set_status("idle", "Invite code format is wrong")
      return True
    ok, why = self.network()
    if not ok:
      self.set_status("waiting_network", why)
      return True
    if self.clock() < self.retry_at:
      return True
    try:
      doc = self.client_factory(None).enroll(code, self.build(), self.profile())
    except self.client_mod.UploadError as e:
      if e.retry:
        self._backoff()
        self.set_status("linking", "Server not reachable, retrying")
      else:
        C.remove_quiet(C.link_request_path())
        self.set_status("idle", "Invite code not accepted" if e.status in (400, 403, 404, 409, 410) else str(e))
      return True
    tok, dev_id = str(doc.get("token", "")), str(doc.get("device_id", ""))
    if not TOKEN_RE.match(tok) or not ID_RE.match(dev_id):
      C.remove_quiet(C.link_request_path())
      self.set_status("idle", "Server reply was not valid")
      return True
    C.upload_root().mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = C.token_path().with_name(".device_token.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
      f.write(tok)
    os.replace(tmp, C.token_path())
    label = re.sub(r"[^A-Za-z0-9 _.-]", "", str(doc.get("label", "")))[:40]
    C.write_json_atomic(C.device_path(), {"device_id": dev_id, "label": label, "linked_at": int(self.clock())})
    C.remove_quiet(C.link_request_path())
    self.fail_count = 0
    self.set_status("idle", "Linked")
    return True

  # ------------------------------------------------------------ job state
  def load_job(self) -> dict | None:
    q = C.read_json(C.queue_path())
    j = C.read_json(C.journal_path())
    if isinstance(q, dict) and (not isinstance(j, dict) or j.get("id") != q.get("id")):
      j = self.expand(q)
      C.write_json_atomic(C.journal_path(), j)
    j = j if isinstance(j, dict) and j.get("items") is not None else None
    self._job = j
    return j

  def expand(self, q: dict) -> dict:
    kind = q.get("kind")
    items = []
    already = 0
    if kind == "errorlogs":
      logs = C.list_error_logs()
      if logs:
        items.append({"type": "errorlogs", "files": [e.path for e in logs], "state": "pending"})
    elif kind in ("all_rlogs", "rlog"):
      segs = {s.name: s for s in C.list_segments()}
      names = list(segs) if kind == "all_rlogs" else [n for n in q.get("segments", []) if n in segs]
      ledger = C.load_uploaded() if kind == "all_rlogs" else {}
      on_server = self.server_uploaded() if kind == "all_rlogs" else None
      token = self.token() if on_server else None
      backfill = []
      for n in names:
        s = segs[n]
        if kind == "all_rlogs":
          # an explicit single-segment pick (kind "rlog") is never skipped: the user asked for that segment
          if C.already_uploaded(ledger, n, s.size, s.end_time):
            already += 1
            continue
          if on_server is not None and token and not C.changed_since_upload(ledger, n, s.size, s.end_time):
            key = (hmac.new(token.encode(), s.route.encode(), hashlib.sha256).hexdigest()[:16], s.number)
            if key in on_server:
              already += 1
              backfill.append((n, s.size, s.end_time))
              continue
        items.append({"type": "rlog", "segment": n, "rlog": s.rlog, "state": "pending",
                      "src_size": s.size, "src_mtime": s.end_time})
      C.record_uploaded(backfill, self.clock())
    self._rate_bps = None
    return {"id": q.get("id"), "kind": kind, "items": items, "already_uploaded": already,
            "created": q.get("created", int(self.clock()))}

  def server_uploaded(self) -> set[tuple[str, int]] | None:
    """(route_key, segment) pairs this device already completed on the server, or None if unknown.

    Needs a token and a usable network. An older server without GET /v1/uploads (404/405), a network error or
    any other failure just means None: the local ledger is used and the upload is never blocked."""
    token = self.token()
    if not token:
      return None
    try:
      ok, _ = self.network()
      if not ok:
        return None
      doc = self.client_factory(token).list_uploads()
    except Exception:
      return None   # nothing from the error is logged or shown (it could not contain secrets, but keep it quiet)
    ups = doc.get("uploads") if isinstance(doc, dict) else None
    if not isinstance(ups, list):
      return None
    out: set[tuple[str, int]] = set()
    for u in ups[:C.LEDGER_MAX * 2]:
      if isinstance(u, dict) and isinstance(u.get("route_key"), str) and isinstance(u.get("segment"), int) \
          and not isinstance(u.get("segment"), bool):
        out.add((u["route_key"], u["segment"]))
    return out

  def save_job(self, job: dict) -> None:
    C.write_json_atomic(C.journal_path(), job)

  def clear_job(self, cancel_remote: bool = True) -> None:
    self.stop_scrubs()
    self._job = None
    job = C.read_json(C.journal_path())
    tok = self.token()
    if isinstance(job, dict):
      for it in job.get("items", []):
        if cancel_remote and tok and it.get("upload_id") and it.get("state") not in ("done", "failed"):
          try:
            self.client_factory(tok).cancel(it["upload_id"])
          except self.client_mod.UploadError:
            pass
        if it.get("type") == "rlog":
          self.unlock(it["segment"])
    shutil.rmtree(C.staging_dir(), ignore_errors=True)
    for p in (C.queue_path(), C.journal_path(), C.cancel_path(), C.pause_path()):
      C.remove_quiet(p)

  def lock(self, segment: str) -> bool:
    d = C.log_root() / segment
    if not d.is_dir() or d.is_symlink():
      return False
    try:
      C.touch(d / C.UPLOAD_LOCK)
      return True
    except OSError:
      return False

  def unlock(self, segment: str) -> None:
    if C.SEGMENT_RE.match(segment or ""):
      C.remove_quiet(C.log_root() / segment / C.UPLOAD_LOCK)

  def release_stale_locks(self) -> None:
    for s in C.list_segments():
      C.remove_quiet(C.log_root() / s.name / C.UPLOAD_LOCK)

  def summary(self, job: dict) -> dict:
    items = job.get("items", [])
    return {"job_kind": job.get("kind"), "items_total": len(items),
            "items_done": sum(1 for i in items if i.get("state") == "done"),
            "items_failed": sum(1 for i in items if i.get("state") in ("failed", "skipped"))}

  # ------------------------------------------------------------ one item
  def prepare(self, job: dict, idx: int, it: dict) -> bool:
    """Scrub into staging. Returns True when the item is staged (or finished as failed/skipped)."""
    stage = C.staging_dir()
    stage.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(stage).free < self.min_free:
      self.set_status("waiting", "Not enough free storage to prepare the upload", **self.summary(job))
      return False
    out = stage / f"{idx:05d}"
    shutil.rmtree(out, ignore_errors=True)
    if it["type"] == "rlog":
      if not self.lock(it["segment"]):
        it.update(state="skipped", error="drive was deleted")
        return True
      self.set_status("scrubbing", f"Removing personal data {idx + 1}/{len(job['items'])}", **self.summary(job))
      args = ["rlog", str(C.log_root() / it["segment"] / it["rlog"]), str(out)]
    else:
      self.set_status("scrubbing", "Removing personal data from error logs", **self.summary(job))
      args = ["errorlogs", str(out / "errorlogs.tar.zst"), *it["files"]]
    self._sync_prep = (idx, time.monotonic())
    self.publish_workers(force=True)
    try:
      with self._scrub_heartbeat():
        res = self.scrub(args)
    finally:
      self._sync_prep = None
      self.publish_workers(force=True)
    self.apply_scrub(it, out, res)
    return True

  def apply_scrub(self, it: dict, out: Path, res: dict) -> None:
    """Record a finished scrub: staged, or failed (privacy check, scrub error, missing output)."""
    if not res.get("ok"):
      it.update(state="failed", error="privacy check did not pass" if res.get("hits") else str(res.get("error", "scrub failed"))[:120])
      self.unlock(it.get("segment", ""))
      return
    p = Path(str(res.get("output", "")))
    if not p.is_file() or out not in p.parents:
      it.update(state="failed", error="scrub output missing")
      return
    it.update(state="staged", staged=str(p), size=p.stat().st_size, sha256=sha256_file(p), scrub_s=res.get("elapsed_s"))

  # ------------------------------------------------------------ background scrub-ahead
  def stop_scrubs(self) -> None:
    """Stop every running background scrub and drop its partial staging dir. Safe to call any time."""
    bg, self._bg = self._bg, {}
    self._bg_job = None
    self._bg_worker = {}
    for h, out in bg.values():
      h.stop()
      shutil.rmtree(out, ignore_errors=True)
    if self.status.get("scrubbing_active"):
      self.publish_workers(force=True)

  def running_scrubs(self) -> int:
    return sum(1 for h, _ in self._bg.values() if h.alive())

  def harvest(self, job: dict) -> None:
    """Apply finished background scrubs to their items."""
    for idx, (h, out) in list(self._bg.items()):
      res = h.result()
      if res is None:
        continue
      del self._bg[idx]
      items = job.get("items", [])
      if idx < len(items) and items[idx].get("state") == "pending":
        self.apply_scrub(items[idx], out, res)
    if self._bg_job != job.get("id") and self._bg:
      self.stop_scrubs()

  def scrub_ahead(self, job: dict, after: int) -> None:
    """Start background scrubs for pending items after index 'after', keeping at most scrub_workers children
    running at once (the caller's own synchronous scrub counts as one when it runs)."""
    if self.scrub_workers <= 1 or self.scrub is not run_scrub_child:
      return   # injected (in-process) scrubs are not run concurrently: capnp is not thread-safe
    if self._bg and self._bg_job != job.get("id"):
      self.stop_scrubs()
    self._bg_job = job.get("id")
    stage = C.staging_dir()
    items = job.get("items", [])
    for idx in range(after + 1, len(items)):
      if len(self._bg) >= self.scrub_workers - 0:
        break
      it = items[idx]
      if it.get("state") != "pending" or idx in self._bg:
        continue
      if self.running_scrubs() >= self.scrub_workers:
        break
      stage.mkdir(parents=True, exist_ok=True, mode=0o700)
      if shutil.disk_usage(stage).free < self.min_free:
        break
      out = stage / f"{idx:05d}"
      shutil.rmtree(out, ignore_errors=True)
      if it["type"] == "rlog":
        if not self.lock(it["segment"]):
          it.update(state="skipped", error="drive was deleted")
          continue
        args = ["rlog", str(C.log_root() / it["segment"] / it["rlog"]), str(out)]
      else:
        args = ["errorlogs", str(out / "errorlogs.tar.zst"), *it["files"]]
      try:
        self._bg[idx] = (ScrubHandle(args, self.scrub), out)
      except OSError:
        break

  def wait_background(self, job: dict, idx: int) -> str:
    """Wait for the background scrub of item idx. Returns 'ok', or 'stop' if cancelled/unlinked meanwhile."""
    while idx in self._bg and self._bg[idx][0].result() is None:
      if C.cancel_path().exists() or C.unlink_request_path().exists():
        return "stop"
      self.publish_workers()
      time.sleep(SCRUB_POLL_S)
    self.harvest(job)
    return "ok"

  def meta(self, it: dict, token: str) -> dict:
    m = {"scrubbed": True, "build": self.build(), "car_profile": self.profile(), "scrub_tool": "bogpilot_rlog_sanitize"}
    if it["type"] == "rlog":
      mt = C.SEGMENT_RE.match(it["segment"])
      seg = next((s for s in C.list_segments() if s.name == it["segment"]), None)
      m.update(route_key=hmac.new(token.encode(), mt.group("route").encode(), hashlib.sha256).hexdigest()[:16],
               segment=int(mt.group("seg")), duration_s=C.SEGMENT_SECONDS,
               start_minute=int(seg.start_time // 60 * 60) if seg else 0)
    return m

  def send(self, job: dict, idx: int, it: dict, token: str) -> str:
    """Returns 'sent' (item finished, sent or failed), 'wait' (pause/network/backoff) or 'stop' (cancel or unlinked)."""
    cl = self.client_factory(token)
    kind = "rlog" if it["type"] == "rlog" else "errorlog"
    try:
      init = cl.init_upload(kind, it["size"], it["sha256"], CHUNK_SIZE, self.meta(it, token))
      up_id = str(init.get("upload_id", ""))
      if not ID_RE.match(up_id):
        raise self.client_mod.UploadError("bad upload id", 502, retry=True)
      it["upload_id"] = up_id
      chunk = int(init.get("chunk_size") or CHUNK_SIZE)
      if not 64 * 1024 <= chunk <= MAX_CHUNK_SIZE:
        raise self.client_mod.UploadError("bad chunk size", 502, retry=True)
      have = {int(n) for n in init.get("received", []) if str(n).isdigit()}
      self.save_job(job)
      n_chunks = max(1, -(-it["size"] // chunk))
      self._set_up("Uploading", idx, job, chunk=len(have), chunks=n_chunks)
      with open(it["staged"], "rb") as f:
        for n in range(n_chunks):
          if C.cancel_path().exists():
            return "stop"
          if C.pause_path().exists():
            self._set_up("Paused", idx, job)
            return "wait"
          ok, why = self.network()
          if not ok:
            self._set_up("Waiting for Wi-Fi", idx, job, note=why)
            self.set_status("waiting_network", why, **self.summary(job))
            return "wait"
          if n in have:
            continue
          self._set_up(f"Uploading chunk {n + 1}/{n_chunks}", idx, job, chunk=n, chunks=n_chunks)
          self.publish_workers()
          f.seek(n * chunk)
          data = f.read(chunk)
          t0 = time.monotonic()
          with self._scrub_heartbeat():
            cl.put_chunk(up_id, n, data)
          dt = time.monotonic() - t0
          if self.rate_cap:
            self.sleep(max(0.0, len(data) / self.rate_cap - dt))
          self._note_rate(len(data), time.monotonic() - t0)
          msg = f"Uploading {idx + 1}/{len(job['items'])}"
          extra = {}
          if self._rate_bps:
            msg += f" ({C.fmt_rate(self._rate_bps)})"
            extra["rate_bps"] = int(self._rate_bps)
          self._set_up(f"Uploading chunk {n + 1}/{n_chunks}", idx, job, chunk=n + 1, chunks=n_chunks)
          self.set_status("uploading", msg, item_progress=round((n + 1) / n_chunks, 3),
                          **extra, **self.summary(job))
      self._set_up("Verifying", idx, job, chunk=n_chunks, chunks=n_chunks)
      self.publish_workers()
      cl.complete(up_id)
    except self.client_mod.UploadError as e:
      if e.status == 401:
        self._set_up("Error", idx, job, note="This device is not linked (or was revoked)")
        self.set_status("error", "This device is not linked (or was revoked)", **self.summary(job))
        return "stop"
      if e.retry and self.clock() - it.setdefault("first_try", int(self.clock())) < ITEM_GIVE_UP_S:
        self._backoff()
        self._set_up("Retrying", idx, job, note="Server not reachable, retrying")
        self.set_status("waiting", "Server not reachable, retrying", **self.summary(job))
        return "wait"
      it.update(state="failed", error=str(e)[:120])
      self._set_up("Error", idx, job, note=safe_error(str(e)))
      self.finish_item(it)
      return "sent"
    it["state"] = "done"
    self._set_up("Done", idx, job)
    self.fail_count = 0
    if it.get("type") == "rlog":
      self.record_uploaded(it)
    self.finish_item(it)
    return "sent"

  def _note_rate(self, nbytes: int, secs: float) -> None:
    """Effective speed of one chunk (bytes / time from send start until pacing sleep ended), smoothed by EWMA."""
    if nbytes <= 0 or secs <= 0:
      return
    inst = nbytes / secs
    self._rate_bps = inst if self._rate_bps is None else 0.3 * inst + 0.7 * self._rate_bps

  def record_uploaded(self, it: dict) -> None:
    """Remember a finished rlog segment (raw size + mtime as queued) in uploaded.json."""
    name = it.get("segment", "")
    if not C.SEGMENT_RE.match(name or ""):
      return
    size, mtime = it.get("src_size"), it.get("src_mtime")
    if size is None or mtime is None:   # journal written by an older version: use the file as it is now
      seg = next((s for s in C.list_segments() if s.name == name), None)
      if seg is None:
        return
      size, mtime = seg.size, seg.end_time
    C.record_uploaded([(name, size, mtime)], self.clock())

  def finish_item(self, it: dict) -> None:
    if it.get("staged"):
      shutil.rmtree(Path(it["staged"]).parent, ignore_errors=True)
      it.pop("staged", None)
    if it.get("type") == "rlog":
      self.unlock(it["segment"])

  # ------------------------------------------------------------ main step
  def step(self) -> str:
    if self.handle_unlink():
      return "unlink"
    if self.handle_link():
      return "link"
    job = self.load_job()
    if job is None:
      if self._bg:
        self.stop_scrubs()
      if self.status.get("state") not in ("idle", "done", "cancelled", "error"):
        self._up = {"step": "Idle"}
        self.set_status("idle", "")
      return "idle"
    if self._bg and self._bg_job != job.get("id"):
      self.stop_scrubs()
    if C.cancel_path().exists():
      self.clear_job()
      self._up = {"step": "Idle"}
      self.set_status("cancelled", "Cancelled")
      return "cancelled"
    if C.pause_path().exists():
      self._up = {**self._up, "step": "Paused"}
      self.set_status("paused", "Paused", **self.summary(job))
      return "paused"
    token = self.token()
    if token is None:
      self.set_status("error", "Link this device first (Developer > Log Upload)", **self.summary(job))
      return "unlinked"
    pending = [(i, it) for i, it in enumerate(job["items"]) if it.get("state") in ("pending", "staged")]
    if not pending:
      s = self.summary(job)
      failed = [i for i in job.get("items", []) if i.get("state") in ("failed", "skipped")]
      last_error = safe_error(failed[-1].get("error", "")) if failed else ""
      for p in (C.queue_path(), C.journal_path()):
        C.remove_quiet(p)
      already = int(job.get("already_uploaded") or 0)
      if s["items_failed"] == 0:
        msg = "Done"
      else:
        msg = f"Done, {s['items_failed']} not sent" + (f": {last_error}" if last_error else "")
      if already and not job.get("items"):
        msg = "All logs already uploaded"
      elif already:
        msg += f" ({already} already uploaded)"
      s["already_uploaded"] = already
      self._up = {"step": "Done"}
      self.set_status("done", msg, last_error=last_error, **s)
      self._job = None
      return "done"
    if self.clock() < self.retry_at:
      self.publish_workers()
      return "backoff"
    ok, why = self.network()
    if not ok:
      if self._up.get("step") not in ("Waiting for Wi-Fi",):
        self._up = {**self._up, "step": "Waiting for Wi-Fi", "note": why}
      self.set_status("waiting_network", why, **self.summary(job))
      return "network"
    idx, it = pending[0]
    self.harvest(job)
    if it["state"] == "pending" and self._up.get("item") != idx + 1:
      self._set_up("Idle", idx, job, note="Waiting for this part to be prepared")
    if it["state"] == "pending" and idx in self._bg:
      # scrubbed ahead while the previous item uploaded
      if self.wait_background(job, idx) == "stop":
        return self._stop_or_unlink()
      self.save_job(job)
      if it["state"] == "pending":
        return "item"
    if it["state"] == "pending":
      if self.scrub_workers > 1 and self.scrub is run_scrub_child:
        # scrub this item in a child we can stop, and scrub the next items meanwhile
        if not self._start_current(job, idx, it):
          return "storage"
        self.scrub_ahead(job, idx)
        if self.wait_background(job, idx) == "stop":
          return self._stop_or_unlink()
      else:
        self.scrub_ahead(job, idx)
        if not self.prepare(job, idx, it):
          return "storage"
      self.save_job(job)
      if it["state"] != "staged":
        self.harvest(job)
        self.save_job(job)
        return "item"
    if it["state"] != "staged":
      return "item"
    self.scrub_ahead(job, idx)          # next items scrub while this one uploads
    r = self.send(job, idx, it, token)
    self.harvest(job)
    self.save_job(job)
    if r == "stop" and C.cancel_path().exists():
      self.clear_job()
      self.set_status("cancelled", "Cancelled")
    elif r == "stop":
      self.stop_scrubs()
    return r

  def _stop_or_unlink(self) -> str:
    if C.cancel_path().exists():
      self.clear_job()
      self.set_status("cancelled", "Cancelled")
      return "cancelled"
    self.stop_scrubs()
    return "unlink"

  def _start_current(self, job: dict, idx: int, it: dict) -> bool:
    """Start item idx's scrub in the background (same checks as prepare)."""
    stage = C.staging_dir()
    stage.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(stage).free < self.min_free:
      self.set_status("waiting", "Not enough free storage to prepare the upload", **self.summary(job))
      return False
    out = stage / f"{idx:05d}"
    shutil.rmtree(out, ignore_errors=True)
    if it["type"] == "rlog":
      if not self.lock(it["segment"]):
        it.update(state="skipped", error="drive was deleted")
        return True
      self.set_status("scrubbing", f"Removing personal data {idx + 1}/{len(job['items'])}", **self.summary(job))
      args = ["rlog", str(C.log_root() / it["segment"] / it["rlog"]), str(out)]
    else:
      self.set_status("scrubbing", "Removing personal data from error logs", **self.summary(job))
      args = ["errorlogs", str(out / "errorlogs.tar.zst"), *it["files"]]
    if self._bg and self._bg_job != job.get("id"):
      self.stop_scrubs()
    self._bg_job = job.get("id")
    self._bg[idx] = (ScrubHandle(args, self.scrub), out)
    return True


def _lower_priority() -> None:
  try:
    os.nice(19)
  except OSError:
    pass
  try:
    import psutil
    psutil.Process().ionice(psutil.IOPRIO_CLASS_IDLE)
  except Exception:
    pass


def main() -> None:
  _lower_priority()
  import openpilot.cereal.messaging as messaging
  sm = messaging.SubMaster(["deviceState"])

  def network():
    sm.update(0)
    return network_ok_from_device_state(sm["deviceState"] if sm.seen["deviceState"] else None)

  up = Uploader(network=network)
  atexit.register(up.stop_scrubs)

  def _on_stop(signum, _frame):
    up.stop_scrubs()
    sys.exit(128 + signum)

  signal.signal(signal.SIGINT, _on_stop)
  signal.signal(signal.SIGTERM, _on_stop)
  up.release_stale_locks()
  up.set_status("idle", "")
  while True:
    r = up.step()
    time.sleep(0.2 if r in ("item", "sent", "link") else 1.0)


if __name__ == "__main__":
  main()
