"""BogPilot log upload: shared, network-free helpers for the UI, the manager and the uploader process.

Nothing here opens a socket. The UI only writes small request files and reads the status file; the uploader
process does all file walking that is not a listing, all scrubbing and all network I/O.
"""
from __future__ import annotations

import json
import os
import re
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

# File-backed setting (the prebuilt params library cannot store new keys; same pattern as EnableICIntegration).
ENABLE_KEY = "BogPilotLogUpload"
PROCESS_NAME = "bogpilot_log_uploadd"
SEGMENT_SECONDS = 60
UPLOAD_LOCK = "bogpilot_upload.lock"   # deleter.py skips any segment dir that holds a *.lock file
RLOG_NAMES = ("rlog.zst", "rlog.bz2", "rlog")
ERROR_LOG_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}--\d{2}-\d{2}-\d{2}\.log\Z")
CRASH_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\Z")
SEGMENT_RE = re.compile(r"\A(?P<route>[A-Za-z0-9-]{1,64})--(?P<seg>\d{1,5})\Z")
KINDS = ("errorlogs", "all_rlogs", "rlog")
MAX_LIST = 5000


def upload_root() -> Path:
  return Path(os.environ.get("BOGPILOT_UPLOAD_ROOT", "/data/bogpilot_upload"))


def status_path() -> Path:
  return Path(os.environ.get("BOGPILOT_UPLOAD_STATUS", "/dev/shm/bogpilot_upload_status.json"))


def log_root() -> Path:
  if os.environ.get("BOGPILOT_UPLOAD_LOG_ROOT"):
    return Path(os.environ["BOGPILOT_UPLOAD_LOG_ROOT"])
  from openpilot.common.hardware.hw import Paths
  return Path(Paths.log_root())


def error_logs_root() -> Path:
  return Path(os.environ.get("BOGPILOT_ERROR_LOGS", "/data/error_logs"))


def token_path() -> Path:
  return upload_root() / "device_token"


def device_path() -> Path:
  return upload_root() / "device.json"


def queue_path() -> Path:
  return upload_root() / "queue.json"


def link_request_path() -> Path:
  return upload_root() / "link_request.json"


def unlink_request_path() -> Path:
  return upload_root() / "unlink_request"


def pause_path() -> Path:
  return upload_root() / "paused"


def cancel_path() -> Path:
  return upload_root() / "cancel_request"


def journal_path() -> Path:
  return upload_root() / "journal.json"


def staging_dir() -> Path:
  return upload_root() / "staging"


# ---------------------------------------------------------------- settings flag

def enabled() -> bool:
  """True only when the user turned the Developer toggle on. Any error reads as off."""
  try:
    from openpilot.common import bogpilot_store as bs
    return bs.parse_bool(bs.read_text(ENABLE_KEY), False)
  except Exception:
    return False


def set_enabled(value: bool) -> bool:
  from openpilot.common import bogpilot_store as bs
  return bs.write_text(ENABLE_KEY, "1" if value else "0")


def manager_condition(started: bool, params, CP) -> bool:
  """process_config predicate: offroad AND toggle on. Called every manager tick: one small file read.

  Deliberately not tied to system/manager/nouploads.py (NoUploads / DisableOnroadUploads) or to comma pairing
  (system/manager/pairing.py): those gate the comma connect uploader, whose defaults are a separate choice. This uploader is already parked-only, the strictest case of
  DisableOnroadUploads, and only the BogPilot Log Upload switch turns it on or off."""
  return (not started) and enabled()


# ---------------------------------------------------------------- atomic small files

def write_json_atomic(path: Path, doc, mode: int = 0o600) -> None:
  path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
  tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
  fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
  with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(doc, f, sort_keys=True)
  os.replace(tmp, path)


def read_json(path: Path, default=None, max_bytes: int = 1 << 20):
  try:
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
      return default
    with open(path, encoding="utf-8") as f:
      return json.load(f)
  except (OSError, ValueError):
    return default


def touch(path: Path) -> None:
  path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
  fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
  os.close(fd)


def remove_quiet(path: Path) -> None:
  try:
    os.unlink(path)
  except OSError:
    pass


# ---------------------------------------------------------------- listing

@dataclass(frozen=True)
class Segment:
  name: str           # "<route>--<n>" directory name (shown on the device screen only)
  route: str
  number: int
  rlog: str           # file name inside the segment dir
  size: int
  end_time: float     # rlog mtime (end of the segment)
  incomplete: bool    # rlog.lock left behind (power loss), still uploadable

  @property
  def start_time(self) -> float:
    return self.end_time - SEGMENT_SECONDS


@dataclass
class Route:
  route: str
  segments: list[Segment] = field(default_factory=list)

  @property
  def size(self) -> int:
    return sum(s.size for s in self.segments)

  @property
  def duration_s(self) -> int:
    return SEGMENT_SECONDS * len(self.segments)

  @property
  def start_time(self) -> float:
    return min(s.start_time for s in self.segments)


def _regular(dir_fd: int, name: str):
  try:
    st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
  except OSError:
    return None
  return st if stat.S_ISREG(st.st_mode) else None


