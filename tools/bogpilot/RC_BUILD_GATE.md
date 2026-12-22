# comma 3 full-system build/import acceptance

comma 3 (tici) branch: the gate accepts AGNOS 18.4 artifacts (`agnos_version:"18.4"`), built in the AGNOS 18.4
container on an arm64 host (`environment:"agnos:18.4-container/aarch64"`); the device runs 18.4 userspace with the
12.8 abl and boot (`openpilot/common/hardware/comma/agnos.json`). ARM32 firmware ELFs are allowed under
`panda/board/obj/` and `panda_tici/board/obj/` (comma 3 internal F4 panda). The ION VisionBuf check stays: the 18.4
container has no `/dev/ion` unless the build provides one, and msgq then silently builds the shm VisionBuf, which cannot
run the comma camera stack.

comma 3 device layout and build order (all required by the gate):
- The build binds the source tree at `/data/openpilot` inside the 18.4 container (`source_mount:"/data/openpilot"` in
  the build receipt) and uses the image's Python, `/usr/local/venv/bin/python3` (`python:"/usr/local/venv/bin/python3"`);
  the device runs that interpreter, not a repo `.venv`. In the build script below, use
  `export PATH=/usr/local/venv/bin:/usr/bin:/bin` instead of the `.venv` path.
- The F4 panda firmware is built first, from the clean source commit, then the ARM build
  (`f4_firmware_built_first:true`). Built after the ARM outputs land in the tree, its identity is stamped dirty: the gate
  refuses a candidate whose `panda_tici/board/obj/version` is not `DEV-<sha>-c-<id>-DEBUG`.

The rest of this document is the inherited comma 3X text; where it says 19.9 or C3X, read the comma 3 values above.

`python3 tools/bogpilot/rc_build_gate.py --source FINAL_GIT_CHECKOUT --candidate FULL40 --artifact-root STAGE --artifact-manifest artifacts.json --evidence-root EVIDENCE --evidence gates.json --output OUTSIDE_SOURCE/report.json`

Exit 0: all acceptance receipts and static checks passed. Exit 2: blocked, missing,
failed, stale, unrun or skipped evidence. This read-only tool does NOT acquire locks,
launch builds, import/start services, execute launchers, package files or install.
Even a passing result always says `installable=false`, `device_boot_validated=false`,
`road_validated=false`. Unsigned local evidence is not execution attestation.

## Inputs and responsibilities

Source is the clean Git source-of-truth checkout, full explicit candidate SHA,
descended from stock C3X release-tizi f7db927c728bab57bb1263e05465766a8f28fc9d.
Do not use `git_src_commit` as candidate identity: that is an upstream marker.
Only untracked `.panda-source.json` and `.panda-tici-source.json` (comma 3 F4) are allowed as generated metadata, and only with
matching source_commit and dirty=false; firmware gate additionally verifies its
content inventory.
`build.json` is NOT read from the checkout: `rc_package.py` generates it from the
clean Git checkout (stock BuildMetadata fields: channel=current branch, git_commit=
candidate, git_origin=remote.origin.url, git_commit_date=`%ct %ci`, version from
openpilot/common/version.h, release_notes from RELEASES.md, build_style=unknown,
is_dirty=false) and embeds it at archive root. verify/bundle/check-archive BLOCK on
missing/dirty/detached/release-like-channel/credentialed-origin/wrong-SHA/invalid
JSON or schema metadata, or missing version.py/git.py/basedir.py/swaglog.py/
version.h/RELEASES.md runtime prerequisites. This is static; packaged-device
`get_build_metadata()` deserialization remains a separate runtime check.
Bench startup liveness: `manager_smoke.py` judges managerState process state
(required ui,logmessaged stable PIDs >=60s, offroad, no restart); log volume is
never a stall signal. Do not build in/fill the frozen Git checkout with outputs.

Artifact manifest is EXACT packaging track's schema 1:

