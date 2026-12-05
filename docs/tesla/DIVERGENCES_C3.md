# comma 3 (tici) branch: divergences from bogpilot-tesla-fix

This branch (`bogpilot-tesla-c3`) is maintained on its own for the comma 3 (device tree model `comma tici`) only.
Shared files are edited in place, support for the comma 3X (tizi) and comma 4 (mici) is dropped on this branch, and
anything that is not a comma 3 must fail closed. The comma 3X and comma 4 branches are not changed by anything here.

Synced with bogpilot-tesla-fix at: `41b7570533cd3d5f7651083e801d66b1daa8601e`

References:
- BogPilot `bogpilot-tesla-fix` at the commit above: the base. Every entry below is a difference from it.
- comma `release-tici` at `551d088497144425feb14299c6d725b63f1b942e` (openpilot 0.10.0, the stock comma 3 release,
  MIT licence, Copyright (c) 2018, Comma.ai, Inc.). comma code reused from it is credited in the entry that uses it.
- dragonpilot 0.11.1 at `3e8edb7e3d6d8fb0393f0604ee3954ee328857f5`: read only to understand how it runs on a comma 3.
  No dragonpilot code is copied into this branch; where an entry says "same behaviour as dragonpilot", the code here
  is written from the documented behaviour or from comma MIT sources.

Tesla car code, panda safety, longitudinal gates, IC and BSM handling are unchanged from the base unless an entry says
otherwise. The Tesla reference forks (BogPilot, Tinkla / BogGyver, NAP) are credited in `DIVERGENCES.md`.

How to check: `python3 tools/bogpilot/c3_divergence_report.py` lists every path changed since the sync commit, with a
category, a hunk count and the committed binaries that changed, and prints `VERDICT: PASS` only when every changed
path is covered by the path index below. Exit 0 = PASS, 1 = FAIL, 2 = usage or git error.

## Path index
Every path changed since the sync commit must be covered by one of these lines (an exact path or a glob; `**` matches
across directories). Each line names the entry that explains the change.

- `docs/tesla/DIVERGENCES_C3.md`: this file.
- `README.md`: "Branch scaffolding".
- `tools/bogpilot/c3_divergence_report.py`: "Branch scaffolding".
- `tools/bogpilot/tests/test_c3_divergence_report.py`: "Branch scaffolding".
- `openpilot/system/ui/lib/application.py`: "UI frame rate on the comma 3".
- `openpilot/system/ui/tests/__init__.py`: "UI frame rate on the comma 3".
- `openpilot/system/ui/tests/test_c3_tici_fps.py`: "UI frame rate on the comma 3".
- `openpilot/selfdrive/ui/soundd.py`: "Alert volume curve on the comma 3".
- `openpilot/selfdrive/ui/tests/test_c3_tici_soundd.py`: "Alert volume curve on the comma 3".
- `openpilot/common/hardware/comma/amplifier.py`: "Speaker amplifier configuration on the comma 3".
- `tools/bogpilot/tests/test_c3_amplifier.py`: "Speaker amplifier configuration on the comma 3".
- `openpilot/common/hardware/comma/updater`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/common/hardware/comma/updater_magic`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/common/hardware/comma/updater_weston`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `tools/bogpilot/tests/test_c3_updater_wrapper.py`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/system/manager/process.py`: "UI restart after a crash".
- `openpilot/system/manager/process_config.py`: "UI restart after a crash".
- `tools/bogpilot/tests/test_c3_ui_restart.py`: "UI restart after a crash".
- `launch_chffrplus.sh`: "Bounded AGNOS updater loop at first boot"; the start-up device guard call is in `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_agnos_update_loop.py`: "Bounded AGNOS updater loop at first boot".
- `openpilot/selfdrive/ui/installer/installer.cc`: "Installer refuses every device but the comma 3".
- `openpilot/selfdrive/ui/installer/installer_logic.h`: "Installer refuses every device but the comma 3".
- `openpilot/selfdrive/ui/installer/tests/test_installer_logic.cc`: "Installer refuses every device but the comma 3".
- `tools/bogpilot/tests/test_c3_installer_refusal.py`: "Installer refuses every device but the comma 3".
- `tools/bogpilot/c3_installer_elf_check.py`: "Installer ELF check".
- `tools/bogpilot/tests/test_c3_installer_elf_check.py`: "Installer ELF check".
- `openpilot/selfdrive/ui/SConscript`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `tools/bogpilot/tests/test_c3_installer_variants.py`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `docs/tici/INSTALLER.md`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `docs/tesla/DIVERGENCES_C3_device_id.md`: device identification, see "Per-feature divergence files".
- `launch_env.sh`: device identification (`c3_require_tici`), `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/device_id.h`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/device_id.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/hardware.h`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/hardware.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/system/manager/manager.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/system/manager/test/test_manager.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/c3_device_id_test.cc`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/c3_stub/**`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_device_id.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_device_id_cpp.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_launch_guard.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_manager_gate.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `docs/tici/BETA_TESTING.md`: "Beta-test guide and measurement script".
- `tools/bogpilot/c3_measure.py`: "Beta-test guide and measurement script".
- `tools/bogpilot/tests/test_c3_measure.py`: "Beta-test guide and measurement script".
- `tools/bogpilot/rc_package.py`: "Packaging: updater script and gated updater prebuilts".
- `tools/bogpilot/tests/test_c3_rc_package_updater.py`: "Packaging: updater script and gated updater prebuilts".

