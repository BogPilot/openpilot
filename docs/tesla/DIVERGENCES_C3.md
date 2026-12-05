# comma 3 (tici) branch: divergences and credits

This branch runs only on a comma 3 (tici). Its internal panda is an STM32F413 ("dos") with classic CAN only.
Each entry records where this branch differs from the shared BogPilot tree (H7 panda, CAN-FD) and why.
References: BogPilot (this tree's `panda/`, `opendbc_repo/opendbc/safety/`), comma.ai panda and openpilot
release for comma 3 (`release-tici`, comma.ai MIT licence). Tesla behaviour still comes only from BogPilot,
Tinkla / BogGyver and NotAutopilot (NAP). No dragonpilot-authored code is used; dragonpilot's comma 3 panda
work was read for behaviour only.

## Panda (F4): 8-byte CAN packet shim
- Platforms: comma 3 internal panda (F4) only. The H7 panda tree `panda/` and the live opendbc headers are unchanged.
- Reference behaviour: live `opendbc/safety/can.h` sets `CANPACKET_DATA_SIZE_MAX 64U` unconditionally (CAN-FD), so
  `CANPacket_t` is 72 bytes. comma's F4-era panda (`release-tici` `panda/board/can_declarations.h`) used 8 bytes on F4.
- Our behaviour: `panda_tici/board/f4_shim/opendbc/safety/can.h` is the live header with `CANPACKET_DATA_SIZE_MAX 8U`
  and a `_Static_assert(sizeof(CANPacket_t) == 16U)`. The F4 build puts `panda_tici/board/f4_shim` first on the
  include path, so the live safety code compiles against 16-byte packets without editing any live header.
- Why: the F4 has 128 KB of usable RAM below the stack top; 72-byte packets in the rx/tx rings overflow it.
  Only classic CAN exists on this MCU, so no frame is lost.
- Safety-relevant: yes. Every safety mode kept in the F4 build reads at most 8 data bytes (tested, see the F4 libsafety
  tests). Any drift between the shim and the live header fails `test_f4_can_shim.py`.
- Tests: `panda_tici/tests/safety_f4/test_f4_can_shim.py`.
- Credits: struct layout from comma.ai opendbc / panda (MIT).

## Panda (F4): Tesla-only safety registry, generated from live safety.h
- Platforms: comma 3 internal panda (F4) only.
- Reference behaviour: live `opendbc/safety/safety.h` includes every safety mode and registers all of them.
- Our behaviour: `panda_tici/gen_safety_f4.py` writes `panda_tici/board/safety_f4.h` from the live `safety.h`, removing
  only the includes of modes other than defaults, tesla (which pulls in tesla_ap1, tesla_preap and tesla_preap_radar)
  and elm327, and the registry rows of the removed modes. The registry is exactly SILENT, ELM327, NOOUTPUT and TESLA.
  All core code (rx checks with counter/checksum/quality, controls_allowed, gas/brake edges, rate limits, tx and fwd
  hooks, safety_tick, heartbeat and relay logic) is the live code byte for byte. The header records the live
  `safety.h` sha256; `gen_safety_f4.py --check` fails on any hand edit or when `safety.h` changes.
  A request for any other mode returns -1 from `set_safety_hooks` and the firmware falls back to SILENT (no output).
  The generator appends one fixed line that references `crc8_update` (a static helper in `helpers.h` used only by
  modes not built for F4), so `-Wunused-function -Werror` stays on for all other code.
- Why: F4 RAM. With every mode and 8-byte packets the image would end about 5.6 KB past the stack top; Tesla-only
  leaves an estimated 17.5 KB (to be confirmed by the link gate on a real build).
- Safety-relevant: yes. No Tesla check is removed or changed; non-Tesla cars get no output on this panda.
- Tests: `panda_tici/tests/safety_f4/test_gen_safety_f4.py`; `test_f4_libsafety.py` builds the live libsafety test
  harness twice on the host (H7 reference and F4 variant, UBSan on) and checks: packet size, the exact registry, the
  SILENT fallback, and that identical CAN/time/controls sequences give identical rx/tx/fwd results and safety state for
  every Tesla parameter family (with three core-safety mutants as negative controls, all caught);
  `test_f4_ignition.py` runs the legacy 0x348 ignition vectors on both builds.
- Credits: BogPilot safety code (unchanged); generator is new.

## Panda (F4): firmware source identity
- Platforms: comma 3 internal panda (F4).
- Reference behaviour: BogPilot `panda/build_identity.py` gives the H7 firmware a `DEV-<commit>-<c|d>-<8hex>-DEBUG`
  version from a manifest of its source inputs. comma's F4-era panda used `DEV-<short commit>-DEBUG`, and a
  third-party comma 3 panda tree copies the H7 panda's version string into its F4 image, so the F4 image does not
  name its own source.
- Our behaviour: `panda_tici/build_identity_f4.py` applies BogPilot's scheme to the F4 scope (`panda_tici/`, live
  opendbc safety headers, `common/version.h`) with its own manifest `.panda-tici-source.json` (target `tici-f4`) and
  the same 61-byte format. Before producing an identity it checks two source pins: the live `can.h` hash
  (`0x75ABF276`) and `gen_safety_f4.py --check`. Dirty state follows the H7 rule (any checkout change).
