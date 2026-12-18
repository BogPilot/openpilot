# BogPilot 0.9.7 Dedicated Legacy Tesla Test Suite

This directory holds tests specific to the **0.9.7** (`bogpilot-97-merge`) branch so that the ported 0.11.2 / 1.0 test files in `selfdrive/car/tesla/tests/` remain clean and free of 0.9.7-only workarounds.

## Running the full 0.9.7 suite

Inside the `agnos:10.1` container (from the repo root `/data/openpilot`):

    selfdrive/car/tesla/tests_097/run_097_suite.sh

The runner executes 6 suites and expects **0 failed, 0 errors**:
1. `selfdrive/car/tesla/tests_097/` — Dedicated 0.9.7 tests (safety headers/flags, `car_helpers` auto-detect & fallback, `enableBsm`, `CarState.bogpilot.carGpsOk`, `TrafficModeHold`, `PendingExperimental`, `PreapHeldBrake`, `radard.py`, `ap1_planning.py`, Qt C++ UI wiring).
2. `selfdrive/car/tesla/tests/` — All shared legacy Tesla tests (3,100+ tests), excluding only the documented 0.9.7-incompatible/superseded files below.
3. `opendbc/safety/tests/` — All 546 ported legacy Tesla Panda safety tests (excluding stock 0.11.2 `test_tesla.py`, which requires `tesla_model3_party` DBC absent from 0.9.7's untouched `opendbc/can/libdbc.so`).
4. `panda/tests/safety/` — 0.9.7 Tesla AP1 Panda safety tests (29 tests).
5. `common/tests/` — Common utility & AP1 profile tests (18 tests).
6. `selfdrive/controls/tests/test_traffic_mode_hold.py` — `TrafficModeHold` tests (10 tests).

## Excluded tests from `selfdrive/car/tesla/tests/` (and why)

### 1. Old 0.9.7 unit tests superseded by the 0.11.2 legacy Tesla port
- `test_ap1_safety_flag.py` — asserted old 0.9.7 bit-8 AP1 flag; 0.11.2 uses `FLAG_TESLA_AP1 = 8` in `tesla_ap1.h` (covered by `test_097_safety_and_flags.py`).
- `test_ap1_angle_limits.py` — grepped old 0.9.7 `TESLA_STEERING_LIMITS` / `flags_for_candidate` strings in `safety_tesla.h` and `interface.py`.
- `test_ap1_resume_hold.py`, `test_ap1_hso.py`, `test_ap1_gas_neutral.py`, `test_ap1_cluster.py`, `test_ap1_cluster_dbc.py`, `test_ap1_steer_hold_stalk.py`, `test_ap1_standstill.py`, `test_ap1_interceptor_forward.py`, `test_long_gated.py` — old 0.9.7 assertions against pre-0.11.2 HSO/hold/DBC/source-string behavior.
- `test_ap1_blindspot.py::test_enable_bsm_ap1_only` — pre-Model-X 0.9.7 test asserting only `TESLA_AP1_MODELS` has `enableBsm=True`; on `bogpilot-97-merge` both AP1 Model S and Model X have `enableBsm=True` (covered by `test_097_car_helpers_and_bsm.py`).
- `test_modelx_fingerprint.py::test_ap2_and_preap_are_not_platforms` — pre-Pre-AP 0.9.7 assertion that `TESLA_AP2_MODELS` is absent from `CAR`.

### 2. 0.11.2 repo-layout / schema assertions differing on 0.9.7
- `test_release_interface.py`, `test_docs_match_defaults.py`, `test_carcontroller_disengaged.py`, `test_stalk_fwd_hold.py`, `test_stalk_pull_hold.py`, `test_preap_standstill_hold.py`, `test_preap_radar_valid.py::test_card_feeds_v_ego_to_the_gate_before_the_radar_update`, `test_preap_params_step_cache.py`, `test_ap1_speed_limit_unknown_schema.py`, `test_modelx_capture.py::test_panda_ap1_rx_checks_match_the_real_car`, `test_modelx_op_long_optin.py::test_x_specs_and_own_torque_row`, `test_non_tested_routes.py`, `test_platform_fingerprint.py::test_honda_civic_is_not_an_early_tesla_platform`, `test_forced_dashcam.py::test_forcing_a_stock_tesla_does_not_wrap_the_fingerprint`, `test_car_gps.py::test_fill_builds_the_message` — assert 0.11.2 paths (`opendbc_repo/`, `selfdrive/selfdrived/selfdrived.py`, `card.py`), `bogpilotCarGps` cereal service, or stock 0.11.2 `TESLA_MODEL_3`/`TESLA_MODEL_X`/`HONDA` platforms. Their 0.9.7 equivalents are tested in `tests_097/`.

### 3. `ALLOW_DEBUG` test-build difference in 0.9.7 `libpanda.so`
- `test_preap_0x560_path.py::test_all_output_cannot_be_set_so_0x560_is_refused` — 0.9.7 `libpanda.so` builds with `ALLOW_DEBUG` (enabling `SAFETY_ALLOUTPUT`); production Panda STM32/H7 firmware (`RELEASE=1`) builds without `ALLOW_DEBUG`.
