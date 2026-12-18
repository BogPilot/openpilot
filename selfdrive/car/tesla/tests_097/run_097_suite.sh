#!/usr/bin/env bash
set -euo pipefail

# Dedicated BogPilot 0.9.7 legacy Tesla test runner.
# Runs all 0.9.7-specific tests + all clean shared 0.11.2 legacy Tesla tests +
# safety + common + TrafficModeHold suites, expecting 0 failed and 0 errors.

PYTEST=(python3 -m pytest -q -p no:cacheprovider -o addopts=)

echo "=== [1/6] Dedicated 0.9.7 legacy Tesla tests ==="
"${PYTEST[@]}" selfdrive/car/tesla/tests_097/

echo "=== [2/6] Shared legacy Tesla tests (excluding 0.11.2-layout-only & superseded 0.9.7 files) ==="
"${PYTEST[@]}" selfdrive/car/tesla/tests/ \
  --ignore=selfdrive/car/tesla/tests/test_ap1_safety_flag.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_angle_limits.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_resume_hold.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_hso.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_gas_neutral.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_cluster.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_cluster_dbc.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_steer_hold_stalk.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_standstill.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_interceptor_forward.py \
  --ignore=selfdrive/car/tesla/tests/test_long_gated.py \
  --ignore=selfdrive/car/tesla/tests/test_release_interface.py \
  --ignore=selfdrive/car/tesla/tests/test_docs_match_defaults.py \
  --ignore=selfdrive/car/tesla/tests/test_carcontroller_disengaged.py \
  --ignore=selfdrive/car/tesla/tests/test_stalk_fwd_hold.py \
  --ignore=selfdrive/car/tesla/tests/test_stalk_pull_hold.py \
  --ignore=selfdrive/car/tesla/tests/test_preap_standstill_hold.py \
  --ignore=selfdrive/car/tesla/tests/test_preap_params_step_cache.py \
  --ignore=selfdrive/car/tesla/tests/test_ap1_speed_limit_unknown_schema.py \
  --ignore=selfdrive/car/tesla/tests/test_non_tested_routes.py \
  -k "not test_enable_bsm_ap1_only and not test_ap2_and_preap_are_not_platforms and not test_card_feeds_v_ego_to_the_gate_before_the_radar_update and not test_panda_ap1_rx_checks_match_the_real_car and not test_x_specs_and_own_torque_row and not test_honda_civic_is_not_an_early_tesla_platform and not test_forcing_a_stock_tesla_does_not_wrap_the_fingerprint and not test_fill_builds_the_message and not test_all_output_cannot_be_set_so_0x560_is_refused"

echo "=== [3/6] Legacy Tesla Panda safety tests (opendbc/safety/tests/) ==="
"${PYTEST[@]}" opendbc/safety/tests/ --ignore=opendbc/safety/tests/test_tesla.py

echo "=== [4/6] 0.9.7 Panda Tesla AP1 safety tests (panda/tests/safety/) ==="
"${PYTEST[@]}" \
  panda/tests/safety/test_tesla_ap1_angle_resync.py \
  panda/tests/safety/test_tesla_ap1_cluster.py \
  panda/tests/safety/test_tesla_ap1_standstill.py

echo "=== [5/6] Common tests (common/tests/) ==="
"${PYTEST[@]}" common/tests/

echo "=== [6/6] TrafficModeHold tests ==="
"${PYTEST[@]}" selfdrive/controls/tests/test_traffic_mode_hold.py

echo "=== ALL 6 BOGPILOT 0.9.7 SUITES PASSED ==="
