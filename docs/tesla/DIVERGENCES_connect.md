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
  - athena: `manage_athenad` is the first process again; it is skipped without a dongle id, as stock.
  - Uploader: stock rules (qlog and qcamera.ts, boot logs, rlog and video only when requested in comma connect). The
    local `crash/` folder is not sent. The stock `uploader` process is started through `uploads_allowed`, which stops it
    when `DeviceManagement`, `NoUploads` (and `DisableOnroadUploads` while offroad) are set (`system/manager/nouploads.py`,
    read straight from params like `nologging.py`). Both params default to `0`, so the default is stock. No settings row
    exists for them yet.
  - Live stream: `webrtcd`, `encoderd --stream` and `camerad` start only while `IsLiveStreaming` is set, which stock
    allows only offroad.
  - UI: `prime_state` polls comma's API every 5 s until the device is paired, then every 60 s (stock stays at 5 s).
    comma 3X: Pair Device row, comma connect status row, home pairing prompt. comma 4: pair to connect, account and
    prime pages, Finish setup alert. The 3X home prime panel, Firehose and the sidebar connect status stay removed.
- Not restored: Firehose, the pigeond comma AGPS proxy, the `tools/lib` connect tools.
- Dependencies: `pyproject.toml` and `uv.lock` are exactly stock again (they were pinned stock by
  `c3x_stock_models_f7db927.json`). The vendored `teleoprtc_repo/pyproject.toml` has the author email field removed.
- Tests: `system/manager/test/test_connect_restored.py`, `system/athena/tests`, `system/loggerd/tests/test_uploader.py`.
