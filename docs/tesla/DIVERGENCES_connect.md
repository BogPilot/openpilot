# Divergence: comma connect is restored (registration, athena, uploader, live stream, pairing)

Entry in the `docs/tesla/DIVERGENCES.md` style, kept in its own file so it can be folded into `DIVERGENCES.md`.
It reverses the removal that `DIVERGENCES_nologging.md` was written against.

### comma connect behaves as in stock openpilot 0.11.2
- Platforms: comma 3X (tici layouts) and comma 4 (mici layouts), every car. No car, panda, DBC or CAN change.
- Reference behavior: stock openpilot 0.11.2 and FrogPilot, which both register the device, run `athenad`, upload
  qlog/qcamera and boot logs, stream the cabin camera on request and offer QR pairing.
- Before this change: the port dropped all of it (no registration, no `athenad`, no uploader, no `webrtcd`, no stream
  encoder, no pairing UI, and the `PyJWT`, `websocket_client` and `teleoprtc` dependencies were removed).
- Our behavior:
  - Registration: `manager` calls `register()` and `hardwared` holds an unregistered device offroad, both as stock. A
    stored `UnregisteredDevice` or `offline-` id from earlier BogPilot builds is replaced (`is_placeholder_dongle_id`),
    since stock `register()` would otherwise keep it forever. The first boot needs internet.
  - Paired only: nothing goes to comma until the device is paired to a comma account. `system/manager/pairing.py`
    `is_paired()` reads the persistent `PrimeType` param (> -1) that the UI's `PrimeState` already keeps from comma's
    device API (5 s until paired, then 60 s). The manager adds no polling. Pairing itself needs neither athenad nor the
    uploader: `PairingDialog` signs the pairing token on the device with its own key and `PrimeState` uses comma's API
    directly. As soon as the UI sees the device is paired the manager loop starts both, with no restart; a device that was
    paired before starts them once the UI's first account lookup of the boot names the account the driver allowed. Until
    then (or while the car is on and the UI has not asked yet) both stay off. If the device is later unpaired both stop.
  - Driver's OK for the paired account: on top of the paired check, nothing goes to the comma account until the driver
    allows it on the device (`system/manager/comma_consent.py`). Reason: a used device can still be paired to its previous user's
    account, and stock then uploads to that account and opens the athena link for it with no prompt. While the
    device is paired to an account the driver has not answered for, the UI shows a prompt offroad that names the account
    (the email from `PrimeState`'s existing account lookup, no new request) with "Allow uploads to this account" and "Don't
    upload". The answer is stored as `allow|deny <account>` in the file-backed `BogPilotCommaUploadConsent`
    (`/data/params_bogpilot`, the prebuilt params library cannot take new keys), where `<account>` is a salted one-way
    hash of the comma user id (the email when there is none). The UI writes the current account's hash to
    `/dev/shm/bogpilot_comma_account` after each account lookup, so it is only trusted after this boot's lookup: a device
    re-paired while it was off stays held until the UI has seen the new account. A different account asks again. "Don't
    upload" keeps everything held; the Device page row (comma 3X: "Uploads to comma" under the comma connect row; comma 4:
    the "uploads to comma" card after the pairing card) shows the state and reopens the prompt to change it. The
    manager reads the two small files only while paired, in its existing loop; the UI keeps the state in memory.
  - For the manager a device paired to an account the driver has not allowed counts as unpaired (`paired()`), so
    athena never starts for it: no handshake (SIM, version, network calls), no swaglog forwarding, no file requests.
    The live stream (`IsLiveStreaming`) needs the same OK.
  - The account lookup (the comma API call that names the paired account) runs only while paired, once per run and once per new pairing, until
    the driver allows that account; after that it refreshes as stock. The pairing state check keeps its stock cadence
    (5 s unpaired, 60 s paired), so an unpair or a new pairing is still seen.
  - athena: `manage_athenad` is the first process again, gated by `comma_link_allowed` (paired, the driver's OK for the
    account, and not held by Disable Uploads, since athena can also send files when the account asks). `DaemonProcess`
    stays stock when no condition is given; with a condition, a running daemon is stopped once (SIGTERM to its process
    group, after checking its command line) when the gate closes, so "Don't upload", a new account or Disable Uploads takes
    effect without a reboot. It is skipped without a dongle id, as stock.
  - Uploader: stock rules once paired and allowed (qlog and qcamera.ts, boot logs, rlog and video only when requested in
    comma connect). The local `crash/` folder is not sent. The `uploader` process is started through `uploads_allowed`,
    the same `comma_link_allowed` gate as athena: paired, allowed, and not stopped by `DeviceManagement` + `NoUploads` (`DisableOnroadUploads` narrows that to onroad;
    `system/manager/nouploads.py`, read straight from params like `nologging.py`). Both params default to `0`. No settings
    row exists for them yet.
  - Live stream: `webrtcd`, `encoderd --stream` and `camerad` start only while `IsLiveStreaming` is set, which stock
    allows only offroad.
  - UI: `prime_state` polls comma's API every 5 s until the device is paired, then every 60 s (stock stays at 5 s).
    comma 3X: Pair Device row, comma connect status row, home pairing prompt. comma 4: pair to connect, account and
    prime pages, Finish setup alert. The 3X home prime panel, Firehose and the sidebar connect status stay removed.
- Not restored: Firehose, the pigeond comma AGPS proxy, the `tools/lib` connect tools.
- Dependencies: `pyproject.toml` and `uv.lock` are exactly stock again (they were pinned stock by
  `c3x_stock_models_f7db927.json`). The vendored `teleoprtc_repo/pyproject.toml` has the author email field removed.
- Registration stays stock: it sends the device's public key and hardware ids to get a dongle id, no drive data, and
  pairing needs the id.
- Tests: `system/manager/test/test_connect_restored.py`, `system/manager/test/test_comma_consent.py`,
  `selfdrive/ui/tests/test_comma_consent_ui.py`, `system/athena/tests`, `system/loggerd/tests/test_uploader.py`.
