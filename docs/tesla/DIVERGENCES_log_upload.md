# Divergence: BogPilot Log Upload (opt-in, driver-picked upload of cleaned logs)

Entry in the `docs/tesla/DIVERGENCES.md` style, kept in its own file.

### Developer > BogPilot Log Upload: user-initiated upload of cleaned rlogs and error logs
- Platforms: every car, comma 3X and comma 4 (one manager process, the same rows in the 3X Developer panel and as
  cards on the comma 4 Developer page; no car, panda, safety, DBC, CAN or cereal change).
- Reference behavior: stock openpilot's `system/loggerd/uploader.py` (restored with comma connect, see
  `DIVERGENCES_connect.md`) uploads qlogs and qcameras to comma's servers with the dongle-ID identity,
  and raw logs when asked from comma connect. BogPilot Log Upload is a separate tool and does not change that.
- Our behavior:
  - **Off by default.** `Developer > BogPilot Log Upload > Enable BogPilot Log Upload` (file-backed setting
    `/data/params_bogpilot/BogPilotLogUpload`; the prebuilt params library cannot store new keys). The process
    `bogpilot_log_uploadd` runs only when that is on **and** the car is off (`common.manager_condition`), so it is
    never running next to the driving processes. It runs at nice 19 / idle I/O and writes no Params.
  - **Its own switch.** It does not follow the comma uploader's Disable Uploads settings (`NoUploads`,
    `DisableOnroadUploads`) or comma pairing (`system/manager/pairing.py`), and they do not follow it, so the comma
    connect upload defaults can be chosen on their own. It works on an unpaired device and does not pair it. It is
    always parked-only, the strictest form of Disable Onroad Uploads.
  - **Nothing is sent on its own.** Only an item the user picks and confirms: Error logs (Python crash tracebacks
    in `/data/error_logs` and native crash reports in `realdata/crash`; system logs are not included), All rlogs,
    or One rlog (drive list with date, time, length and size, then the one-minute part). Pause and Cancel are on
    the same screen. Videos are never uploaded.
  - **Cleaned on the device first, no raw option.** rlogs go through the vendored BogPilot rlog cleaner (the same
    rules as the tester upload site's 1.78.3 tool) using the running build's cereal schema: GPS/GNSS/nav fixes,
    cameras, audio and personal params are dropped; VIN, dongle and serials, Wi-Fi network names, wall clock and log
    paths are cleared; VIN/odometer/clock CAN data is removed or zeroed while the CAN frames card needs stay
    (carState stays valid on replay); diagnostic frames are filtered after ISO-TP reassembly. An item whose
    self-check fails is not uploaded. Error-log text gets the same redaction plus a post-scrub check. Route names are
    not sent (a keyed hash groups parts of one drive).
  - **Wi-Fi only.** No upload on cellular or a metered connection (`deviceState.networkType/networkMetered`).
    2 MB resumable chunks with checksums (an upload started earlier with 8 MB chunks still resumes), at most 16 Mbps, and it keeps 6 GB free.
  - **One server.** `client.py` is the only module of the feature that opens connections, and only to
    `https://realdata.bogpilot.app` with verified TLS and no redirects.
  - **Per-device identity, no shared secret.** The device is linked once with a one-time invite code (the only code a person types: 8 letters and numbers
    from the BogPilot team); the server then returns a random per-device token that stays on the device, is not shown in the menu and is
    never typed (stored in `/data/bogpilot_upload/device_token`, mode 600, never in Params,
    settings backups or logs). The server stores only its hash and can revoke it. No dongle ID or VIN is used as
    identity.
  - `deleter.py` skips a segment while it is being uploaded (`bogpilot_upload.lock`, the existing `*.lock` rule).
- Tests: `system/bogpilot/log_upload/tests/` (lister, cleaning with synthetic values, end-to-end upload against a
  loopback server incl. resume, pause, cancel, Wi-Fi only, revoked device, deleter lock),
  `selfdrive/ui/tests/test_log_upload_panel.py` (3X rows and comma 4 cards), and
  `system/manager/test/test_log_upload_gate.py` (frozen set of network modules, one allowed host, its own gate in
  both directions next to the comma uploader, no traffic without a queued request, uploader limits).
- Why: testers need a way to send full drive logs without copying files off the device by hand, with the personal
  data removed before anything leaves the car.
