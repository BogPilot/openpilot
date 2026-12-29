"""Pinned, hash-verified mapd binary (replaces the 0.9.7 'download latest mapd' runtime updater).

0.9.7 fetched whatever 'Versions/mapd_version_v2.json' pointed at and ran it. Here the version, size and
sha256 are pinned in mapd_manifest.json; a binary is only ever executed after it matches that sha256.
The fetcher is injected so tests never touch the network.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import stat
import tempfile
import time
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse

from openpilot.system.bogpilot.osm.storage import OsmStorage

MANIFEST_PATH = Path(__file__).with_name("mapd_manifest.json")
V2_MANIFEST_PATH = Path(__file__).with_name("mapd_v2_manifest.json")   # opt-in engine (param MapdV2), see mapd_v2.py
ELF_MAGIC = b"\x7fELF"
EM_AARCH64 = 0xB7
CHUNK = 256 * 1024
ALLOWED_HOSTS = ("github.com",)           # initial URL only; the sha256 pin is the real integrity check


class InstallError(Exception):
  pass


class InstallBusyError(InstallError):
  """Raised when another thread or process already holds the lock for this sha256 partial."""
  pass


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
  with open(path, encoding="utf-8") as f:
    m = json.load(f)
  for k in ("version", "asset_url", "sha256", "size"):
    if k not in m:
      raise InstallError(f"manifest missing {k}")
  if len(m["sha256"]) != 64 or int(m["size"]) <= 0:
    raise InstallError("manifest sha256/size invalid")
  return m


def load_engine_manifest(v2: bool) -> dict:
  return load_manifest(V2_MANIFEST_PATH if v2 else MANIFEST_PATH)


def binary_path(storage: OsmStorage, manifest: dict) -> Path:
  """v1: <root>/mapd (unchanged). A manifest with install_name (v2: mapd_v2) installs beside it. Only a bare file name."""
  name = manifest.get("install_name") or ""
  if not name:
    return storage.mapd_path
  if name != Path(name).name or name in (".", "..") or not name.startswith("mapd"):
    raise InstallError(f"bad install_name {name!r}")
  return storage.root / name


def sha256_file(path: Path) -> str:
  h = hashlib.sha256()
  with open(path, "rb") as f:
    for chunk in iter(lambda: f.read(CHUNK), b""):
      h.update(chunk)
  return h.hexdigest()


def is_aarch64_elf(head: bytes) -> bool:
  return len(head) >= 20 and head[:4] == ELF_MAGIC and head[4] == 2 and int.from_bytes(head[18:20], "little") == EM_AARCH64


_VERIFY_CACHE: dict = {}


def _verify_entry(p: Path, expected_size: int, expected_sha256: str, cached: bool = False) -> bool:
  st = p.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_size != int(expected_size):
    return False
  if not os.access(p, os.X_OK):
    return False
  key = (str(p), st.st_size, st.st_mtime_ns, st.st_ino, expected_sha256)
  if cached and key in _VERIFY_CACHE:
    return _VERIFY_CACHE[key]
  ok = sha256_file(p) == expected_sha256
  if len(_VERIFY_CACHE) > 8:
    _VERIFY_CACHE.clear()
  _VERIFY_CACHE[key] = ok
  return ok


def verify_installed(storage: OsmStorage, manifest: dict, cached: bool = False) -> bool:
  """Full sha256 check against the pinned target manifest. Rejects symlinks (S_ISREG).
  The supervisor always calls with cached=False right before every exec, so a replaced file is never run."""
  try:
    p = binary_path(storage, manifest)
    return _verify_entry(p, int(manifest["size"]), manifest["sha256"], cached=cached)
  except (OSError, InstallError):
    return False


def verify_compatible(storage: OsmStorage, manifest: dict, cached: bool = False) -> str | None:
  """Return the verified version string if the installed regular file matches the pinned target OR a known
  wire-compatible previous release in manifest['compatible_previous']; else None. Never accepts symlinks."""
  try:
    p = binary_path(storage, manifest)
    if _verify_entry(p, int(manifest["size"]), manifest["sha256"], cached=cached):
      return str(manifest["version"])
    for prev in manifest.get("compatible_previous") or ():
      sha = prev.get("sha256", "")
      sz = int(prev.get("size", 0))
      if len(sha) == 64 and sz > 0 and _verify_entry(p, sz, sha, cached=cached):
        return str(prev.get("version", "compatible"))
    return None
  except (OSError, InstallError, TypeError, ValueError):
    return None


def _manifest_sha256(manifest: dict) -> str:
  sha = str(manifest.get("sha256", "")).lower()
  if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
    raise InstallError("manifest sha256 invalid")
  return sha


def partial_path(storage: OsmStorage, manifest: dict) -> Path:
  target = binary_path(storage, manifest)
  sha = _manifest_sha256(manifest)
  return target.parent / f".{target.name}.{sha}.part"


def staged_path(storage: OsmStorage, manifest: dict) -> Path:
  """Location for a prefetched / background-downloaded binary before it replaces binary_path."""
  target = binary_path(storage, manifest)
  sha = _manifest_sha256(manifest)
  return target.parent / f".{target.name}.staged.{sha}"


def verify_staged(storage: OsmStorage, manifest: dict, cached: bool = False) -> bool:
  """True when a regular, verified staged binary for manifest is waiting to be adopted."""
  try:
    p = staged_path(storage, manifest)
    return _verify_entry(p, int(manifest["size"]), _manifest_sha256(manifest), cached=cached)
  except (OSError, InstallError, TypeError, ValueError):
    return False


@contextmanager
def _partial_lock(part: Path):
  """Non-blocking exclusive flock per sha256 partial (serializes threads and processes without racing)."""
  lock_path = part.parent / f"{part.name}.lock"
  fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
  try:
    try:
      fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
      raise InstallBusyError(f"download already in progress for {part.name}") from exc
    yield
  finally:
    try:
      fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
      pass
    os.close(fd)


def _write_version_file(storage: OsmStorage, manifest: dict) -> None:
  vpath = storage.version_path if not manifest.get("install_name") else storage.root / (manifest["install_name"] + "_version")
  with open(vpath, "w", encoding="utf-8") as f:
    f.write(manifest["version"])
    f.flush()
    os.fsync(f.fileno())


def _cleanup_stale_partials(target: Path, keep_sha: str | None = None) -> None:
  legacy = target.parent / f".{target.name}.part"
  try:
    legacy.unlink(missing_ok=True)
  except OSError:
    pass
  prefix = f".{target.name}."
  keep_part = f".{target.name}.{keep_sha}.part" if keep_sha else None
  keep_lock = f"{keep_part}.lock" if keep_part else None
  try:
    for p in target.parent.iterdir():
      name = p.name
      if not name.startswith(prefix):
        continue
      if name.endswith(".part") and name != keep_part:
        p.unlink(missing_ok=True)
      elif name.endswith(".part.lock") and name != keep_lock:
        p.unlink(missing_ok=True)
  except OSError:
    pass


def _cleanup_stale_staged(target: Path, keep_sha: str | None = None) -> None:
  prefix = f".{target.name}.staged."
  keep_name = f"{prefix}{keep_sha}" if keep_sha else None
  try:
    for p in target.parent.iterdir():
      if p.name.startswith(prefix) and p.name != keep_name:
        p.unlink(missing_ok=True)
  except OSError:
    pass


def adopt_staged(storage: OsmStorage, manifest: dict, *, require_arch: bool = True) -> bool:
  """Verify a staged binary for manifest and atomically promote it onto binary_path.
  Returns True if adopted, False if absent or invalid (invalid staged files are unlinked)."""
  try:
    sha = _manifest_sha256(manifest)
    size = int(manifest["size"])
    staged = staged_path(storage, manifest)
    st = staged.lstat()
  except (OSError, InstallError, TypeError, ValueError):
    return False
  if not stat.S_ISREG(st.st_mode) or st.st_size != size:
    staged.unlink(missing_ok=True)
    return False
  try:
    with open(staged, "rb") as f:
      head = f.read(64)
    if require_arch and not is_aarch64_elf(head):
      staged.unlink(missing_ok=True)
      return False
    if sha256_file(staged) != sha:
      staged.unlink(missing_ok=True)
      return False
    os.chmod(staged, 0o755)
    target = binary_path(storage, manifest)
    os.replace(staged, target)
    _write_version_file(storage, manifest)
    _cleanup_stale_staged(target, keep_sha=None)
    _cleanup_stale_partials(target, keep_sha=sha)
    return True
  except OSError:
    return False


def install(storage: OsmStorage, manifest: dict, fetch: Callable[[str], Iterable[bytes]], *, require_arch: bool = True) -> bool:
  """Download into a temp file in the osm dir, verify, then atomically replace. Returns True on success.

  Never leaves a partial/unverified file at storage.mapd_path. Raises InstallError on any mismatch.
  """
  url = manifest["asset_url"]
  u = urlparse(url)
  if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:
    raise InstallError(f"refusing url {url}")
  size = int(manifest["size"])
  storage.root.mkdir(parents=True, exist_ok=True)
  fd, tmp_name = tempfile.mkstemp(prefix=".mapd.", dir=storage.root)
  tmp = Path(tmp_name)
  try:
    h = hashlib.sha256()
    n = 0
    head = b""
    with os.fdopen(fd, "wb") as out:
      for chunk in fetch(url):
        n += len(chunk)
        if n > size:
          raise InstallError("download larger than pinned size")
        if len(head) < 20:
          head = (head + chunk)[:64]
        h.update(chunk)
        out.write(chunk)
      out.flush()
      os.fsync(out.fileno())
    if n != size:
      raise InstallError(f"size {n} != pinned {size}")
    if h.hexdigest() != manifest["sha256"]:
      raise InstallError("sha256 mismatch")
    if require_arch and not is_aarch64_elf(head):
      raise InstallError("not an aarch64 ELF")
    os.chmod(tmp, 0o755)
    os.replace(tmp, binary_path(storage, manifest))
    vpath = storage.version_path if not manifest.get("install_name") else storage.root / (manifest["install_name"] + "_version")
    with open(vpath, "w", encoding="utf-8") as f:
      f.write(manifest["version"])
      f.flush()
      os.fsync(f.fileno())
    return True
  finally:
    if tmp.exists():
      try:
        tmp.unlink()
      except OSError:
        pass


def urllib_fetch(url: str, timeout: float = 30.0, offset: int = 0) -> Iterable[bytes]:
  """Production fetcher (https only, follows GitHub's release redirect). Supports HTTP Range when offset > 0."""
  import urllib.request
  headers = {"User-Agent": "bogpilot-mapd-installer/1"}
  if offset > 0:
    headers["Range"] = f"bytes={int(offset)}-"
  req = urllib.request.Request(url, headers=headers)
  with urllib.request.urlopen(req, timeout=timeout) as resp:
    if urlparse(resp.geturl()).scheme != "https":
      raise InstallError("redirected off https")
    while True:
      chunk = resp.read(CHUNK)
      if not chunk:
        break
      yield chunk


def urllib_fetch_range(url: str, offset: int = 0, timeout: float = 30.0) -> tuple[Iterable[bytes], bool]:
  """Return (chunks, resumed). resumed=True only when the server answered HTTP 206 Partial Content for offset > 0."""
  import urllib.request
  headers = {"User-Agent": "bogpilot-mapd-installer/1"}
  if offset > 0:
    headers["Range"] = f"bytes={int(offset)}-"
  req = urllib.request.Request(url, headers=headers)
  resp = urllib.request.urlopen(req, timeout=timeout)
  if urlparse(resp.geturl()).scheme != "https":
    resp.close()
    raise InstallError("redirected off https")
  resumed = offset > 0 and getattr(resp, "status", 200) == 206
  def _gen():
    try:
      while True:
        chunk = resp.read(CHUNK)
        if not chunk:
          break
        yield chunk
    finally:
      resp.close()
  return _gen(), resumed


def _download_to_partial(storage: OsmStorage, manifest: dict, part: Path, fetch=None, *,
                         require_arch: bool = True, timeout: float = 30.0,
                         max_duration_s: float | None = None, monotonic=time.monotonic) -> None:
  """Download (resuming into sha256-keyed part) and verify size, ELF header and sha256.
  Caller must hold _partial_lock(part). Keeps part on transient errors/budget timeout; unlinks on corruption."""
  url = manifest["asset_url"]
  u = urlparse(url)
  if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:
    raise InstallError(f"refusing url {url}")
  size = int(manifest["size"])
  sha = _manifest_sha256(manifest)
  deadline = (monotonic() + float(max_duration_s)) if max_duration_s is not None else None

  def _rem_timeout() -> float:
    if deadline is None:
      return timeout
    rem = deadline - monotonic()
    if rem <= 0.0:
      raise InstallError(f"download time budget ({max_duration_s:.0f}s) exceeded")
    return min(timeout, rem)

  existing = 0
  try:
    st = part.lstat()
    if stat.S_ISREG(st.st_mode) and 0 < st.st_size < size:
      existing = st.st_size
    elif st.st_size >= size or not stat.S_ISREG(st.st_mode):
      part.unlink(missing_ok=True)
  except OSError:
    existing = 0

  req_timeout = _rem_timeout()
  resumed = False
  if fetch is None or fetch is urllib_fetch:
    chunks, resumed = urllib_fetch_range(url, offset=existing, timeout=req_timeout)
  else:
    try:
      chunks = fetch(url, offset=existing)
      resumed = existing > 0
    except TypeError:
      chunks = fetch(url)
      resumed = False

  mode = "ab" if resumed else "wb"
  n = existing if resumed else 0
  try:
    with open(part, mode) as out:
      for chunk in chunks:
        if deadline is not None and monotonic() >= deadline:
          out.flush()
          os.fsync(out.fileno())
          raise InstallError(f"download time budget ({max_duration_s:.0f}s) exceeded at {n}/{size} bytes")
        n += len(chunk)
        if n > size:
          part.unlink(missing_ok=True)
          raise InstallError("download larger than pinned size")
        out.write(chunk)
      out.flush()
      os.fsync(out.fileno())
  except InstallError:
    raise
  except Exception as exc:
    # Keep .part on transient network errors so the next retry resumes from where it stopped.
    raise InstallError(f"download interrupted at {n}/{size} bytes: {exc}") from exc

  if n < size:
    # Incomplete transfer: keep .part for resume on next retry.
    raise InstallError(f"incomplete download {n}/{size} bytes")

  # Full file present: verify ELF header and sha256; unlink on mismatch (corrupt).
  with open(part, "rb") as f:
    head = f.read(64)
  if require_arch and not is_aarch64_elf(head):
    part.unlink(missing_ok=True)
    raise InstallError("not an aarch64 ELF")
  if sha256_file(part) != sha:
    part.unlink(missing_ok=True)
    raise InstallError("sha256 mismatch")


def stage_resumable(storage: OsmStorage, manifest: dict, fetch=None, *, require_arch: bool = True,
                    timeout: float = 30.0, max_duration_s: float | None = None,
                    monotonic=time.monotonic) -> bool:
  """Download and verify into staged_path (keyed by sha256) without touching binary_path.
  Safe to run during a BogPilot update or while an older compatible mapd binary is driving."""
  if verify_installed(storage, manifest) or verify_staged(storage, manifest):
    return True
  sha = _manifest_sha256(manifest)
  storage.root.mkdir(parents=True, exist_ok=True)
  part = partial_path(storage, manifest)
  with _partial_lock(part):
    if verify_installed(storage, manifest) or verify_staged(storage, manifest):
      return True
    _download_to_partial(storage, manifest, part, fetch=fetch, require_arch=require_arch,
                         timeout=timeout, max_duration_s=max_duration_s, monotonic=monotonic)
    os.chmod(part, 0o755)
    os.replace(part, staged_path(storage, manifest))
    _cleanup_stale_partials(binary_path(storage, manifest), keep_sha=sha)
    return True


def install_resumable(storage: OsmStorage, manifest: dict, fetch=None, *, require_arch: bool = True,
                      timeout: float = 30.0, max_duration_s: float | None = None,
                      monotonic=time.monotonic) -> bool:
  """Adopt a verified staged binary if present, else download into a sha256-keyed .part file (resuming across
  network drops, locked against concurrent writers), verify full sha256 + ELF, then atomically replace binary_path."""
  if adopt_staged(storage, manifest, require_arch=require_arch):
    return True
  sha = _manifest_sha256(manifest)
  storage.root.mkdir(parents=True, exist_ok=True)
  part = partial_path(storage, manifest)
  with _partial_lock(part):
    if adopt_staged(storage, manifest, require_arch=require_arch):
      return True
    _download_to_partial(storage, manifest, part, fetch=fetch, require_arch=require_arch,
                         timeout=timeout, max_duration_s=max_duration_s, monotonic=monotonic)
    os.chmod(part, 0o755)
    target = binary_path(storage, manifest)
    os.replace(part, target)
    _write_version_file(storage, manifest)
    _cleanup_stale_partials(target, keep_sha=sha)
    _cleanup_stale_staged(target, keep_sha=None)
    return True
