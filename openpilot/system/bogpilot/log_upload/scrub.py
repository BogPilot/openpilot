"""BogPilot log upload: on-device PII scrub. No network.

rlog: the vendored BogPilot denylist sanitizer (sanitizer/sanitize_rlog.py, same rules as the tester upload site's
local tool), run against THIS build's own cereal schema, so there is no schema drift. Output is a replayable rlog.zst
and a counts-only summary. An item whose PII self-check fails is never uploaded.

Error logs: every line goes through the sanitizer's text redaction (VIN-like tokens, known identifiers, e-mail,
IP, MAC, home paths, identifier keywords), then a post-scrub check. The result is one tar.zst.

Run as a child process (python -m openpilot.system.bogpilot.log_upload.scrub ...) so a pycapnp failure or the memory
of a large segment never stays in the uploader process. Prints one JSON line; never prints a secret.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tarfile
import time
from pathlib import Path

MAX_ERRORLOG_BYTES = 8 * 1024 * 1024   # per file read cap
SECRET_PARAM_KEYS = ("CarVin", "DongleId", "HardwareSerial", "GithubUsername", "IMEI")
SECRET_STORE_KEYS = ("TeslaRadarDonorVin",)


def device_secrets() -> list[str]:
  """Identifiers of this device/car to redact if they ever appear in text. Kept in memory only."""
  out: list[str] = []
  try:
    from openpilot.common.params import Params
    p = Params()
    for k in SECRET_PARAM_KEYS:
      try:
        v = p.get(k)
      except Exception:
        continue
      if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
      if isinstance(v, str) and len(v.strip()) >= 5:
        out.append(v.strip())
  except Exception:
    pass
  try:
    from openpilot.common import bogpilot_store as bs
    for k in SECRET_STORE_KEYS:
      v = bs.read_text(k)
      if v and len(v.strip()) >= 5:
        out.append(v.strip())
  except Exception:
    pass
  return out


def _schema():
  from openpilot.cereal import log, CEREAL_PATH
  return ("0.11.2-device", Path(CEREAL_PATH), log)


def scrub_rlog(src: Path, out_dir: Path) -> dict:
  from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as S
  out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
  rec = S.run_one(src, out_dir, schema=_schema())
  s = rec["summary"]
  return {"ok": bool(rec["pass"]), "output": rec["output_path"], "summary": rec["summary_path"],
          "events": s["source_events"], "unparseable": s["unparseable_dropped"],
          "in_bytes": s["input"]["bytes"], "out_bytes": s["output"]["bytes"], "elapsed_s": s["elapsed_s"],
          "hits": sorted(s["pii_self_check"].get("hits", {}).keys()) if not rec["pass"] else []}


_POST_CHECK = (
  re.compile(r"(?<![A-Za-z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Za-z0-9])"),
  re.compile(r"(-?\d{1,3}\.\d{5,})[^0-9-]{1,30}(-?\d{1,3}\.\d{5,})"),
)


def scrub_text(text: str, secrets: list[str]) -> tuple[str, int]:
  from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as S
  out_lines, n = [], 0
  for line in text.splitlines():
    red, notes = S.redact_text(line, secrets)
    red = _POST_CHECK[1].sub("<redacted-coords>", red)
    n += len(notes) + (red != line and not notes)
    out_lines.append(red)
  return "\n".join(out_lines) + ("\n" if text.endswith("\n") else ""), n


def post_check(text: str, secrets: list[str]) -> list[str]:
  from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as S
  hits = []
  low = text.lower()
  if any(s and s.lower() in low for s in secrets):
    hits.append("known_identifier")
  if any(S.looks_like_vin(m.group(0)) for m in _POST_CHECK[0].finditer(text)):
    hits.append("vin_like")
  if _POST_CHECK[1].search(text):
    hits.append("coordinates")
  return hits


def scrub_errorlogs(files: list[Path], out_path: Path, secrets: list[str] | None = None) -> dict:
  import zstandard as zstd
  from openpilot.system.bogpilot.log_upload.sanitizer import sanitize_rlog as S
  t0 = time.monotonic()
  secrets = device_secrets() if secrets is None else secrets
  buf = io.BytesIO()
  n_files, n_red, hits = 0, 0, []
  with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
    for i, f in enumerate(files):
      try:
        fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
          raw = fh.read(MAX_ERRORLOG_BYTES)
      except OSError:
        continue
      text, n = scrub_text(raw.decode("utf-8", "replace"), secrets)
      h = post_check(text, secrets)
      if h:
        hits.extend(h)
        continue
      data = text.encode()
      # Archive names are neutral (index + kind + time stamp from a whitelisted file name only).
      base = f.name if re.fullmatch(r"\d{4}-\d{2}-\d{2}--\d{2}-\d{2}-\d{2}\.log", f.name) else "crash.txt"
      ti = tarfile.TarInfo(f"{i:03d}_{'error' if f.parent.name != 'crash' else 'crash'}_{base}")
      ti.size, ti.mtime, ti.mode = len(data), int(time.time()), 0o600
      tar.addfile(ti, io.BytesIO(data))
      n_files += 1
      n_red += n
  out_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
  fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
  with os.fdopen(fd, "wb") as fh:
    fh.write(zstd.ZstdCompressor(level=S.ZSTD_LEVEL, threads=S.zstd_threads()).compress(buf.getvalue()))
  return {"ok": n_files > 0, "output": str(out_path), "files": n_files, "skipped_with_hits": len(hits),
          "hits": sorted(set(hits)), "redactions": n_red, "out_bytes": out_path.stat().st_size,
          "elapsed_s": round(time.monotonic() - t0, 3)}


def main(argv: list[str]) -> int:
  try:
    os.nice(19)
  except OSError:
    pass
  if len(argv) >= 3 and argv[0] == "rlog":
    res = scrub_rlog(Path(argv[1]), Path(argv[2]))
  elif len(argv) >= 3 and argv[0] == "errorlogs":
    res = scrub_errorlogs([Path(a) for a in argv[2:]], Path(argv[1]))
  else:
    print(json.dumps({"ok": False, "error": "usage"}))
    return 2
  print(json.dumps(res, sort_keys=True))
  return 0 if res.get("ok") else 1


if __name__ == "__main__":
  sys.exit(main(sys.argv[1:]))
