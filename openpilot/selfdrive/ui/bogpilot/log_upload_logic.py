"""Developer > BogPilot Log Upload (comma 3X and comma 4): display text and choices, no pyray, no network, no file writes.

The rows in log_upload_panel.py call these helpers; everything that writes goes through
openpilot.system.bogpilot.log_upload.common (small request files read by the uploader process).
"""
from __future__ import annotations

from openpilot.system.bogpilot.log_upload import common as C

SECTION_TITLE = "BogPilot Log Upload"
SECTION_NOTE = "Off by default. Sends only what you pick, cleaned on this device, car off and Wi-Fi only."
WHAT_OPTIONS = ("Error logs", "All rlogs", "One rlog")
WHAT_TO_KIND = {"Error logs": "errorlogs", "All rlogs": "all_rlogs", "One rlog": "rlog"}

ENABLE_DESCRIPTION = (
  "Lets you send error logs or drive logs (rlogs) to the BogPilot log server "
  "(realdata.bogpilot.app) when you press Upload. Off by default; nothing is ever sent on its own. "
  "Personal data (GPS, VIN, device IDs, cameras, audio, personal settings) is removed on this device first. "
  "Runs only while the car is off and only on Wi-Fi. Link this device once with the invite code you were given. Separate from comma connect and its upload settings."
)
LINK_DESCRIPTION = "Enter the one-time invite code from the BogPilot team to link this device. Unlink removes the link."

STATE_TEXT = {
  "idle": "Ready", "linking": "Linking", "waiting_network": "Waiting for Wi-Fi", "waiting": "Waiting",
  "scrubbing": "Removing personal data", "uploading": "Uploading", "paused": "Paused", "done": "Done",
  "cancelled": "Cancelled", "error": "Error",
}


def route_label(r: C.Route) -> str:
  return f"{C.fmt_time(r.start_time)}  -  {C.fmt_duration(r.duration_s)}  -  {C.fmt_size(r.size)}"


def segment_label(s: C.Segment) -> str:
  inc = "  (incomplete)" if s.incomplete else ""
  return f"Part {s.number}  -  {C.fmt_time(s.start_time)}  -  {C.fmt_size(s.size)}{inc}"


def route_options(routes: list[C.Route]) -> dict[str, C.Route]:
  out: dict[str, C.Route] = {}
  for r in routes:
    label = route_label(r)
    while label in out:              # two drives in the same minute: keep both selectable
      label += " "
    out[label] = r
  return out


def segment_options(route: C.Route) -> dict[str, C.Segment]:
  return {segment_label(s): s for s in route.segments}


def all_rlogs_confirm_text(segments: list[C.Segment], no_logging: bool = False) -> str:
  if not segments:
    return "No drive logs on this device." + (" No Logging is on, so drives are not recorded." if no_logging else "")
  total = sum(s.size for s in segments)
  return (f"<h1>Upload all rlogs?</h1><p>{len(segments)} one-minute parts, {C.fmt_size(total)}. "
          f"At about 1 MB/s on Wi-Fi this takes about {C.fmt_duration(C.estimate_seconds(total))}, plus the time to "
          "remove personal data. It pauses whenever the car is on and continues when it is off again.</p>")


def errorlogs_confirm_text(logs) -> str:
  if not logs:
    return "No error logs on this device."
  return (f"<h1>Upload error logs?</h1><p>{len(logs)} file(s), {C.fmt_size(sum(e.size for e in logs))}. "
          "System logs are not included.</p>")


def status_text(st: dict) -> str:
  if not st:
    return "Not running (turn on Log Upload, car off)"
  state = STATE_TEXT.get(str(st.get("state")), "Ready")
  msg = str(st.get("message") or "")
  parts = [msg or state]
  if st.get("items_total"):
    parts.append(f"{st.get('items_done', 0)}/{st['items_total']} sent")
  if st.get("state") == "uploading" and st.get("item_progress") is not None:
    parts.append(f"{int(float(st['item_progress']) * 100)} % of this part")
  # the finished message already says "Done, N not sent[: reason]", so do not repeat the count
  if st.get("items_failed") and "not sent" not in parts[0]:
    parts.append(f"{st['items_failed']} not sent")
  return "  -  ".join(parts)[:160]


def link_text(dev: dict | None) -> str:
  if not dev:
    return "Not linked"
  return f"Linked as {dev.get('label') or 'this device'}"
