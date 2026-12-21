"""Regressions for real loggerd rlogs: streaming .zst frames, SSH git remotes, ASCII status text, failure reasons.
Synthetic identifiers only."""
import io
from pathlib import Path

import zstandard as zstd

from openpilot.system.bogpilot.log_upload import common as C
from openpilot.system.bogpilot.log_upload import scrub as S
from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as SR
from openpilot.system.bogpilot.log_upload.tests import synth
from openpilot.system.bogpilot.log_upload.tests.test_uploader import env, link, make, run  # noqa: F401  (fixture)

SSH_REMOTE = "git@github.com:BogPilot/openpilot.git"
HTTPS_REMOTE = "https://github.com/BogPilot/openpilot.git"


def stream_compress(data: bytes) -> bytes:
  """Like loggerd: streaming frame with no content size in the frame header."""
  buf = io.BytesIO()
  with zstd.ZstdCompressor(level=3).stream_writer(buf, closefd=False) as w:
    w.write(data[: len(data) // 2])
    w.write(data[len(data) // 2:])
  return buf.getvalue()


def build_rlog_with_remote(remote: str) -> bytes:
  from openpilot.cereal import log
  raw = synth.build_rlog()
  out = []
  for ev in log.Event.read_multiple_bytes(raw):
    b = ev.as_builder()
    if b.which() == "initData":
      b.initData.gitRemote = remote
      entries = [(str(e.key), bytes(e.value)) for e in b.initData.params.entries] + [("GitRemote", remote.encode())]
      lst = b.initData.params.init("entries", len(entries))
      for i, (k, v) in enumerate(entries):
        lst[i].key, lst[i].value = k, v
    out.append(b.to_bytes())
  return b"".join(out)


def test_streaming_zst_frame_has_no_content_size_and_decompresses(tmp_path):
  data = synth.build_rlog()
  comp = stream_compress(data)
  fhd = comp[4]
  assert (fhd >> 6) == 0 and not (fhd >> 5) & 1          # no frame content size field
  import pytest
  with pytest.raises(zstd.ZstdError):
    zstd.ZstdDecompressor().decompress(comp)
  p = tmp_path / "rlog.zst"
  p.write_bytes(comp)
  assert SR.decompress(p) == (data, "zst")
  # single-shot frames (content size present) still read the same
  p.write_bytes(zstd.ZstdCompressor().compress(data))
  assert SR.decompress(p) == (data, "zst")


def test_streaming_zst_real_style_segment_scrubs(tmp_path):
  d = tmp_path / "synthroute--0"
  d.mkdir()
  (d / "rlog.zst").write_bytes(stream_compress(synth.build_rlog()))
  res = S.scrub_rlog(d / "rlog.zst", tmp_path / "out")
  assert res["ok"] and res["hits"] == [] and res["events"] == 204


def test_ssh_git_remote_is_normalized_and_passes_self_check(tmp_path):
  p = tmp_path / "rlog.zst"
  p.write_bytes(stream_compress(build_rlog_with_remote(SSH_REMOTE)))
  res = S.scrub_rlog(p, tmp_path / "out")
  assert res["ok"], res
  assert res["hits"] == []
  raw = zstd.ZstdDecompressor().stream_reader(io.BytesIO(Path(res["output"]).read_bytes())).read()
  assert SSH_REMOTE.encode() not in raw and b"git@github.com" not in raw
  from openpilot.cereal import log
  init = next(e for e in log.Event.read_multiple_bytes(raw) if e.which() == "initData").initData
  assert init.gitRemote == HTTPS_REMOTE
  assert [bytes(e.value).decode() for e in init.params.entries if e.key == "GitRemote"] == [HTTPS_REMOTE]


def test_normalize_git_remote_forms():
  n = SR.normalize_git_remote
  assert n(SSH_REMOTE) == HTTPS_REMOTE
  assert n("ssh://git@github.com/BogPilot/openpilot.git") == HTTPS_REMOTE
  assert n("ssh://git@github.com:22/BogPilot/openpilot.git") == HTTPS_REMOTE
  assert n("github.com:BogPilot/openpilot.git") == HTTPS_REMOTE
  assert n("https://" + "user:secret" + "@" + "github.com/BogPilot/openpilot.git") == HTTPS_REMOTE
  assert n(HTTPS_REMOTE) == HTTPS_REMOTE
  assert n("") == ""


def test_status_labels_are_ascii(env):
  import os
  import time
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  tmp, _ = env
  t = time.mktime((2026, 11, 16, 20, 15, 0, 0, 0, -1))
  d = tmp / "realdata" / "synthroute--0"
  d.mkdir()
  (d / "rlog.zst").write_bytes(b"x" * 9_000_000)
  os.utime(d / "rlog.zst", (t, t))
  (routes,) = [C.group_routes(C.list_segments())]
  texts = [L.route_label(routes[0]), *(L.segment_label(s) for s in routes[0].segments)]
  texts += [L.status_text(st) for st in (
    {}, {"state": "uploading", "message": "Uploading 2/5", "items_total": 5, "items_done": 1, "item_progress": 0.42},
    {"state": "done", "message": "Done, 1 not sent: privacy check did not pass", "items_total": 1, "items_done": 0,
     "items_failed": 1, "last_error": "privacy check did not pass"})]
  for s in texts:
    assert s.isascii(), s
    assert "\u00b7" not in s
  assert "  -  " in texts[0]


def test_failure_reason_kept_in_status_and_shown(env):
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute", 0)
  up, clock = make(scrub=lambda a: {"ok": False, "hits": ["email"]})
  link(up, clock)
  C.queue_upload("all_rlogs")
  r = run(up, clock, 5, until="done")
  assert r[-1] == "done" and not st.uploads
  status = C.read_status()
  assert status["items_failed"] == 1 and status["items_done"] == 0
  assert status["last_error"] == "privacy check did not pass"
  assert status["message"] == "Done, 1 not sent: privacy check did not pass"
  assert not C.journal_path().exists()
  shown = L.status_text(status)
  assert shown == "Done, 1 not sent: privacy check did not pass  -  0/1 sent"


def test_failure_reason_from_scrub_error(env):
  from openpilot.selfdrive.ui.bogpilot import log_upload_logic as L
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute", 0)
  up, clock = make(scrub=lambda a: {"ok": False, "error": "scrub failed rc=1"})
  link(up, clock)
  C.queue_upload("all_rlogs")
  assert run(up, clock, 5, until="done")[-1] == "done"
  status = C.read_status()
  assert status["last_error"] == "scrub failed rc=1"
  assert L.status_text(status) == "Done, 1 not sent: scrub failed rc=1  -  0/1 sent"


def test_success_status_has_no_reason(env):
  tmp, st = env
  synth.write_segment(tmp / "realdata", "synthroute", 0)
  up, clock = make()
  link(up, clock)
  C.queue_upload("all_rlogs")
  assert run(up, clock, 6, until="done")[-1] == "done"
  status = C.read_status()
  assert status["message"] == "Done" and status["last_error"] == "" and status["items_done"] == 1


def test_safe_error_is_short_and_private():
  from openpilot.system.bogpilot.log_upload import uploaderd as U
  assert U.safe_error("scrub failed rc=1") == "scrub failed rc=1"
  out = U.safe_error("cannot read /data/media/0/realdata/x/rlog.zst from git@github.com token " + "a" * 40 + " \u00b7")
  assert "/data" not in out and "git@github" not in out and "a" * 24 not in out and out.isascii()
  assert len(U.safe_error("x" * 500)) <= 80