- Why: the F4 prebuilt must be traceable to the exact source it was built from, independent of the H7 image.
- Safety-relevant: yes (release integrity). No firmware behaviour change.
- Tests: `panda_tici/tests/safety_f4/test_build_identity_f4.py` (format, dirty, archive reproduce, one-byte change
  and extra file fail, other-target manifest fail, stale manifest fail, each pin fails closed, H7 tree out of scope).
- Credits: BogPilot `panda/build_identity.py` and `panda/BUILD_IDENTITY.md`.

## Panda (F4): post-link size gate
- Platforms: comma 3 internal panda (F4).
- Reference behaviour: comma's F4 linker script (`board/stm32f4/stm32f4_flash.ld`) puts `_estack` at 0x2001FFFC
  (128 KB) but declares 256 KB of RAM, so the linker's stack check never fails when `.bss` grows into the stack.
  comma's flasher (`python/__init__.py` `flash_static`, `python/constants.py` F4 sectors) refuses images that need
  sector 7 or later, i.e. the app must be shorter than 0x5C000 bytes. Measured on comma's all-mode F4 release image
  (`release-tici`): 7,004 B between `_ebss` and `_estack`; a third-party all-mode F4 image has 2,176 B.
- Our behaviour: `panda_tici/f4_link_gate.py` reads the linked ELF (pure Python, no toolchain) and fails the build
  unless: `_estack` is 0x2001FFFC and `.isr_vector` is at 0x08004000; RAM symbols are ordered; `_ebss + 8 KiB <=
  _estack`; code + constants + `.data` load copy + a 256 B signature reserve fit the 0x5C000 B app area (and the
  signed file, when given); the only safety hook tables are nooutput, elm327 and tesla; `elems_rx_q` is a ring of
  16-byte packets of at most 64 KiB. Any parse problem fails.
- Why: silent stack/.bss overlap in safety firmware is a critical fault; the gate turns it into a build failure.
  Both reference images above would fail it, which is intended: only the Tesla-only 8-byte build is allowed.
- Safety-relevant: yes (build gate). No firmware behaviour change.
- Tests: `panda_tici/tests/safety_f4/test_f4_link_gate.py` (synthetic ARM ELFs; each limit passes at its boundary
  and fails one step past it; parse errors fail closed).
- Credits: limits from comma.ai panda (MIT) F4 sources.

## Panda (F4): board source imported from comma's F4-era panda
- Platforms: comma 3 internal panda (F4).
- Reference: the shared tree's `panda/` is H7 only. comma.ai panda `136fc7c3`, as shipped in openpilot `release-tici`
  (`1508b2a6`), is the last comma release that builds the comma 3 F4 ("dos") firmware.
