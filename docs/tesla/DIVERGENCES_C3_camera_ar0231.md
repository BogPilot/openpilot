# comma 3 (tici): AR0231 camera sensor — divergences

References: comma openpilot release-tici `551d0884` (MIT): `system/camerad/sensors/ar0231.cc`,
`sensors/ar0231_registers.h`, the `AR0231` class in `sensors/sensor.h`, the probe in `cameras/spectra.cc`, and the
kernel header structs in `third_party/linux/include/media`. The probe order comes from behaviour of the dragonpilot
build (its shipped `camerad` tries the AR0231 last); nothing was copied from it. Divergence from `bogpilot-tesla-fix`,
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
- `cameras/spectra.cc`: the probe chain becomes OS04C10, OX03C10, AR0231. A camera that already answers as either of
  the others never reaches the AR0231 probe, so a comma 3X or comma 4 sees no new I2C traffic; release-tici probes
  AR0231 first. A failed chain still disables that camera exactly as before.
- `SConscript`: `sensors/ar0231.cc` joins the camerad build list (still not built on macOS).
- Nothing else in the camera path changed: the other sensors, `sensor.h`, `camera_qcom2.cc` (auto exposure, grey
  target), the ISP and frame code are pinned byte-identical by test. Frames are 1928x1208, the size the shipped
  `driving_warp_1928x1208` and `dm_warp_1928x1208` model warps are built for.
- Fail closed: the AR0231 object is only built by the probe chain, and this branch only runs on a comma 3
  (`DIVERGENCES_C3_device_id.md`).

## Not done here
- The committed `camerad` binary is a prebuilt ARM executable; it contains no AR0231 until it is rebuilt from this
  source. Until then a comma 3 still runs the old binary and its cameras stay disabled.
- Brightness and frame rate on a real camera. Auto exposure is the shared code unchanged; its constants were not
  retuned for the AR0231 (release-tici ships the same shared code).
- The kernel side: the AR0231 sensor node in the boot image's device tree, the camera driver and the kernel header set
  must match what the stock AGNOS 12.8 boot provides. Not checked without a device.
- The big (Chestnut) driving model's `big_driving_warp_1928x1208` is not in the tree; that is a model task, not a
  sensor one.
- Probing on a real comma 3: the OS04C10 and OX03C10 probes now run first and fail before the AR0231 probe succeeds
  (a short power cycle, about 40 ms, per failed probe per camera). release-tici's order has the AR0231 succeed
  first, so these failed probes are new on a comma 3. The failure path is the one a comma 4 already takes when its
  first probe misses, but it has not been run on a comma 3 here.
