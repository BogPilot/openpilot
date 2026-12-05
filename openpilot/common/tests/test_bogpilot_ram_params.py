import os
import tempfile
from pathlib import Path

import pytest

from openpilot.common.bogpilot_ram_params import KEYS, RAM_ROOT, RamParams


def ram():
  return RamParams(root=Path(tempfile.mkdtemp(prefix="ram_params_")))


def test_same_directory_as_mapd_memory_params():
  assert str(RAM_ROOT) == "/dev/shm/params/d"


def test_roundtrip_and_overwrite():
  r = ram()
  assert r.get_text("PreviousSpeedLimit") is None
  assert r.put("PreviousSpeedLimit", "13.4") is True
  assert r.get_text("PreviousSpeedLimit") == "13.4"
  assert r.put("PreviousSpeedLimit", 17.8) is True
  assert r.get_text("PreviousSpeedLimit") == "17.8"
  r.remove("PreviousSpeedLimit")
  assert r.get_text("PreviousSpeedLimit") is None
  r.remove("PreviousSpeedLimit")        # already gone: no error


def test_unknown_key_is_refused_and_writes_nothing():
  r = ram()
  for fn in (lambda: r.put("Anything", "1"), lambda: r.get_text("Anything"), lambda: r.remove("../x")):
    with pytest.raises(KeyError):
      fn()
  assert not any(r.root.iterdir()) if r.root.exists() else True
  assert KEYS == {"PreviousSpeedLimit"}


def test_failed_write_returns_false_and_leaves_no_temp_file():
  base = Path(tempfile.mkdtemp(prefix="ram_params_"))
  blocker = base / "file"
  blocker.write_text("x")
  r = RamParams(root=blocker / "d")       # parent is a file: mkdir fails
  assert r.put("PreviousSpeedLimit", "1") is False
  assert r.get_text("PreviousSpeedLimit") is None
  r2 = RamParams(root=base / "ro")
  r2.root.mkdir()
  os.chmod(r2.root, 0o500)
  try:
    if os.geteuid() != 0:
      assert r2.put("PreviousSpeedLimit", "1") is False
      assert list(r2.root.iterdir()) == []
  finally:
    os.chmod(r2.root, 0o700)


def test_no_temp_file_is_left_behind_by_a_write():
  r = ram()
  r.put("PreviousSpeedLimit", "1")
  assert [p.name for p in r.root.iterdir()] == ["PreviousSpeedLimit"]       # the temp file was renamed over it
