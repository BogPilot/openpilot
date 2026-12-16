# AGNOS on the comma 3 (tici) branch

This branch runs only on a comma 3 (devicetree model `comma tici`). It installs
AGNOS 18.4 userspace with the AGNOS 12.8 bootloader (`abl`) and kernel (`boot`).

## Manifest

`openpilot/common/hardware/comma/agnos.json` (also reached through the
`openpilot/system/hardware/comma`, `openpilot/system/hardware/tici` and
`system/hardware/tici` symlinks) is committed pre-composed. Nothing is
substituted at run time.

| partition | from | size (B) | hash_raw |
|---|---|---|---|
| xbl | 18.4 | 3,282,256 | e8acf2a9cc7f… |
| xbl_config | 18.4 | 98,124 | 758552ecf92b… |
| abl | **12.8** | 274,432 | 32a2174b5f76… |
| aop | 18.4 | 184,364 | 78b2287ca219… |
| devcfg | 18.4 | 40,336 | f71df3a86958… |
| boot | **12.8** | 18,515,968 | 0191529aa97d… |
| system | 18.4 | 4,718,592,000 | ef0d879302cb… |

Sources, both from comma.ai (MIT):
- AGNOS 18.4: commaai/openpilot `c87f613659fa6d6f3d25214d05bdb085e14312c0`
  ("agnos 18.4: pin pycapnp to 2.1.0"), `system/hardware/tici/agnos.json`
  (sha256 c6977d05…) and `all-partitions.json` (sha256 247ea6aa…).
- AGNOS 12.8: commaai/openpilot release-tici `551d088497144425feb14299c6d725b63f1b942e`
  (openpilot v0.10.0), `system/hardware/tici/agnos.json` (sha256 920d24da…) and
  `all-partitions.json` (sha256 2b012c71…). This is also the manifest flash.comma.ai
  uses for a comma 3 (commaai/flash `src/config.js`, `release_tici`).

Verbatim copies are in `openpilot/common/hardware/comma/tests/fixtures/`.
`c3_manifest.py` pins every row; `test_c3_manifest.py` checks that the committed
`agnos.json` and `all-partitions.json` are exactly "18.4 rows with the 12.8 abl and
boot rows", in stock order, and that the runtime check refuses the plain 18.4 or
12.8 manifests, any changed size, hash, URL or flag, and missing or extra rows.

`all-partitions.json` is composed the same way, plus one row: the 18.4 list has
no `userdata_30` image, and flash.comma.ai picks `userdata_30` for every comma 3
flash chip it knows, so the comma 3 list keeps the 12.8 `userdata_30` row, appended
after the 18.4 userdata rows (`c3_manifest.compose_all_partitions`). The 18.4
`userdata_90` and `userdata_89` rows stay as they are. `agnos.py` never flashes
from this file and the flash manifest `agnos.json` has no userdata row; recovery
still uses flash.comma.ai, which fetches its own release-tici list.

The URLs answered HTTP 200 and the six small images (everything but `system`)
were downloaded and matched size, `hash` and `hash_raw` when this was written.
The 18.4 `system` image was not downloaded; it is checked by the stream hashes
while flashing and by the full read-back below.

## Flash safety (agnos.py + c3_preflight.py)

Every write, verify and swap goes through these checks, both from the launch
script and from the background updater (`updated.py` calls
`flash_agnos_update()` directly):

1. **Comma 3 only.** `/sys/firmware/devicetree/base/model`, NULs and whitespace
   stripped, must equal `comma tici`. Anything else, or no file, is refused before
   any write.
2. **Pinned manifest.** The manifest must match `c3_manifest.PINNED` exactly.
3. **Any booted start.** Flash from the AGNOS that booted when `/VERSION` is a
   readable version of up to three numeric parts, older or newer than the target
   18.4 (for example stock 12.8, an earlier 12.6, 10.1 or 9.1, or a newer 19.9 or
   20.5.1), whatever its abl and boot: the target slot gets the complete pinned
   set, so it does not depend on the old chain. A device on 18.4 whose running
   `abl` and `boot` (first `size` bytes) hash to the 12.8 images is done (nothing
   written); 18.4 with other abl/boot is flashed. An unreadable `/VERSION` (empty,
   or not digits and dots) is refused before any write. This update rule has
   installed this set from AGNOS 10.1. Starting from a
   newer AGNOS downgrades the low-level images: the installer process has installed AGNOS 10.1 and 12.8 over AGNOS 19.9 on a
   comma 3X; unverified on comma 3 hardware,
   and the way back is still flash.comma.ai.
