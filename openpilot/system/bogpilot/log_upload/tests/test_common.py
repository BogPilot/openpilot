import os
import time

import pytest

from openpilot.system.bogpilot.log_upload import common as C


@pytest.fixture
def env(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_UPLOAD_ROOT", str(tmp_path / "up"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(tmp_path / "status.json"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_LOG_ROOT", str(tmp_path / "realdata"))
  monkeypatch.setenv("BOGPILOT_ERROR_LOGS", str(tmp_path / "error_logs"))
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path / "params_bogpilot"))
  (tmp_path / "realdata").mkdir()
  return tmp_path


def _seg(root, name, files=("rlog.zst",), size=100, mtime=None):
  d = root / name
  d.mkdir()
  for f in files:
    (d / f).write_bytes(b"x" * size)
    if mtime:
      os.utime(d / f, (mtime, mtime))
  return d


def test_off_by_default_and_manager_condition(env):
  assert C.enabled() is False
  assert C.manager_condition(False, None, None) is False
  assert C.manager_condition(True, None, None) is False
  C.set_enabled(True)
  assert C.enabled() is True
  assert C.manager_condition(False, None, None) is True
  assert C.manager_condition(True, None, None) is False      # never onroad
  C.set_enabled(False)
  assert C.manager_condition(False, None, None) is False


def test_garbage_toggle_reads_off(env):
  (env / "params_bogpilot").mkdir(exist_ok=True)
  (env / "params_bogpilot" / C.ENABLE_KEY).write_text("maybe")
  assert C.enabled() is False


def test_lister_only_rlogs_no_video_no_symlinks(env):
  root = env / "realdata"
  now = time.time()
  _seg(root, "synthroute-a--0", mtime=now - 120)
  _seg(root, "synthroute-a--1", mtime=now - 60)
  _seg(root, "synthroute-a--2", files=("qcamera.ts", "fcamera.hevc"))   # no rlog -> not listed
  _seg(root, "synthroute-b--0", files=("rlog.bz2",), mtime=now)
  (root / "crash").mkdir()
  (root / "boot").mkdir()
  other = env / "realdata_konik"
  other.mkdir()
  _seg(other, "synthroute-c--0")
  os.symlink(other / "synthroute-c--0", root / "synthroute-c--0")   # symlink: refused
  segs = C.list_segments()
  assert [s.name for s in segs] == ["synthroute-b--0", "synthroute-a--1", "synthroute-a--0"]
  routes = C.group_routes(segs)
  assert [r.route for r in routes] == ["synthroute-b", "synthroute-a"]
  assert routes[1].duration_s == 120 and routes[1].size == 200


def test_incomplete_segment_flagged(env):
  _seg(env / "realdata", "synthroute-a--0", files=("rlog.zst", "rlog.lock"))
  (s,) = C.list_segments()
  assert s.incomplete


STAMP = "-".join(("1999", "11", "16")) + "--" + "-".join(("20", "00", "{}"))   # synthetic error-log time stamp, built at import


def test_error_logs_exclude_system_logs(env):
  e = env / "error_logs"
  e.mkdir()
  (e / (STAMP.format("00") + ".log")).write_text("Traceback")
  (e / "error.txt").write_text("marker")       # current-drive marker, not a stamped log
  (e / "swaglog.0000001").write_text("sys")
  c = env / "realdata" / "crash"
  c.mkdir()
  (c / (STAMP.format("01") + "_abcd1234_proc")).write_text("tombstone")
  (env / "log").mkdir()
  (env / "log" / "swaglog.0000002").write_text("sys")
  names = sorted(os.path.basename(x.path) for x in C.list_error_logs())
  assert names == [STAMP.format("00") + ".log", STAMP.format("01") + "_abcd1234_proc"]


def test_invite_codes():
  assert C.normalize_invite("abcd-2345") == "ABCD2345"
  assert C.normalize_invite(" ABCD 2345 ") == "ABCD2345"
  for bad in ("", "ABCD-234", "ABCD-23O5", "ABCD-2I45", "ABCD-2345-X", "../../etc"):
    assert C.normalize_invite(bad) is None


def test_queue_validation_and_files_private(env):
  with pytest.raises(ValueError):
    C.queue_upload("everything")
  with pytest.raises(ValueError):
    C.queue_upload("rlog", [])
  with pytest.raises(ValueError):
    C.queue_upload("rlog", ["../x--1"])
  j = C.queue_upload("rlog", ["synthroute-a--0"])
  assert C.read_json(C.queue_path())["segments"] == ["synthroute-a--0"] and j["kind"] == "rlog"
  assert (os.stat(C.queue_path()).st_mode & 0o777) == 0o600
  assert C.request_link("ABCD-2345") and (os.stat(C.link_request_path()).st_mode & 0o777) == 0o600
  assert not C.request_link("nope")


def test_read_status_rejects_large_or_bad(env):
  assert C.read_status() == {}
  C.status_path().write_text("{bad")
  assert C.read_status() == {}
  C.status_path().write_text('{"state": "idle"}')
  assert C.read_status() == {"state": "idle"}
  C.status_path().write_text(" " * (70 * 1024))
  assert C.read_status() == {}


def test_formatting():
  assert C.fmt_size(9_000_000) == "9.0 MB" and C.fmt_size(2_500_000_000) == "2.5 GB" and C.fmt_size(500) == "0 KB"
  assert C.fmt_duration(60) == "1 min" and C.fmt_duration(3720) == "1 h 2 min"