- Our behaviour: `panda_tici/` holds the F4 board sources, linker script, startup file, CMSIS headers, the host
  `tests/libpanda` build and the MISRA config from that release, byte for byte, with the sha256 of each imported file in
  `panda_tici/UPSTREAM_F4.json`. Not imported: H7 sources (`board/stm32h7`, H7 boards, FD-CAN driver), the jungle,
  prebuilt objects, debug scripts, the Python package and the signing keys. The F4 build uses the signing keys and
  signer already in `panda/board/crypto/` (no key is duplicated); the bootstub's RSA/SHA sources were imported later
  into `panda_tici/crypto/` (see "bootstub build" below). The F4 board detection accepts only the comma 3
  "dos" board; any other board stops at `assert_fatal(hw_type != HW_TYPE_UNKNOWN, ...)`.
- Why: a clean, comma-MIT base for the F4 build with a reviewable diff for every later change. No dragonpilot-authored
  code is used.
- Safety-relevant: yes (firmware base). Later changes to imported files are listed in `MODIFIED` in
  `panda_tici/tests/safety_f4/test_upstream_f4.py` and described in this file.
- Licence note: `board/stm32f4/stm32f4_flash.ld` carries an Atollic header with its own distribution terms, as in
  comma's repository. Decision: the file ships with its Atollic header unchanged, exactly as comma ships it; it is
  not edited (its hash is pinned in `UPSTREAM_F4.json` and checked by `test_upstream_f4.py`).
- Tests: `panda_tici/tests/safety_f4/test_upstream_f4.py` (imported files unchanged unless listed, no H7/jungle/FD-CAN
  sources, no key material under `panda_tici/`).
- Credits: comma.ai panda (MIT, Copyright (c) 2016 Comma.ai, Inc.).

## Panda (F4): board CAN layer on the shared safety code
- Platforms: comma 3 internal panda (F4).
- Reference behaviour: comma's F4 board defines its own `CANPacket_t` (8 bytes on F4) and its own CAN ignition hook,
  which has no legacy Model S/X case (GM, Rivian, Model 3/Y and Mazda only). BogPilot's H7 board includes the shared
  `opendbc/safety/ignition.h`, which adds GTW_status 0x348 for AP1, AP2 and Pre-AP. On the host USB write path,
  comma's board copies `6 + dlc_to_len[dlc]` bytes (up to 70) into a stack `CANPacket_t`, which is 16 bytes on F4.
- Our behaviour: `board/can_declarations.h` takes the packet struct from the 8-byte shim (keeping
  `CAN_PACKET_VERSION 4`); `board/drivers/can_common.h` drops its local ignition hook and includes the shared
  `ignition.h`, exactly as the H7 board does; `board/can_comms.h` drops a host frame whose length code means more than
  8 data bytes before it is copied or reaches the safety hook, and keeps parsing the stream after it (also when the
  frame is split across USB transfers).