## Per-feature divergence files
Some changes are explained in their own file next to this one, in the same entry format. They are part of this record,
and their paths are listed in the index above.

- `docs/tesla/DIVERGENCES_C3_device_id.md`: positive comma 3 identification from the device tree model; refusal at
  start-up (`launch_env.sh` `c3_require_tici`, called first in `launch_chffrplus.sh`), in the manager and in
  `hardware.h`.

## Committed binaries
Every committed binary that differs from the base is listed here with its sha256 and source. Each one must pass the
release-artifact gate on the exact outgoing tree before any release: the bytes must match the cited source, and binaries
built from this tree must be newer than their last source change.

- `openpilot/common/hardware/comma/updater_weston`: sha256
  `eba5f44e6a763e1f74d1c718993218adcc72cba4caafe99b595fa701151a4c54`, 10,448,792 bytes, ELF 64-bit aarch64. Byte copy
  of comma `release-tici` `system/hardware/tici/updater` at `551d088497144425feb14299c6d725b63f1b942e` (git blob
  `5773489ecaa783d455c6b9cd39a40d74afdd6373`), openpilot 0.10.0, MIT. Not built from this tree: the gate must check the
  bytes against that blob, not a rebuild. **Release-artifact gate: pending.**
- `openpilot/common/hardware/comma/updater_magic`: sha256
  `f92c0a9b41613e063b6a1cd086729f5555d9df6482249e171ed1e276272cad7d`, 24,709,520 bytes. The same bytes as the base's
  `openpilot/common/hardware/comma/updater` (renamed only; the report lists it as added and the old name as replaced by
  the wrapper script). **Release-artifact gate: pending** (unchanged bytes; it still has to run on AGNOS 18.4).
- Packaging: `tools/bogpilot/rc_package.py` treats `openpilot/common/hardware/comma/updater` as the wrapper script and
  the two binaries above as gated prebuilts; see "Packaging: updater script and gated updater prebuilts".

## Branch scaffolding: divergence doc, report tool, README section
- Platforms: comma 3 only (this branch).
- Reference behavior: bogpilot-tesla-fix has no comma 3 branch notes and no per-branch divergence check.
- Our behavior: this file records every divergence from the base. `tools/bogpilot/c3_divergence_report.py` (new) lists
  every changed path against the commit on the sync line above and fails unless each one is in the path index. The
  README gets a short "comma 3 only" section at the top.
- Why: the branch is kept separately from bogpilot-tesla-fix, so each difference has to be visible and explained, and
  upstream syncs need a recorded starting point.
- Safety-relevant: no runtime change. The report fails closed: a missing doc, a missing sync line or an undocumented
  path is a FAIL.
- Tests: `tools/bogpilot/tests/test_c3_divergence_report.py` (empty diff gives zero entries; a synthetic undocumented
  change fails; added, modified, deleted and binary files are all listed; this tree passes).
- Credits: BogPilot `docs/tesla/DIVERGENCES.md` entry format.