3a. **One recorded swap attempt.** Right before `--set_active`, `agnos.py`
   creates `/data/log/agnos_c3_swap_attempted` (exclusive create; it does not switch
   slots if it cannot write it). While that file exists, every flash, verify-swap
   and swap is refused before any write, so after a fallback to the old slot the
   device holds instead of flashing and swapping on every boot. When the target
   AGNOS boots, `launch_chffrplus.sh` renames it to `...booted-<UTC time>`. After a
   fallback (or a `--set_active` that did not apply) it stays, and a reboot or
   power-cycle does not clear it: the swap stays refused and the device holds. The
   hold message in the logs (echoed, and written to
   `agnos_c3_updater_failed_<UTC>_<pid>.log`) names the three ways out:
   1. Over SSH, read the run logs in `/data/log` (`agnos_c3_*.log`) first, then
      remove `/data/log/agnos_c3_swap_attempted` by hand and reboot. That allows
      one more flash and swap attempt.
   2. A factory reset, which wipes `/data` and the record with it.
   3. flash.comma.ai back to stock (this also wipes `/data`).
   There is no automatic retry. When no swap was recorded, the hold message says so,
   and a power-cycle runs the bounded updater again.
3b. **Hold screen.** When it holds, `c3_agnos_update.sh` also starts
   `c3_hold_screen.py` once, because a tester on a first install has no SSH (SSH is
   turned on from a menu the device never reaches during this hold). raylib comes
   first, with or without weston: pyray imports, raylib; else PyQt5 imports, PyQt5
   (a Wayland client under weston). Stock AGNOS 12.8 runs weston and has no PyQt5;
   its `/usr/local/venv` pyray (raylib 5.5) is built as a Wayland client, and comma's
   own `/usr/comma/setup` and `/usr/comma/reset` on 12.8 are raylib apps drawn under
   weston too. On AGNOS 14 and newer pyray is the `updater_magic` display path
   (display from `magic`, no weston). When `weston-ready` is active the script passes
   `C3_HOLD_SCREEN_WESTON=1` and the raylib screen sets `XDG_RUNTIME_DIR=/var/tmp/weston`
   only if it is not set already (`/etc/profile` on 12.8 sets the same); without weston
   it sets nothing. If neither imports, or the screen fails or exits, the hold goes
   on with the logs only. The
   screen only draws text: no buttons, no reboot, no retry, no flash access, and it
   leaves when `c3_agnos_update.sh` is gone. Its output goes to
   `agnos_c3_updater_failed_<UTC>_<pid>_screen.log`. It names only the steps a
   tester can take there:
   - Swap recorded: "AGNOS update stopped"; a swap to the new AGNOS was already
     tried and the device is still on its previous AGNOS; a reboot or power-cycle
     does not clear this; the way back is flash.comma.ai from a computer with
     Chrome (this erases the device).
   - No swap recorded: "AGNOS update did not finish"; a power-cycle runs the update
     again; to go back to stock instead, use flash.comma.ai from a computer with
     Chrome.
   It does not mention SSH, removing the record or a factory reset (Settings is not
   reachable during the hold). updater_weston is a compiled binary that only shows
   "Update failed" and is not changed, so an AGNOS without pyray or PyQt5 keeps the
   logs only. Rendered on a host (PyQt5 offscreen and a hidden raylib window); in a
   stock 12.8 rootfs container the selection picks raylib and pyray imports, but it
   has not been shown on a comma 3.
4. **Inactive slot only.** The running slot comes from `abctl --boot_slot` and must
   be exactly `_a` or `_b`; it is re-read before `--set_unbootable`, before each
   partition and before `--set_active`. The running slot is never written or
   marked unbootable. (Before, an empty or odd `--boot_slot` meant "target slot 0".)
