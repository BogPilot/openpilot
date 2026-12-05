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
