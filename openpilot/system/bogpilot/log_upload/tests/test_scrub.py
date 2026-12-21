from pathlib import Path

from openpilot.system.bogpilot.log_upload import scrub as S
from openpilot.system.bogpilot.log_upload.tests import synth


def test_rlog_scrub_removes_vin_dongle_gps_keeps_can(tmp_path):
  d = synth.write_segment(tmp_path, "synthroute-a", 0)
  res = S.scrub_rlog(d / "rlog.zst", tmp_path / "out")
  assert res["ok"] and res["hits"] == []
  import zstandard as zstd
  raw = zstd.ZstdDecompressor().decompress(Path(res["output"]).read_bytes(), max_output_size=1 << 26)
  assert synth.SYN_VIN.encode() not in raw and synth.SYN_DONGLE.encode() not in raw
  from openpilot.cereal import log
  evs = list(log.Event.read_multiple_bytes(raw))
  kinds = [e.which() for e in evs]
  assert "gpsLocationExternal" not in kinds
  cans = [c for e in evs if e.which() == "can" for c in e.can]
  assert len(cans) == 200 and all(c.address == 0x101 for c in cans)        # 0x508 VIN page removed
  init = next(e for e in evs if e.which() == "initData").initData
  assert init.dongleId == "" and all(p.key != "DongleId" for p in init.params.entries)


def test_text_scrub_and_post_check():
  text = f"x {synth.SYN_VIN} y {synth.SYN_LAT}, {synth.SYN_LON} z /home/someone/a 10.1.2.3\n"
  out, n = S.scrub_text(text, ["MYSECRETID"])
  assert synth.SYN_VIN not in out and str(synth.SYN_LAT) not in out and "/home/someone" not in out and "10.1.2.3" not in out
  assert n >= 3 and S.post_check(out, ["MYSECRETID"]) == []
  assert S.post_check(f"vin {synth.SYN_VIN}", []) == ["vin_like"]
  assert S.post_check("id MYSECRETID", ["MYSECRETID"]) == ["known_identifier"]
