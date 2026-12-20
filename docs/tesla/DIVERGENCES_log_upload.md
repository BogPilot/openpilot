# Divergence: BogPilot Log Upload (opt-in, driver-picked upload of cleaned logs)

Entry in the `docs/tesla/DIVERGENCES.md` style, kept in its own file.

### Developer > BogPilot Log Upload: user-initiated upload of cleaned rlogs and error logs
- Platforms: every car, comma 3 (one manager process, rows in the Developer panel; no car, panda, safety, DBC, CAN,
  cereal or native binary change).
- Reference behavior: this branch has no log uploader and no comma account link, so drive logs can only leave the
  device by copying them off by hand. BogPilot Log Upload adds an opt-in way to send cleaned logs.
- Our behavior:
  - **Off by default.** `Developer > BogPilot Log Upload > Enable BogPilot Log Upload` (file-backed setting
    `/data/params_bogpilot/BogPilotLogUpload`; the prebuilt params library cannot store new keys). The process
    `bogpilot_log_uploadd` runs only when that is on **and** the car is off (`common.manager_condition`), so it is
    never running next to the driving processes. It runs at nice 19 / idle I/O and writes no Params.
  - **Its own switch.** It depends only on its own Developer toggle and on the car being off, and it does not pair
    the device to any account. It is always parked-only.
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
  - **Per-device identity, no shared secret.** The device is linked once with a one-time invite code (the only code a user types); the server
    then returns a random internal per-device token that is never shown or typed (stored in `/data/bogpilot_upload/device_token`, mode 600, never in Params,
    settings backups or logs). The server stores only its hash and can revoke it. No dongle ID or VIN is used as
    identity.
  - `deleter.py` skips a segment while it is being uploaded (`bogpilot_upload.lock`, the existing `*.lock` rule).
  - **Big CPU cluster while preparing logs.** While offroad with the screen asleep, `hardwared.py` keeps the big CPU cluster online only while the uploader status file in `/dev/shm` is fresh (under 30 s), reports active log preparation, and thermals are cool. `hardwared` stays the only writer of the CPU power-save setting; screen and speaker amplifier power-save are unchanged. `uploaderd` records whether preparation is active in the status file and refreshes it every 10 s during long preparation or upload steps.
- Tests: `system/bogpilot/log_upload/tests/` (lister, cleaning with synthetic values, end-to-end upload against a
  loopback server incl. resume, pause, cancel, Wi-Fi only, revoked device, deleter lock),
  `selfdrive/ui/tests/test_log_upload_panel.py` (Developer rows), and
  `system/manager/test/test_log_upload_gate.py` (frozen set of network modules, one allowed host, its own gate,
  no traffic without a queued request, uploader limits).
- Why: testers need a way to send full drive logs without copying files off the device by hand, with the personal
  data removed before anything leaves the car.