```json
{"schema":1,"candidate_sha":"FULL40","agnos_version":"19.9","architecture":"aarch64","artifacts":[{"path":"relative/path","sha256":"HEX64","size":123,"mode":"0755","format":"elf-aarch64"}]}
```

`data`/`0644` and package format `elf-arm` are also supported. ARM32 ELF32
machine40 is allowed ONLY for panda/board/obj/*.elf firmware; it cannot replace
a runtime service. ELF64 little-endian machine183 is checked without
execution. Every declared native service executable must be covered. Packaging
owns complete shipping native-extension/model/firmware coverage; its PASS receipt
is mandatory. Do not generate a second package or firmware artifact set here.
Artifact hashes/permissions/size, source identity, launcher syntax/mode, model
assets/LFS pointers, and tracked dependency pins are independently checked.
Dependencies vendored as tracked trees are reported as tree hashes, NOT invented
submodule commit IDs.

Evidence envelope schema 1:

```json
{"schema":1,"candidate_sha":"FULL40","primary_ui":{"status":"ready","candidate_sha":"FULL40","feature_tip":"FULL40"},"gates":{"startup":{"status":"pass","candidate_sha":"FULL40","logs":[{"path":"startup-result.json","sha256":"HEX64"}]}}}
```

Required receipts: startup, firmware, package, controls, settings, ui, recorder,
provenance, build, imports. No development-branch source SHA may stand in for the final
assembled SHA. The UI feature tip must be an ancestor of the final source.
All log/report paths are relative to explicit evidence root, checksummed, and
source-bound: JSON reports identify candidate_sha/source_sha/source_commit, OR
plain logs begin `RC_SOURCE_SHA=FULL40`. A prefixed JSON report's own identity and
failure status are still checked. Old/failed JSON cannot be relabeled by a new
header. JSON PASS is case-insensitive; failed/skipped/pending/unrun/xfail counters
are not passing. For gate formats lacking identity, the release builder must rerun on
final source with a source-prefixed log and truthful outcome; never relabel old
results. Static gate's ordinary output is not a native build/import proof.

Build receipt additionally requires `kind:"full_scons"`, `targets:[]`,
`exit_code:0`, `environment:"agnos:19.9-build/aarch64"`, and hashed log containing
`scons: done building targets.` at its end. Imports receipt requires
`modules:{EVERY_DECLARED_PYTHON_OR_DAEMON_MODULE:"pass"}`, `daemons_started:false`.
AST service inventory in the report enumerates exact required modules. Missing or
GPU/device-constrained imports stay BLOCKED, not skipped passes. Receipt counters
are deliberately not inferred from human prose. These receipts are unsigned.

## ION gate (required)

`msgq_repo/SConscript` compiles `visionbuf_ion.cc` only if `/dev/ion` exists on the BUILD host, otherwise it silently
compiles the shm `visionbuf.cc`; the comma's camera driver can only import ION dma-bufs, so camerad aborts. Two required checks:

1. `ion_visionbuf` (artifact bytes, `rc_ion_gate.py ARTIFACT_ROOT`): `openpilot/system/camerad/camerad`, `openpilot/system/loggerd/encoderd`
   and `msgq_repo/msgq/visionipc/visionipc_pyx.so` must be ELF, contain `/dev/ion\0` and the symbol `_Z6ion_fdv`, and must not contain `msgq_visionbuf`.
2. The `build` receipt log must contain the line `/dev/ion present in container` (the inner build script prints it; the build
   container runs `touch /dev/ion` as root first; never on the device).

## ONE final native session (manual recipe, NOT automatic execution)

1. Wait for the UI branch to be ready and the native build lock to be free. Assemble final UI,
   gates and any authorized confirmed controls correction outside product branch.
   Freeze exact full SHA; fast preflight first. Later recorder fixes
   supersede earlier recorder failures, but rerun on final source. Controls lane-change
   continuation gap is UNCONFIRMED until native gate runs. Package/provenance
   final exact inventory review must finish; no blanket privacy waivers.
2. `RC_FIRMWARE_GATE.md` owns identity export, archive/reference,
   narrow clean-repeat firmware commands and snapshots. Use that exact recipe.
   The packaging step supplies the complete final artifact inventory. Do not duplicate
   implementations or merge other branches automatically. Keep native outputs out of Git.
3. Take the native build lock only after checking its holder is alive and the final inputs.
   If occupied, stop/publish pending; never overwrite or steal. Keep the lock for
   the agreed session, release only if it is still yours, in an EXIT trap.
   This tool itself NEVER reads/writes global locks or changes build environment state.
4. NEW isolated source tree from exact archive + generated firmware manifest;
   matching existing dependency environment. Inside `agnos:19.9-build`, use device
   build configuration (`/AGNOS` present); verify `/VERSION`=19.9 and uname=aarch64.
   Existing DEBUG/ALLOW_DEBUG/signing policy unchanged. Full system build ONCE:

```bash
set -euo pipefail
cd /data/openpilot
export PATH=/data/openpilot/.venv/bin:/usr/bin:/usr/local/venv/bin:/bin
export PYTHONPATH=/data/openpilot:/data/openpilot/opendbc_repo
{ printf 'RC_SOURCE_SHA=%s\n' "$FINAL"; scons -j4; } > /evidence/full-build.log 2>&1
```

   Record real exit status, exact image/compiler/environment and source archive
   hash. Full SCons direct invocation cannot be skipped by an old `prebuilt` marker.
   Preserve full output log. Firmware clean-repeat snapshots happen
   in the same session, not duplicate full-system builds.
5. Import probes/tests are NOT device boot. Use isolated container HOME,
   PARAMS_ROOT, BOGPILOT_PARAMS_DIR, LOG_ROOT, cache paths; never real /data or /cache
   settings. For host compatibility use a distinct PC-configured import scratch
   tree/container, not a rebuild that overwrites shipping device artifacts. Do
   not fabricate device tree/GPU data. Import exact modules from native_plan with
   bounded subprocess timeouts, no main/manager_init/prepare/start calls. GPU or
   device-only failures require explicit environment blockers; do not count them
   as success. Actual launch scripts contain updater/reboot/Params actions and
   must NEVER be run as a compatibility smoke test.
6. Run final assembled startup (real native Params, eight scenarios), controls
   (real planner imports/active cancellation/lane-change tests), UI composition,
   recorder real H264/ffprobe and fault gates, static settings, firmware repeat,
   provenance and package verify. Prefix logs with final SHA, keep exit/counts.
   Regressions with intentional skips can be separately reported, never used as
   missing mandatory gate acceptance. Render/real replay remain explicit evidence
   rather than simulated boot. No hardware daemons or device access.
7. Return artifacts and hashed evidence to packaging's existing private stage;
   run this read-only orchestrator against frozen Git source + stage + receipts.
   No all-green acceptance until every source-bound required gate passes.

## Tests

`python3 -m unittest discover -s tools/bogpilot/tests -p test_rc_build_gate.py -v`

Synthetic fixtures use deliberately fake ELF headers/model bytes and synthetic
receipts solely to exercise verifier rejection paths; they are NEVER runtime or
candidate artifacts. Unit-test PASS is not native acceptance. No devices, network,
imports of product services or source mutations are used by preflight.

## Exact default-C3X optional backend classification
The full declaration/source inventory still includes every module. Only the exact
stock `WEBCAM = os.getenv("USE_WEBCAM") is not None` single assignment plus
`PythonProcess("webcamerad", "openpilot.system.camerad.webcam.camerad", ...,
enabled=WEBCAM)` permits optional classification. Unknown/reassigned guards remain
required. An imports receipt must explicitly attest
`profile:{"target":"comma3x","use_webcam":false}` to apply this scope; otherwise
all declared modules are required as before. Missing required imports still block.
Report any attempted optional import failure separately, never as a required failure
or disguised skip. This does not waive GPU/model/native camerad requirements.
