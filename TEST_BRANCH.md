# TEST BRANCH: comma 3 and comma 3X on the comma 3 AGNOS set (bp-dual-test)

This branch exists only to bench-test the comma 3 branch's install path on a comma 3X (and, if wanted, a comma 3):
the installer, the AGNOS update to the comma 3 AGNOS set, and BogPilot starting on it. It is never released, never
packaged and never merged into `bogpilot-tesla-c3`. It is not for driving: on a comma 3X pandad does not drive the panda.

## AGNOS target (unchanged from bogpilot-tesla-c3)
`openpilot/common/hardware/comma/agnos.json` is byte-identical to bogpilot-tesla-c3 and still pinned by `c3_manifest.py`:
AGNOS 18.4 `system`, AGNOS 12.8 `abl` and `boot`, AGNOS 18.4 `xbl`, `xbl_config`, `aop` and `devcfg`. The same set is
written on a comma 3 and on a comma 3X; there is no separate comma 3X firmware set.

## Flags (all on here; each off gives the bogpilot-tesla-c3 behaviour)
- `TIZI_TEST_BRANCH` in `device_id.py` and `c3_preflight.py`, `C3_TIZI_TEST_BRANCH` in `launch_env.sh`, and the compile-time
  `C3_TIZI_TEST_BRANCH` in `device_id.h` / `hardware.h` / `installer_logic.h`: the exact devicetree model `comma tizi` is accepted
  as well as `comma tici` (launcher, manager, flasher, installer, C++ device map). `comma mici`, an unknown model and
  any near-miss are still refused. `is_tici()` / `require_tici()` / `c3_require_tici` stay strict and are what the panda
  DFU guard uses, so the F4 panda image is never flashed onto a comma 3X panda.
- `ANY_START_TEST_BRANCH` in `c3_preflight.py`: a comma 3 no longer has to be on stock AGNOS 12.8 first.

## AGNOS update from any starting version
Like the other BogPilot branches, when `/VERSION` differs from the target the pinned set is written to the inactive slot,
read back in full, the slot is switched with a checked `abctl --set_active`, and the device reboots. Unchanged checks: model
gate first, pinned manifest, inactive-slot-only writes, full read-back, set_active output and slot read-back, bounded
tries, then a hold on the running slot (never a start on the wrong AGNOS).
- One swap attempt is recorded in `/data/log/agnos_c3_test_swap_attempted` before the slot switch. If the new slot does not
  boot and the device falls back, the old slot finds the record and holds instead of flashing again. Remove it by hand
  after recovering. When the target AGNOS boots, the launcher renames it to `...booted-<UTC time>`, so the next install
  from another AGNOS starts clean.
- A device already showing `/VERSION` 18.4 is not updated (same as the other branches), so a comma 3X on stock 18.4 would
  run on its own 18.4 boot chain and not prove the mix. Start the bench test from another AGNOS (for example 19.9 or 10.1).

## Update screen
`openpilot/common/hardware/comma/updater` picks what the running AGNOS can draw, as bogpilot-tesla-alpha does: the weston
updater while weston runs, the raylib updater when pyray imports, otherwise `agnos.py --swap` directly with
`agnos_progress.py` when PyQt5 imports. Even-numbered tries use the direct path.

## What it does not do
- No prebuilt binary is rebuilt here. The committed `pandad`, `loggerd`, `bootlog` and `encoderd` were built from the
  tici-only device map and abort on a comma 3X until they are rebuilt from this tree. The installers are built from source
  and must be built from this tree (branch `bp-dual-test`, comma 3X allowed). `libparams_c.so` still needs the rebuild for
  the new keys in `params_keys.h`, on both devices.
- `pandad` on a comma 3X idles: no scan, reset, flash or recovery of its panda, so no CAN and no driving. No H7 SPI path.
- comma 3X amplifier, UI frame rate and sound volume keys stay keyed to `tici`: on a comma 3X the speakers are not configured.
- Nothing here changes the installer host.

Do not use this branch on a car. Before any device flash read the checklist in the test notes.