- Why: keep CAN ignition on legacy Tesla (no onroad otherwise), and remove a stack overflow that a malformed host
  frame causes on F4 (measured: comma's original write path aborts the host test with a stack-protector fault).
- Safety-relevant: yes. The 0x348 counter and drive-rail rules are the shared ones; all frames still pass the safety tx
  hook. BogPilot's H7 write path has no length check (64-byte packets make it unnecessary there).
- Tests: `panda_tici/tests/safety_f4/test_f4_libpanda.py` (host build of the board CAN code: 16-byte packet, classic
  frames sent, long frames dropped with the stream kept in sync for every chunk size, safety still applied, read-path
  wire format, shared 0x348 ignition).
- Credits: comma.ai panda (MIT); ignition from BogPilot `opendbc/safety/ignition.h`.

## Panda (F4): firmware entry and build script
- Platforms: comma 3 internal panda (F4).
- Reference behaviour: comma's last F4 panda builds F4 and H7 targets from one tree, includes the full
  `opendbc/safety/safety.h` (every mode), calls `safety_tick(&current_safety_config)`, and relies on the old safety code
  to raise `FAULT_RELAY_MALFUNCTION`. BogPilot's H7 board includes the live safety, calls `safety_tick()`, and reports
  the relay fault itself from `relay_malfunction`.
- Our behaviour:
  - `board/main.c` and `board/bootstub.c` stop the build unless `STM32F4` is defined and `STM32H7`/`CANFD` are not;
    `board/can_declarations.h` stops the build unless the 8-byte shim was picked up (16-byte packet).
  - `board/main.c` includes the generated Tesla-only `board/safety_f4.h`, declares `can_set_checksum`/`can_send`
    before it (used by the Pre-AP radar gateway, as on the H7 board), calls `safety_tick()`, and reports/recovers
    `FAULT_RELAY_MALFUNCTION` on changes of `relay_malfunction`, as BogPilot's H7 board does.
  - `SConscript` builds only the F4 `panda` target: the source pins (can.h hash, generated header check) run before
    anything is written; the version string comes from `build_identity_f4.py`; the post-link gate must pass before the
    `.bin` is made and again (`--signed`) on the signed image; the default targets are the app and the bootstub
    images; signing keys and the signer are BogPilot's existing `panda/board/crypto` (no keys are duplicated).
  - Not ported from BogPilot's H7 main loop: the siren-on-power-loss and heartbeat tick counter (they depend on H7
    voltage/sound hardware; comma's F4 main loop is kept there).
  - Health packet stays comma's F4 version (HEALTH_PACKET_VERSION 16, CAN_HEALTH_PACKET_VERSION 5, CAN_PACKET_VERSION 4).
- Why: one firmware, one safety mode set (SILENT, NOOUTPUT, ELM327, TESLA), no silent fallback to the 64-byte layout or
  to an H7 build, and the same relay fault reporting as the H7 board.
- Safety-relevant: yes (entry point and fault reporting). Nothing in the safety code changes.
- Tests: `panda_tici/tests/safety_f4/test_f4_board_integration.py` (static checks of the board entry and build script);
  the ARM build, link gate on the real ELF, MISRA and device checks are listed as pending in the panda notes.
- Credits: comma.ai panda (MIT); relay fault block from BogPilot's H7 `board/main.c`.

## Panda (F4): python host side, pandad firmware check, flash and recovery
- Platforms: comma 3 internal panda (F4, hw type 6 "dos").
- Reference behaviour: BogPilot's `pandad.py` uses the H7 `panda` python library: it reads `panda_h7.bin.signed`,
  flashes through the H7 bootstub and recovers any ST DFU device it finds. comma's release-tici `panda` python
  library supports every F4 and H7 board, writes heartbeat/CAN settings on connect, and recovers whichever DFU device
  is present.
- Our behaviour:
  - `openpilot/selfdrive/pandad/pandad.py` imports `Panda`/`PandaDFU` from `panda_tici.python` (never the H7
    library). `flash_panda()` first calls `require_c3_flasher()`: unless `panda_tici.python` imports and its
    `flasher_problems()` self check is empty (app, bootstub and version files present and within the F4 sector
    limits), it logs an error and raises `C3FlashRefused` before any reset, DFU entry, erase or write.
  - A panda that answers with any hw type other than 6 is `REFUSED`: pandad never flashes, recovers or starts
    `./pandad` for it, shows the connecting alert and retries. hw type 6 running an app with other packet versions
    (for example other firmware) is treated as out of date and reflashed with the panda_tici image.
  - `panda_tici/python/` (F4 only): `connect()` is read-only and refuses (PandaRefused) any product id but
    0xDDCC/0xDDEE, any hw type but 6, and in the app any packet versions but [16, 4, 5]. `up_to_date()` needs both the
    128-byte signature (tail of `panda.bin.signed`, as pandad's C++ check compares) and the build_identity_f4 version
    string (`board/obj/version`) to match. `flash()` re-reads the hw type before writing and again in the bootstub,
    and refuses images that do not fit app sectors 1-6 (< 0x5C000 bytes, same limit as the post-link gate).
  - DFU recovery: the ST ROM cannot report the hw type, so before any erase it requires a comma 3 host
    (devicetree identity), no other hw type last reported by the panda, exactly one ST DFU device, the STM32F413
    flash layout in its descriptor, and valid local images. Without the device identity module it refuses.
  - One image path: `panda_tici/SConscript` writes `board/obj/panda.bin.signed` (and `board/obj/bootstub.panda.bin`,
    `board/obj/version`); the signed image is first written to the build directory and copied to that path only after
    the signed-image size gate passes. `panda_tici.python` and pandad's C++ `up_to_date()` read the same path.
- Why: the comma 3 panda must never be flashed or recovered by code written for another board, and a missing or
  oversized image must stop the flash instead of bricking the panda.
- Safety-relevant: yes (firmware provenance and the panda that enforces safety). No safety code changes.
- Tests: `panda_tici/tests/python_f4/` (mocks only; nothing touches hardware): flash guard, identity gate for hw types
  0, 1, 3, 5, 7-11 and 255 with no writes, firmware check, flash sequence, DFU refusals with no erase or write,
  pandad wiring, and the image path shared by the build and its readers.
- Credits: comma.ai panda python package and DFU code (MIT); pandad.py from BogPilot.

## Panda (F4): bootstub build and its crypto sources
- Platforms: comma 3 internal panda (F4).
- Reference behaviour: comma's panda keeps `crypto/` (rsa.c, rsa.h, sha.c, sha.h, hash-internal.h, sign.py) at the
  root of the panda tree, so the bootstub's `#include "crypto/rsa.h"` resolves from the `./` include path; its
  SConscript builds `bootstub.panda.bin` alongside the app.
- Our earlier behaviour (a defect): the bootstub compiled its RSA/SHA objects from `panda/board/crypto/` but had no
  include path to it, so `board/bootstub.c` failed with `crypto/rsa.h: No such file`; the default target built only the
  app, so the missing bootstub went unnoticed and `panda_tici.python.flasher_problems()` (correctly) refused every flash.
- Our behaviour:
  - `panda_tici/crypto/` holds rsa.c, rsa.h, sha.c, sha.h and hash-internal.h, imported unchanged from comma's
    release-tici panda (sha256 in `UPSTREAM_F4.json`). They are byte-identical to `panda/board/crypto/`, whose
    `sign.py` signs the app, so the bootstub verifies exactly what the signer produces (pinned by a test). No signer,
    certificate or key is copied; keys stay in `panda/board/crypto/certs`.
  - `SConscript` compiles the bootstub with these sources through the existing `Dir("./")` include path, builds
    `bootstub.bin` in the build directory, and copies it to `board/obj/bootstub.panda.bin` only if it is 1 to 0x4000
    bytes (flash sector 0; the app starts at 0x08004000). `Default(app_image, bootstub_image)`: a plain
    `scons -C panda_tici` builds both images.
- Why: a complete F4 image set (app + bootstub + version) is what `pandad.py` needs before it may flash or recover;
  a bootstub larger than sector 0 would overwrite the start of the app.
- Safety-relevant: yes (the bootstub checks the app signature before running it). No safety or bootstub code changes.
- Tests: `panda_tici/tests/safety_f4/test_f4_bootstub_build.py` (bootstub is a default target behind the size gate,
  the crypto sources it includes are present and resolve on the include path, they match the signer's, the size limit
  matches `panda_tici.python`, and a front-end-only clang arm-none-eabi check of bootstub.c, rsa.c and sha.c with the
  F4 flags, with and without ALLOW_DEBUG). The real compile and link need arm-none-eabi-gcc.
- Licence: the crypto files are Copyright The Android Open Source Project, under the BSD-style licence in each file
  header, shipped unchanged as comma ships them.
- Credits: comma.ai panda (MIT) for the layout and build; the Android Open Source Project for rsa/sha.