## UI frame rate on the comma 3
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/system/ui/lib/application.py:25` sets a 20 FPS target for `tizi`
  and 60 FPS for everything else, so a comma 3 would target 60. Stock comma 3 (`release-tici`) used a Qt UI, not this
  raylib UI. dragonpilot 0.11.1 (`system/ui/lib/application.py:25`) targets 20 FPS on the comma 3.
- Our behavior: the table is `{'tici': 20}`; any other device falls back to 60 (and is refused at start-up on this
  branch). The `FPS` environment override is unchanged.
- Why: the comma 3 GPU is older than the comma 3X's; 20 FPS is the target already used on the comma 3X. Not measured on
  a comma 3 yet: the beta-test measurement script records `uiDebug.frameTimeMillis`.
- Safety-relevant: no. Display rate only; no alert, control or panda change.
- Tests: `openpilot/system/ui/tests/test_c3_tici_fps.py`.
- Credits: comma openpilot raylib UI (MIT); behaviour as dragonpilot, no code copied.

## Alert volume curve on the comma 3
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/selfdrive/ui/soundd.py:115-118` uses `AMBIENT_DB = 30` and
  `VOLUME_BASE = 10` on `tizi`, and 22 / 20 elsewhere. Stock comma 3 (`release-tici` `selfdrive/ui/soundd.py:23,124-125`)
  uses `AMBIENT_DB = 30`, `DB_SCALE = 30` and `math.pow(10, clip(volume) - 1)`.
- Our behavior: on `tici` the branch uses `AMBIENT_DB = 30` and `VOLUME_BASE = 10`, so the ambient-to-volume curve is the
  stock comma 3 curve exactly. BogPilot's per-alert volume settings and safety floors are unchanged.
- Why: the comma 3 speaker was tuned by comma for that curve; keep the stock driver-audible behaviour.
- Safety-relevant: yes (alert audibility). It matches stock comma 3; the BogPilot alert safety floors still apply.
- Tests: `openpilot/selfdrive/ui/tests/test_c3_tici_soundd.py` (constants, unchanged defaults, curve equal to the stock
  formula across 0-85 dB).
- Credits: comma `release-tici` soundd (MIT); dragonpilot 0.11.1 `selfdrive/ui/soundd.py:33-34` read for comparison
  (it keeps AMBIENT_DB 24 on the comma 3; this branch follows stock instead).

## Speaker amplifier configuration on the comma 3
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/common/hardware/comma/amplifier.py` writes one fixed table, which is
  comma's base table plus the comma 3X (`tizi`) speaker table (left and right speakers, no EQ), whatever the device.
  Stock comma 3 (`release-tici` `system/hardware/tici/amplifier.py:9-24,63-75,142-156`) writes the base table plus a
  `tici` table (right speaker only, volume 0x1c, DAI2 EQ on with five EQ bands) chosen by the device tree model.
- Our behavior: `BASE_CONFIG` is unchanged and `CONFIGS` holds only the stock `tici` table, with comma's `EQParams` /
  `configs_from_eq_params` helpers. `initialize_configuration(model=None)` reads the model from
  `/sys/firmware/devicetree/base/model` when not given. Any model other than `tici` (including an unreadable model) gets
  no configuration: it returns False and no I2C register is written. Callers in `hardware.py` are unchanged; a False
  result is already reported as the existing amplifier-setup warning, which never blocks engaging.
- Why: the comma 3X table drives a left speaker channel and EQ settings that do not match the comma 3 hardware; the
  stock comma 3 values are the ones comma shipped for it. Fail closed on any other device.
- Safety-relevant: low (alert audibility on the comma 3). Both tables are byte-for-byte equal to stock (sha256 pins in
  the test).
- Tests: `tools/bogpilot/tests/test_c3_amplifier.py` (tables equal stock; write order with shutdown first and last; no
  left-speaker register on the comma 3; every other model refused with no I2C access; model parsing).
- Credits: comma `release-tici` amplifier.py (MIT, Copyright (c) 2018, Comma.ai, Inc.).

## AGNOS update screen on stock AGNOS 12.8 (updater wrapper)
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `launch_chffrplus.sh:27-29` runs `openpilot/common/hardware/comma/updater`
  (a Python zipapp that gets the display from AGNOS `magic` over `/tmp/drmfd.sock`). A comma 3 starts from stock AGNOS
  12.8, where weston owns the display and there is no `magic`, so that updater cannot draw the AGNOS update progress.
  Stock comma 3 (`release-tici` `system/hardware/tici/updater`) is a Wayland client for weston. dragonpilot 0.11.1
  (`system/hardware/tici/updater:13-17`) switches between the two by `systemctl is-active --quiet weston-ready`.
- Our behavior: the old zipapp is renamed `updater_magic` (bytes unchanged), the stock comma 3 updater is added as
  `updater_weston` (bytes unchanged), and `updater` is a new 30-line bash wrapper written for this branch: it requires
  exactly two arguments, runs `updater_weston` when `weston-ready` is active and `updater_magic` otherwise (including
  when `systemctl` is missing), passes the arguments through with `exec`, and exits 1 without running anything on bad
  arguments or a missing or non-executable updater. The path called by `launch_chffrplus.sh` is unchanged.
- Why: without it the first boot on stock 12.8 shows no update progress, or the update never starts.
- Safety-relevant: device bring-up only (which updater UI runs during the AGNOS install); no driving code. What gets
  flashed is decided by `agnos.py` and the manifest, not by this wrapper.
- Tests: `tools/bogpilot/tests/test_c3_updater_wrapper.py` (sha256 and size pins, ELF aarch64 header, fake systemctl:
  weston-ready active, inactive, no systemctl; bad argument counts; missing or non-executable updater; launch path
  unchanged; shellcheck when installed). Not run on a comma 3 yet.
- Credits: comma `release-tici` updater (MIT). Selection behaviour as dragonpilot, no code copied.

## UI restart after a crash
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/system/manager/process.py` (`ensure_running`, `start`) never
  relaunches a process that exited on its own: `start()` returns while `proc` is set, so a crashed `ui` stays down
  until the manager restarts. dragonpilot 0.11.1 (`system/manager/process.py:70,171,178,257`,
  `process_config.py:101`) relaunches `ui` when it has died.
