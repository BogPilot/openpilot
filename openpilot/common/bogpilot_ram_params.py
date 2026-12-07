"""RAM-only BogPilot params: /dev/shm/params/d/<Key>, the directory mapd's memory params already use (osm/memparams.py).

For values that are read live and must not cost a flash write each time they change. Nothing here survives a reboot, so a
value that must survive keeps a flash copy too (saved on its own 60 s checkpoint) and readers prefer this copy.
Lives in common/ on purpose: the planner and card must not import the osm package.

Keys are limited to the fixed set below, so a bug cannot write arbitrary files. Writes are a temp file and a rename (a reader
never sees half a value); there is no fsync because tmpfs has no disk behind it. Every call fails soft: put() returns False,
get_text() returns None.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

RAM_ROOT = Path("/dev/shm/params/d")
KEYS = frozenset({
  "PreviousSpeedLimit",   # plannerd: the newest Speed Limit Controller limit (flash copy: Params PreviousSpeedLimit)
})


class RamParams:
  def __init__(self, root: Path = RAM_ROOT):
    self.root = Path(root)

  def _path(self, key: str) -> Path:
    if key not in KEYS:
      raise KeyError(key)
    return self.root / key

  def get_text(self, key: str) -> str | None:
    try:
      return self._path(key).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
      return None

  def put(self, key: str, value: str) -> bool:
    p = self._path(key)
    try:
      p.parent.mkdir(parents=True, exist_ok=True)
      fd, tmp = tempfile.mkstemp(prefix=".tmp_value_" + key, dir=p.parent)
      try:
        with os.fdopen(fd, "wb") as f:
          f.write(str(value).encode("utf-8"))
        os.replace(tmp, p)
      except BaseException:
        try:
          os.unlink(tmp)
        except OSError:
          pass
        raise
      return True
    except OSError:
      return False

  def remove(self, key: str) -> None:
    try:
      self._path(key).unlink()
    except OSError:
      pass
