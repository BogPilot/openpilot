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

## Committed binaries
Every committed binary that differs from the base is listed here with its sha256 and source. Each one must pass the
release-artifact gate on the exact outgoing tree before any release: the bytes must match the cited source, and binaries
built from this tree must be newer than their last source change.

- none yet.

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
