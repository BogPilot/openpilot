# TEST BRANCH: comma 3X on the comma 3 AGNOS set (bogpilot-tesla-c3-tizi-test)

This branch exists only to try the comma 3 branch's AGNOS install path (AGNOS 18.4 userspace with the 12.8 `abl` and
`boot`) on a comma 3X. It is never released, never packaged and never merged into `bogpilot-tesla-c3`.

## What it changes
Everything is behind one flag per language, all set to true here: `TIZI_TEST_BRANCH` in `device_id.py` and
`c3_preflight.py`, `C3_TIZI_TEST_BRANCH` in `launch_env.sh`, `TIZI_TEST_BRANCH` in `installer_logic.h`.
- The device gates also accept the exact devicetree model `comma tizi` (launcher, manager, flasher, installer).
  `comma mici`, an unknown model and any near-miss are still refused. `is_tici()` / `require_tici()` / `c3_require_tici`
  stay strict and are what the panda DFU guard uses.
- The flasher on a comma 3X starts from any AGNOS that booted (a 3X cannot be at stock 12.8), flashes only the inactive
  slot, and records one swap attempt in `/data/log/agnos_c3_tizi_swap_attempted` before the slot switch. A recorded
  attempt refuses every further flash or swap until the marker is removed by hand, so a fallback to the old slot cannot
  loop.
- `pandad` on a comma 3X does nothing: it never scans, resets, flashes or recovers the 3X's panda. The 3X keeps its own
  panda firmware untouched.
- The comma 3 panda USB access probe in `pandad.py` (and its one-node `sudo -n chmod` fallback) runs after that
  comma 3X return, so it never runs on a 3X.

## What it does not do
- No change to the shared panda, camera or hardware C++ code, so no prebuilt binary was rebuilt. `camerad`, `encoderd`
  and other prebuilts that call the tici-only device map abort on a 3X, and `camerad` only has the comma 3 sensor
  config. Driving, camera and panda functions are therefore out of scope for this test.
- The weston installer binary needs a rebuild to accept a 3X (`device_supported()` is compiled in).
- Nothing here changes the installer host. Installing from the host path still needs that to serve a comma 3X.

Do not use this branch on a car. Before any device flash read the checklist in the test notes.
