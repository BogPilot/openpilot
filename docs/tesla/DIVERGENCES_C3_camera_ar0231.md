# comma 3 (tici): AR0231 camera sensor — divergences

References: comma openpilot release-tici `551d0884` (MIT): `system/camerad/sensors/ar0231.cc`,
`sensors/ar0231_registers.h`, the `AR0231` class in `sensors/sensor.h`, the probe in `cameras/spectra.cc`, and the
kernel header structs in `third_party/linux/include/media`. The probe order is release-tici's. Divergence from `bogpilot-tesla-fix`,
whose camerad knows only the OS04C10 (comma 3X) and OX03C10 (comma 4) sensors and so disables every camera on a
comma 3. Index entry for `DIVERGENCES_C3.md`.

## Why
- The comma 3 camera is an AR0231. Without a sensor class the probe fails on all three cameras ("FAILED bringup,
  disabling"), so no frames, no vision model, no driver monitoring.

## Ours
- `sensors/ar0231_registers.h`: byte copy of release-tici's start, stop and init register arrays (sha256 pinned by a
  test). No register, address or value was written by hand.
- `sensors/ar0231.cc`: release-tici's file with the credit comment and its include lines changed; every constant
  (probe id `0x3000 = 0x354`, 1928x1208 12-bit frames, 2 register rows and 10 stats rows, exposure 2..0x855, the 14-step
  analog gain table, dc gain 2.5, ISP black level, colour matrix, linearization, vignetting, gamma, per-port I2C
  address 0x20/0x30/0x20, the exposure registers and the exposure score) is unchanged. A test compares the file with
  the release-tici hash apart from those lines.
- `sensors/ar0231.h`: the class declaration, moved out of `sensor.h` so that file stays byte-identical. The unused
  `ar0231_register_lut` member is not carried over.
- `cameras/spectra.cc`: the probe chain becomes AR0231, OX03C10, OS04C10, the order release-tici uses. On a comma 3
  the first probe finds the camera, with no failed probes before it. The branch only runs on a comma 3, so the order
  of the other two does not matter here. A failed chain still disables that camera exactly as before.
- `cameras/bps_blobs.h`: index `1` (`ImageSensor::AR0231`) in `bps_cfg`, `bps_striping_output`, and `bps_settings`
  is populated with the 1928x1208 12-bit MIPI RAW BPS blobs (matching index `2`, `OX03C10`, which shares identical
  BPS geometry and matches `spectra.cc`'s linearization and gamma CDM configuration; `bps_cfg[1]` is also
  byte-identical to release-tici). Without index `1`, camera 2 (`ISP_BPS_PROCESSED`) passes zeroed IO config bytes
  to `cam-icp` (`CAM_ACQUIRE_DEV`) and aborts with `ETIMEDOUT`.
- `SConscript`: `sensors/ar0231.cc` joins the camerad build list (still not built on macOS).
- Nothing else in the camera path changed: the other sensors, `sensor.h`, `camera_qcom2.cc` (auto exposure, grey
  target), the ISP and frame code are pinned byte-identical by test. Frames are 1928x1208, the size the shipped
  `driving_warp_1928x1208` and `dm_warp_1928x1208` model warps are built for.
- Fail closed: the AR0231 object is only built by the probe chain, and this branch only runs on a comma 3
  (`DIVERGENCES_C3_device_id.md`).

## Not done here
- Resolved: the committed `camerad` is rebuilt from this source for AGNOS 18.4 and includes the AR0231 sensor.
- Brightness and frame rate on a real camera. Auto exposure is the shared code unchanged; its constants were not
  retuned for the AR0231 (release-tici ships the same shared code).
- The kernel side: the AR0231 sensor node in the boot image's device tree, the camera driver and the kernel header set
  must match what the stock AGNOS 12.8 boot provides. Unverified on comma 3 hardware.
- The big (Chestnut) driving model's `big_driving_warp_1928x1208` is not in the tree; that is a model task, not a
  sensor one.
- Probing on comma 3 hardware (bringup on the first probe) is unverified.