- Our behavior: `ManagerProcess.restart_if_crash` (default False) and a `restart_if_crash` argument on `PythonProcess`.
  `ensure_running` calls the new `restart_if_crashed()` for each process that should run: if it is marked, has exited
  and is not being stopped, the crash is logged with its exit code and the process is cleared so the same loop starts
  it again. Restarts of one process are at least `CRASH_RESTART_MIN_INTERVAL` (2 s) apart, so a UI that crashes at once
  cannot respawn on every manager loop. Only `ui` is marked (`process_config.py`). Every other process is unchanged.
- Why: on the comma 3 the UI runs on a new display stack (AGNOS 18.4 userspace on the comma 3 kernel); an EGL or
  display failure would otherwise leave the boot background on screen with no driving UI until a reboot.
- Safety-relevant: low. The UI shows alerts, so bringing it back is protective; control, panda and alert generation
  do not depend on the UI process. The rate limit is stricter than dragonpilot (which has none).
- Tests: `tools/bogpilot/tests/test_c3_ui_restart.py` (crashed ui relaunched; crashed unmarked Python and native
  processes stay down; rate limit; not restarted when it should not run; running ui untouched; only ui is marked).
- Credits: behaviour as dragonpilot, written for this branch; no code copied.

## Bounded AGNOS updater loop at first boot
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `launch_chffrplus.sh:27-29` runs the updater in `while true`, with no log of
  each exit, so a failing updater respawns forever with nothing on screen. Stock comma 3 (`release-tici`
  `launch_chffrplus.sh`) does the same.
- Our behavior: `agnos_init` calls the new `agnos_update_bounded`, which runs the updater at most
  `AGNOS_UPDATE_MAX_TRIES` times (default 10), `AGNOS_UPDATE_RETRY_DELAY` seconds apart (default 10), and appends one
  UTC-stamped line per exit (exit code, try number) to `/data/log/agnos_c3_updater_<UTC>.log` and the launch output.
  After the last failure it logs that openpilot was not started and `agnos_init` sleeps forever: openpilot is never
  started on an AGNOS version the branch was not made for. A reboot starts the count again. The updater itself still
  reboots the device on success.
- Why: a first-boot update that cannot run (for example the wrong updater UI for the display stack) has to stop and
  leave a log instead of spinning; SSH stays up for diagnosis.
- Safety-relevant: device bring-up only. Fails closed: no path from a failed update to starting openpilot.
- Tests: `tools/bogpilot/tests/test_c3_agnos_update_loop.py` (exactly N tries for exit codes 1, 0 and 137, one log
  line per try plus the final line, default 10 tries, `agnos_init` halts after the failure branch, script syntax).
- Credits: written for this branch.
- Open: the try count and delay are a first choice; the partition-swap hardening in `agnos.py` may set its own retry
  bound, and the two should agree.