def list_segments(root: Path | None = None) -> list[Segment]:
  """Every uploadable rlog segment under the realdata root only (never realdata_HD / realdata_konik), newest first.
  Symlinks are never followed. Video files are never listed."""
  root = root or log_root()
  out: list[Segment] = []
  try:
    names = os.listdir(root)
  except OSError:
    return []
  for name in names[:MAX_LIST * 4]:
    m = SEGMENT_RE.match(name)
    if not m:
      continue
    p = root / name
    try:
      st = os.lstat(p)
    except OSError:
      continue
    if not stat.S_ISDIR(st.st_mode):
      continue
    try:
      fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
      continue
    try:
      for rn in RLOG_NAMES:
        rst = _regular(fd, rn)
        if rst is not None:
          out.append(Segment(name, m.group("route"), int(m.group("seg")), rn, rst.st_size, rst.st_mtime,
                             _regular(fd, "rlog.lock") is not None))
          break
    finally:
      os.close(fd)
  out.sort(key=lambda s: (s.end_time, s.number), reverse=True)
  return out[:MAX_LIST]


def group_routes(segments: list[Segment]) -> list[Route]:
  routes: dict[str, Route] = {}
  for s in segments:
    routes.setdefault(s.route, Route(s.route)).segments.append(s)
  for r in routes.values():
    r.segments.sort(key=lambda s: s.number)
  return sorted(routes.values(), key=lambda r: r.start_time, reverse=True)


@dataclass(frozen=True)
class ErrorLog:
  path: str
  size: int
  mtime: float


def list_error_logs(errors_root: Path | None = None, crash_root: Path | None = None) -> list[ErrorLog]:
  """Python crash tracebacks (/data/error_logs/<stamp>.log) and native crash reports (<log_root>/crash/*).
  System logs (swaglog) are never included."""
  out: list[ErrorLog] = []
  roots = [(errors_root or error_logs_root(), ERROR_LOG_RE)]
  try:
    roots.append((crash_root or (log_root() / "crash"), CRASH_NAME_RE))
  except Exception:
    pass
  for root, rx in roots:
    try:
      fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
      continue
    try:
      for name in sorted(os.listdir(fd))[:MAX_LIST]:
        if not rx.match(name):
          continue
        st = _regular(fd, name)
        if st is not None and st.st_size > 0:
          out.append(ErrorLog(str(root / name), st.st_size, st.st_mtime))
    finally:
      os.close(fd)
  out.sort(key=lambda e: e.mtime, reverse=True)
  return out


# ---------------------------------------------------------------- formatting (shown on the device screen)

def fmt_size(n: int) -> str:
  if n >= 1e9:
    return f"{n / 1e9:.1f} GB"
  if n >= 1e6:
    return f"{n / 1e6:.1f} MB"
  return f"{max(n, 0) / 1e3:.0f} KB"


def fmt_duration(s: int) -> str:
  h, rem = divmod(int(s), 3600)
  return f"{h} h {rem // 60} min" if h else f"{rem // 60} min"


def fmt_time(t: float) -> str:
  return time.strftime("%b %d %I:%M %p", time.localtime(t))


def estimate_seconds(nbytes: int, rate_bps: float = 1.0e6) -> int:
  return int(nbytes / max(rate_bps, 1.0))


# ---------------------------------------------------------------- requests from the UI

INVITE_RE = re.compile(r"\A[A-HJ-NP-Z2-9]{4}-?[A-HJ-NP-Z2-9]{4}\Z")   # 8 chars, no 0/O/1/I, optional dash


def normalize_invite(code: str) -> str | None:
  c = (code or "").strip().upper().replace(" ", "")
  if not INVITE_RE.match(c):
    return None
  return c.replace("-", "")


def request_link(code: str) -> bool:
  c = normalize_invite(code)
  if c is None:
    return False
  write_json_atomic(link_request_path(), {"invite_code": c, "t": int(time.time())})
  return True


def request_unlink() -> None:
  touch(unlink_request_path())


def linked() -> dict | None:
  doc = read_json(device_path())
  if not isinstance(doc, dict) or not token_path().exists():
    return None
  return doc


def queue_upload(kind: str, segments: list[str] | None = None) -> dict:
  if kind not in KINDS:
    raise ValueError("unknown kind")
  segs = [s for s in (segments or []) if SEGMENT_RE.match(s)]
  if kind == "rlog" and len(segs) != 1:
    raise ValueError("pick exactly one segment")
  job = {"id": f"{int(time.time())}-{os.getpid()}", "kind": kind, "segments": segs, "created": int(time.time())}
  remove_quiet(cancel_path())
  remove_quiet(pause_path())
  write_json_atomic(queue_path(), job)
  return job


def request_pause(paused: bool) -> None:
  if paused:
    touch(pause_path())
  else:
    remove_quiet(pause_path())


def request_cancel() -> None:
  touch(cancel_path())


def read_status() -> dict:
  doc = read_json(status_path(), default=None, max_bytes=64 * 1024)
  return doc if isinstance(doc, dict) else {}
