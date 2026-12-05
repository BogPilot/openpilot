# comma 3 internal panda (F4): firmware source identity

Same scheme as `panda/BUILD_IDENTITY.md`, for the F4 firmware built from `panda_tici/`.
No safety behaviour, signing keys or build policy changes: the default stays DEBUG, with ALLOW_DEBUG and the existing
debug signer. Never flash as part of this workflow.

From a real checkout run `python3 panda_tici/build_identity_f4.py export`. Ship the resulting root
`.panda-tici-source.json` with the `git archive HEAD` contents (the manifest is not committed). After edits,
regenerate the manifest before building. `python3 panda_tici/build_identity_f4.py verify` validates the source; the F4
SConscript runs the same verification before writing `gitversion.h` and `version`. Archives without a manifest,
manifests for another target, missing inputs, and changed or extra input files fail closed.

Version format: `DEV-<full source commit>-<c|d>-<8 hex content hash>-DEBUG` (61 bytes; the USB version response
is one 64-byte packet, so do not add suffixes). Dirty means any tracked or untracked checkout change, excluding
`panda_tici/board/obj` and the manifest. It names the SOURCE commit, never the later commit that holds the outputs.

Content inventory: `panda_tici/` (excluding obj, caches, native objects and tests), the live
`opendbc_repo/opendbc/safety/` headers that the F4 build compiles, and `common/version.h`. Test files are not
firmware inputs. The H7 tree `panda/` and root `SConstruct` are outside this scope, so the H7 identity and the F4
identity move independently.

Source pins, checked before an identity is produced:
- live `opendbc/safety/can.h` hashes to `0x75ABF276` (first 4 bytes, little endian, of its sha256 with CR removed).
  A change means the 8-byte shim in `panda_tici/board/f4_shim/` must be re-reviewed.
- `panda_tici/board/safety_f4.h` equals a fresh `gen_safety_f4.py` generation from the live `safety.h`, and records
  the live `safety.h` sha256.

## Release rule
Any change to an F4 firmware source input rebuilds the F4 prebuilt in the same release. The prebuilt is built from the
source commit and committed in the next commit, which holds only build outputs. Never ship an F4 prebuilt whose
identity differs from the tree.

Test: `python3 -m unittest discover -s panda_tici/tests/safety_f4 -p 'test_build_identity_f4.py'`.
