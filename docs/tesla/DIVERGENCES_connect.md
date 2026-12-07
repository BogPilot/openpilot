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
    paired before starts them at boot, since `PrimeType` is persistent. Until the first answer from comma (or while the car
    is on and the UI has not asked yet) both stay off. If the device is later unpaired the uploader stops; an athenad that
    is already running stays up until the next manager restart (daemons are not stopped by the manager).
  - athena: `manage_athenad` is the first process again, gated by the paired check (`DaemonProcess(condition=paired)`;
    `DaemonProcess` stays stock when no condition is given). It is skipped without a dongle id, as stock.
  - Uploader: stock rules once paired (qlog and qcamera.ts, boot logs, rlog and video only when requested in comma
    connect). The local `crash/` folder is not sent. The `uploader` process is started through `uploads_allowed`: paired
    and not stopped by `DeviceManagement` + `NoUploads` (`DisableOnroadUploads` narrows that to onroad;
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
- Tests: `system/manager/test/test_connect_restored.py`, `system/athena/tests`, `system/loggerd/tests/test_uploader.py`.