## Installer refuses every device but the comma 3
- Platforms: comma 3 (refusal shown on every other device).
- Reference behavior: bogpilot-tesla-fix `openpilot/selfdrive/ui/installer/installer.cc` reads the device tree model
  only to choose the screen layout (`big_ui` for tici or tizi) and installs on any device. Stock comma 3
  (`release-tici` `selfdrive/ui/installer/installer.cc`) has no device check either.
- Our behavior: `installer::device_supported()` (new, `installer_logic.h`) accepts only the model `tici`. Before
  anything else runs (also before the "finishing setup" path when `/data/continue.sh` exists), any other device, or a
  model that cannot be read, gets a "Wrong device" screen ("<branch> is for the comma 3 only. This device is <model>.
  Nothing was downloaded or installed."), a `refused:` line in `/data/bogpilot_installer.log`, and the installer exits
  1, so AGNOS returns to setup. Nothing is cloned and `/data/continue.sh` is not written. The comma 3 path is unchanged.
  Under `INSTALLER_TEST` the model file is read under `INSTALLER_TEST_ROOT`, like the other test paths.
- Why: defence in depth. The branch's own start-up guard is the real protection; the installer is the first place a
  wrong device can be stopped before a download.
- Safety-relevant: fails closed; no change to driving code.
- Tests: `openpilot/selfdrive/ui/installer/tests/test_installer_logic.cc` (accept and refuse cases);
  `tools/bogpilot/tests/test_c3_installer_refusal.py` (host build with `INSTALLER_TEST` and a fake git: tizi, mici,
  look-alike and missing or empty models are refused with no git call and nothing written; refused even with an
  existing install; tici goes on to clone `bogpilot-tesla-c3` from `https://github.com/BogPilot/openpilot.git`).
- Credits: BogPilot installer; written for this branch.

## Installer ELF check
- Platforms: comma 3 (build tooling, host only).
- Reference behavior: bogpilot-tesla-fix only checks an installer's size at build time (`selfdrive/ui/SConscript`).
- Our behavior: `tools/bogpilot/c3_installer_elf_check.py` (new) reads a built installer without running it: ELF64
  aarch64, the `NEEDED` libraries, the highest `GLIBC_` version it needs (default limit 2.39, the glibc of AGNOS 12.8
  and 18.4), and the patchable repository and branch fields (`https://github.com/BogPilot/openpilot.git?` and
  `bogpilot-tesla-c3?`). Profile `weston` (stock AGNOS 12.8 / 13 and older) needs `libwayland-client` and
  `libwayland-egl` and must not link `libdrm` or `libgbm`; profile `drm` (AGNOS 14 and newer) needs `libdrm`, allows
  but does not need `libgbm`, and fails on any Wayland library (`libwayland-*`).
- Why: the installer served to a stock comma 3 has to be a Wayland client; the current DRM installer cannot draw on
  AGNOS 12.8 because weston holds the display and there is no `magic`. This catches the wrong variant before it is
  published.
- Safety-relevant: no runtime change.
- Tests: `tools/bogpilot/tests/test_c3_installer_elf_check.py` (synthetic ELF files for pass and fail cases of each
  rule, including `drm` with `libdrm` only, `libdrm` plus `libgbm`, no `libdrm`, and each Wayland library; CLI exit
  codes; and the committed aarch64 `updater_weston` parsed for real).
- Credits: written for this branch. The library sets follow comma's stock installers: the AGNOS 12.8 one links
  `libwayland-client.so.0`, `libwayland-egl.so.1`, `libEGL_adreno.so`, `libGLESv2_adreno.so` (GLIBC 2.29 at most).

## comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/selfdrive/ui/SConscript:16-36` builds `installer_bogpilot` and
  `installer_bogpilot_fix`, both with the raylib comma DRM backend (`raylib_comma`, `GLESv2`, `EGL`, `gbm`, `drm`),
  which gets the display from AGNOS `magic`. A stock comma 3 on AGNOS 12.8 has weston and no `magic`. Stock comma 3
  (`release-tici` `selfdrive/ui/SConscript:66-98`) linked its installer against a Wayland raylib with `raylib`,
  `GLESv2`, `wayland-client`, `wayland-egl` and `EGL` on larch64.
- Our behavior: only this branch's installer is built: `installer_bogpilot_c3` (DRM, unchanged libraries, for AGNOS 14
  and newer) and, only when `C3_WESTON_RAYLIB_DIR` points at a Wayland-platform raylib (`include/raylib.h`,
  `lib/libraylib.a`) for the AGNOS 12.8 userspace, `installer_bogpilot_c3_weston` with the stock comma 3 library set
  and `INSTALLER_WESTON=1`. Same `installer.cc`; it logs `variant=weston` or `variant=drm` at start. The default build is
  unchanged apart from the installer list. `docs/tici/INSTALLER.md` describes the routes and what the
  installer.bogpilot.app host would need; nothing here changes the host.
