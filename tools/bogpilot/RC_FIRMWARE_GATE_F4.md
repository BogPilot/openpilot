# comma 3 internal panda (F4): prebuilt guard and firmware evidence gate

Two read-only, fail-closed host tools for the F4 image in `panda_tici/board/obj/`. They follow the H7 tools
(`panda_prebuilt_guard.py`, `rc_firmware_gate.py`, `RC_FIRMWARE_GATE.md`) and do not change them.

## Prebuilt guard (`panda_tici_prebuilt_guard.py`)
Run on the tree or commit that will be pushed:

```bash
python3 tools/bogpilot/panda_tici_prebuilt_guard.py --root .
python3 tools/bogpilot/panda_tici_prebuilt_guard.py --git-dir .git --rev HEAD
```

PASS needs all of:
- `panda_tici/board/obj/version` = `DEV-<source commit>-c-<identity>-DEBUG`, and `gitversion.h` carries the same string;
- `<identity>` = the F4 source identity of the tree (`panda_tici/build_identity_f4.py`; test files and obj excluded);
- `panda.bin.signed` has a length header that matches its size, a VERS 2 footer, and embeds exactly that version;
- `panda/main.elf`, when committed, embeds the version and passes `panda_tici/f4_link_gate.py` with the committed signed
  size (stack headroom >= 8 KiB, app sectors 1..6, Tesla-only safety hooks, 16-byte CAN packets). The committed set is
  `bootstub.panda.bin`, `panda.bin.signed` and `version`; `gitversion.h` and `main.elf` are build intermediates and
  optional (`gitversion.h` is checked against `version` when present). Without the ELF the guard still requires the
  signed image to fit the app sectors, says "main.elf not committed, stack headroom not checked here", and leaves the
  ELF checks to the evidence gate below, which runs on the build outputs;
- `bootstub.panda.bin` is present: both the bootstub and the app image are required, and the guard refuses with
  "F4 bootstub image missing" until the bootstub is built and committed with the app image. It must be a raw image of at
  most 16 KiB (below the app start 0x08004000), start with the F4 stack top 0x2001FFFC and a Thumb reset vector inside
  that sector, and embed no firmware version other than the committed one;
- root mode: the F4 source pins hold (live `can.h` hash, `safety_f4.h` generated from the live `safety.h`);
- git mode: the version's source commit is the checked commit or an ancestor, with the same identity.

The release rule of `panda_tici/BUILD_IDENTITY_F4.md` applies: the prebuilt is built from a clean source commit and
committed in the next commit, which holds only build outputs. Any later change inside the F4 scope needs a rebuild.
`panda_tici/board/obj/` is tracked (commit 25496d0 holds `bootstub.panda.bin`, `panda.bin.signed`, `version`) and the
real-tree tests run against it. Build order: build the F4 firmware first, from the clean source commit, before the ARM build adds outputs to
the tree; built later, the identity is stamped dirty (`-d-`) and every gate refuses it.

## Evidence gate (`rc_firmware_gate_f4.py`)
Inputs: the clean source checkout at the full candidate SHA (with `.panda-tici-source.json` from
`python3 panda_tici/build_identity_f4.py export`), an exported archive of that commit (with the same manifest), and two
separately executed clean builds, each with `rc-firmware-artifacts-f4.json`:

```json
{"target": "tici-f4", "source_commit": "<sha>", "source_sha256": "<manifest source_sha256>",
 "version": "DEV-<sha>-c-<id>-DEBUG", "toolchain": "<first line of arm-none-eabi-gcc --version>",
 "sha256": {"panda_tici/board/obj/panda.bin.signed": "<sha256>", "panda_tici/board/obj/panda/main.elf": "<sha256>",
            "panda_tici/board/obj/bootstub.panda.bin": "<sha256>"}}
```

plus `panda_tici/board/obj/version` and `panda_tici/compile_commands.json` from the same build.

```bash
python3 tools/bogpilot/rc_firmware_gate_f4.py --source "$SOURCE" --archive "$ARCHIVE" \
  --artifacts "$OUT/build1" --repeat "$OUT/build2" --candidate "$FINAL"
```

The ELF holds DWARF build paths, so the two builds must use the same checkout path to be byte-identical (or compare
`objcopy --strip-debug` output outside this gate). Missing evidence is FAIL. The gate is local build evidence only: it is
not firmware safety certification, device validation or proof of safe road behaviour.