5. **Full read-back.** After flashing, and again right before `--set_active`, every
   partition is hashed in full on the target slot, including `system` (the stock
   check only reads system's 64-byte trailer).
6. **abctl's exit code is not trusted.** `--set_active` counts only if its output
   contains `lun as boot lun` and none of `failed`, `No such file or directory` or
   `error` (case-insensitive), and the running slot then reads back unchanged.
   Up to 5 tries, 2 s apart; then the device stays on its running slot and
   `agnos.py` exits 2 so the caller does not reboot.
7. **Bounded loops.** `swap()` no longer loops forever; `--swap` stops after 3 flash
   rounds; `launch_chffrplus.sh` runs the updater at most 5 times through
   `c3_agnos_update.sh` and then holds on an error instead of relaunching,
   starting openpilot on the wrong AGNOS or rebooting.
8. **Logs.** Each run writes a new file `/data/log/agnos_c3_<UTC>.log` (opened
   exclusively, never overwritten): model, `/VERSION`, slots, running abl/boot
   hashes, the target's state before writing, read-back results, raw abctl output
   and the decision. The updater loop writes `agnos_c3_updater_failed_<UTC>_<pid>.log`.
9. **Power loss.** The target is marked unbootable first, system's trailer is
   cleared before writing, and finished partitions are skipped on the next run, so
   a rerun resumes and the running slot is untouched.

`agnos.py` exit codes: 0 switched (caller may reboot), 1 target not ready yet,
2 refused or failed safely (do not reboot).

### Why rule 6 exists

On a comma 3X running AGNOS 19.9, `abctl --set_active 0` exited 0 while printing:

```
gpt_utils_set_xbl_boot_partition: Failed to locate primary xbl
libabctl_setActive: failed to set boot partition
```

Rebooting without checking left that device on the boot logo and then at "press
any key to continue"; it needed a USB reflash. The stock `swap()` already looked
for `lun as boot lun` and `No such file or directory`, but retried forever.

`abctl` on AGNOS up to 19.x is a compiled binary. Since AGNOS 20 it is a Python
script in commaai/agnos-builder (`userspace/root/usr/sbin/abctl`, commit
65b6cbf5…), which prints `setting /dev/disk/by-partlabel/xbl_<slot> lun as boot lun`
after verifying the UFS boot LUN, and whose `--boot_slot` reads the kernel command
line. So `--boot_slot` cannot show the next slot before a reboot; the read-back
only proves the running slot did not change.

### Python packages on the flash path

Some AGNOS system images ship without `pyserial`; on a comma 3X with AGNOS 19.9,
an updater path that imported `lpa.py` failed on `import serial` before it
flashed anything. On this branch the flash path (`agnos.py`, `c3_preflight.py`,
`c3_manifest.py`) uses only the standard library and `requests`, and loads its
helpers by file path, so it never imports the openpilot package tree.
`test_c3_agnos_flash.py` imports `agnos.py` with `serial`, `Crypto`, `lpa`,
`capnp`, `zmq`, `numpy` and `openpilot` blocked. The prebuilt `updater` binary is
separate and is not covered by this test.

## Tests (host, no device)

```
python3 -m unittest discover -s openpilot/common/hardware/comma/tests \
  -t openpilot/common/hardware/comma/tests -p 'test_c3_*.py'
```

`test_c3_agnos_flash.py` runs `agnos.py --swap` / `--verify` against fake
partitions (regular files), in-memory `.xz` downloads and a scripted `abctl`
(`tests/fake_abctl.py`): happy path, half-applied set_active, unreadable slot,
corrupted byte after writing (small image and system), power cut during system
and resume, refusals (model, newer or unreadable version, manifest, missing partition
node), earlier-AGNOS starts and the one recorded swap attempt and the import check.

## Still needs a real comma 3

- The `--set_active` output text of the compiled abctl on AGNOS 12.8, on success.
  If it differs from `… lun as boot lun`, rule 6 refuses (safe, but blocks the swap).
- That the running slot's `abl`/`boot` on a stock 12.8 device hash to the 12.8
  images (expected: comma's `ondevice_hash` for these is the image padded to 4096 B,
  agnos-builder `scripts/package_ota.py`).
- Whether the 18.4 `xbl`, `xbl_config`, `aop` and `devcfg` boot with the 12.8 abl
  and kernel on comma 3 hardware.
- Whether ABL falls back to the old slot on its own if the new slot never reaches
  `--set_success`, and after how many tries.
- Read-back time of the 4.7 GB system partition (done twice per swap).
- An install from an AGNOS other than stock 12.8 (9.1, 10.1, 12.6, or a newer 19.9 or
  20.5.1) on a comma 3; the same rule has run only on a comma 3X, from AGNOS 10.1.
  The installer process has installed AGNOS 10.1 and 12.8 over AGNOS 19.9 on a comma 3X. Whether a comma 3's 12.8 abl accepts
  a downgrade over a newer AGNOS (anti-rollback) is unknown.

## Divergences from bogpilot-tesla-fix

- `launch_env.sh`: `AGNOS_VERSION` 19.9 → 18.4.
- `agnos.json`, `all-partitions.json`: 19.9 → composed 18.4 + 12.8 abl/boot.
- `agnos.py`: comma 3 checks above; strict slot read; partitions opened `r+b`;
  `main()` with exit codes; `from __future__ import annotations`.
- `launch_chffrplus.sh`: bounded updater loop via `c3_agnos_update.sh`; retires the
  swap record once the target AGNOS has booted.
- `updater`: update screen picked by what the running AGNOS can draw (weston
  updater, raylib updater, or `agnos.py --swap` with `agnos_progress.py`).
- `tools/bogpilot/rc_build_gate.py`, `rc_package.py` and their tests expect 18.4 in
  `launch_env.sh`. Their native build-environment checks still say 19.9; that
  changes with the 18.4 build environment.
- New: `c3_manifest.py`, `c3_preflight.py`, `c3_agnos_update.sh`, `c3_hold_screen.py`, tests and fixtures.

Credits: comma.ai openpilot `agnos.py` and the manifests (MIT); comma.ai
agnos-builder for the abctl and `ondevice_hash` behaviour.