- Why: the installer a stock comma 3 downloads has to be a Wayland client, while a comma 3 that already runs this
  branch's AGNOS 18.4 needs the DRM one.
- Safety-relevant: no driving code. Both variants refuse every device but the comma 3.
- Tests: `tools/bogpilot/tests/test_c3_installer_variants.py` (installer list, DRM libraries unchanged, Wayland
  libraries and defines, opt-in guard, variant logged by host builds of both). Not built for a device yet: the
  `weston` variant needs a build environment that does not exist yet, and every built file must pass
  `tools/bogpilot/c3_installer_elf_check.py`.
- Credits: comma `release-tici` installer build (MIT); BogPilot installer.

## Beta-test guide and measurement script
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix has no comma 3 test guide or measurement tool.
- Our behavior: `docs/tici/BETA_TESTING.md` (new) gives the forward-only path from stock (0.10.0 on AGNOS 12.8, SSH
  with the tester's key, power and a PC ready for flash.comma.ai, install address and fallback, do not interrupt the
  AGNOS step, what to send back), the black-screen checks and the way back to stock. `tools/bogpilot/c3_measure.py`
  (new) runs on the device: it reads the model, `/VERSION`, kernel version, boot slot, memory, NVMe mounts, AGNOS logs
  and `arm-smmu` faults, and samples `deviceState` (`cpuTempC`, `gpuTempC`, `thermalZones`, `memoryUsagePercent`,
  `started`), `uiDebug` (`frameTimeMillis`, message rate), `modelV2` (`frameDropPerc`, `modelExecutionTime`) and the
  camera states (`frameId` rate). With `--wait-ui` it records the uptime at the first UI frame (boot to UI). Times are
  US Eastern, temperatures °F; it flags a GPU at or over 203 °F. It writes only its own JSON and text report.
- Why: every comma 3 claim has to come from a measurement on a tester's device; we have no comma 3.
- Safety-relevant: no runtime change; the script is read-only and never runs sudo.
- Tests: `tools/bogpilot/tests/test_c3_measure.py` (°F, ET with and without zoneinfo including the DST switch hours,
  parsers, sampling with a fake message source and clock, boot-to-UI, report files only in the output folder, a
  failed message sample still writes the report).
- Credits: field names from this tree's `openpilot/cereal/log.capnp` and `services.py`.

## Packaging: updater script and gated updater prebuilts
- Platforms: comma 3 (packaging tool, host only).
- Reference behavior: bogpilot-tesla-fix `tools/bogpilot/rc_package.py` lets `openpilot/common/hardware/comma/updater`
  differ from source when it is in the artifact manifest, the same way as the native build outputs.
- Our behavior: `updater` is the wrapper script. It must be tracked source byte for byte (no manifest override), an
  executable text file starting with `#!`, under 64 KiB, with no NUL bytes and not an ELF, and it is refused if the
  artifact manifest lists it. `updater_magic` (Python zipapp, manifest format `data`) and `updater_weston` (manifest
  format `elf-aarch64`) are gated prebuilts: when the wrapper ships, both must ship and be in the artifact manifest at
  mode 0755 with their own format, size and sha256. The report lists them under `gated_prebuilts` and adds a
  "release-artifact gate still required" prerequisite; `provenance_gate_pass` stays false as before. A tree without
  the wrapper gets the same report as before plus an empty `gated_prebuilts`.
- Why: the old rule would let a manifest replace the wrapper with a different file and would not require either real
  updater to be checksummed.
- Safety-relevant: no runtime change. Packaging only gets stricter; nothing is built or installed.
- Tests: `tools/bogpilot/tests/test_c3_rc_package_updater.py` (paths and formats match this tree; wrapper plus both
  manifested prebuilts pass and stay gated; tree without the wrapper unchanged; wrapper in the manifest, wrapper as ELF,
  not a script, not executable, a zipapp or too big; each prebuilt unmanifested, missing, wrong format, wrong mode, wrong
  checksum; an edited wrapper is source drift). The existing `tools/bogpilot/tests/test_rc_package.py` still passes.
- Credits: written for this branch on top of the existing packaging tool.
