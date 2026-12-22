# comma 3 (tici) branch: divergences from bogpilot-tesla-fix

This branch (`bogpilot-tesla-c3`) is maintained on its own for the comma 3 (device tree model `comma tici`) only.
Shared files are edited in place, support for the comma 3X (tizi) and comma 4 (mici) is dropped on this branch, and
anything that is not a comma 3 must fail closed. The comma 3X and comma 4 branches are not changed by anything here.

Synced with bogpilot-tesla-fix at: `e3685bed1fa6c239ddd3abe42dc9716eb72511e4`

The commit above is the tip of `bogpilot-tesla`. The line keeps its old wording because the report tool reads it; the
upstream `bogpilot-tesla-fix` branch has since been renamed `bogpilot-tesla-alpha`. Ported from `41b7570` to
`25049c50aaed`: all commits except three, which are left out on purpose: `861e4421b6fa` (native processes rebuilt for
the newer AGNOS), `4a68a686a3cc` (H7 panda firmware and libpanda), `25049c50aaed` (README and comma 3X / comma 4
media). See "Upstream commits left out on the comma 3". Ported from `25049c50aaed` to the commit above: every change,
except the parts listed in "Upstream sync to e3685be: parts left out on the comma 3".

References:
- BogPilot `bogpilot-tesla` at the commit above: the base. Every entry below is a difference from it.
- comma `release-tici` at `551d088497144425feb14299c6d725b63f1b942e` (openpilot 0.10.0, the stock comma 3 release,
  MIT licence, Copyright (c) 2018, Comma.ai, Inc.). comma code reused from it is credited in the entry that uses it.

Tesla car code, panda safety, longitudinal gates, IC and BSM handling are unchanged from the base unless an entry says
otherwise. The Tesla reference forks (BogPilot, Tinkla / BogGyver, NAP) are credited in `DIVERGENCES.md`.

How to check: `python3 tools/bogpilot/c3_divergence_report.py` lists every path changed since the sync commit, with a
category, a hunk count and the committed binaries that changed, and prints `VERDICT: PASS` only when every changed
path is covered by the path index below. Exit 0 = PASS, 1 = FAIL, 2 = usage or git error.

## Path index
Every path changed since the sync commit must be covered by one of these lines (an exact path or a glob; `**` matches
across directories). Each line names the entry that explains the change.

- `docs/tesla/DIVERGENCES_C3.md`: this file.
- `docs/tesla/DIVERGENCES_log_upload.md`: "BogPilot Log Upload on the comma 3".
- `openpilot/system/bogpilot/log_upload/**`: "BogPilot Log Upload on the comma 3".
- `openpilot/selfdrive/ui/bogpilot/log_upload_logic.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/selfdrive/ui/bogpilot/log_upload_panel.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/selfdrive/ui/bogpilot/log_upload_status_window.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/system/hardware/hardwared.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/system/hardware/tests/test_hardwared_scrub_boost.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/selfdrive/ui/layouts/settings/developer.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/system/manager/process_config.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/selfdrive/ui/tests/test_log_upload_panel.py`: "BogPilot Log Upload on the comma 3".
- `openpilot/system/manager/test/test_log_upload_gate.py`: "BogPilot Log Upload on the comma 3".
- `README.md`: "Branch scaffolding".
- `opendbc_repo/opendbc/car/tesla_ap1/preap/detection.py`: "Pre-AP no-pedal auto-detect on by default".
- `opendbc_repo/opendbc/car/car_helpers.py`: "Legacy Tesla CarParams cache check: no-pedal Pre-AP".
- `openpilot/common/bogpilot_models/__init__.py`: "Comment wording".
- `docs/bogpilot_c3x.md`: "Comment wording".
- `docs/comma4_install.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `docs/tesla/DIVERGENCES_ap1_vision_only_lead_gate.md`: "Comment wording".
- `docs/jetlink.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `docs/tesla/DIVERGENCES.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `docs/tesla/DIVERGENCES_ap1_lead_side_check.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `docs/tesla/DIVERGENCES_ap1_stopped_lead.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `docs/tesla/DIVERGENCES_ap1_op_long_set_speed.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `openpilot/system/bogpilot/osm/README.md`: "Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch".
- `opendbc_repo/opendbc/car/tesla_ap1/carcontroller.py`: "Comment wording".
- `opendbc_repo/opendbc/car/tesla_ap1/interface.py`: "Comment wording".
- `opendbc_repo/opendbc/car/tesla_ap1/regen_aware.py`: "Comment wording".
- `openpilot/selfdrive/controls/lib/comfort_regen.py`: "Comment wording".
- `openpilot/selfdrive/controls/lib/csc_platform.py`: "Comment wording".
- `openpilot/selfdrive/controls/radard.py`: "Comment wording".
- `docs/c3x_settings_backup.md`: "Comment wording".
- `docs/c3x_startup_smoke.md`: "Comment wording".
- `docs/port_c3x_s4_raylib.md`: "Comment wording".
- `docs/port_c3x_s8_cluster.md`: "Comment wording".
- `docs/rc_startup_gate.md`: "Comment wording".
- `opendbc_repo/opendbc/safety/tests/test_tesla_ap1_epas_rate_req.py`: "Comment wording".
- `openpilot/common/bogpilot_models/source.py`: "Comment wording".
- `openpilot/selfdrive/selfdrived/tests/test_ap1_stalk_experimental_pending.py`: "Comment wording".
- `openpilot/system/bogpilot/osm/resume.py`: "Comment wording".
- `openpilot/system/bogpilot/osm/tests/test_resume.py`: "Comment wording".
- `openpilot/system/bogpilot/tests/test_drive_tracking_final_save.py`: "Comment wording".
- `openpilot/system/bogpilot/tests/test_preap_hwfail_key_stays_file_backed.py`: "Comment wording".
- `openpilot/system/bogpilot/tests/test_toggle_reset.py`: "Comment wording".
- `openpilot/tools/bogpilot/rc_controls_gate.py`: "Comment wording".
- `openpilot/tools/bogpilot/rc_startup_gate.py`: "Comment wording".
- `openpilot/tools/bogpilot/startup_smoke.py`: "Comment wording".
- `panda/BUILD_IDENTITY.md`: "Comment wording".
- `tools/bogpilot/RC_FIRMWARE_GATE.md`: "Comment wording".
- `tools/bogpilot/rc_recorder_gate.py`: "Comment wording".
- `tools/bogpilot/settings_row_dump.py`: "Comment wording".
- `tools/bogpilot/BOGPILOT_MODEL_SELECTOR.md` — model selector doc title simplified (no process wording).
- `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_nopedal_detection.py`: "Pre-AP no-pedal auto-detect on by default".
- `tools/bogpilot/c3_divergence_report.py`: "Branch scaffolding".
- `tools/bogpilot/tests/test_c3_divergence_report.py`: "Branch scaffolding".
- `openpilot/system/ui/lib/application.py`: "UI frame rate on the comma 3".
- `openpilot/system/ui/tests/__init__.py`: "UI frame rate on the comma 3".
- `openpilot/system/ui/tests/test_c3_tici_fps.py`: "UI frame rate on the comma 3".
- `openpilot/selfdrive/ui/tests/test_c3_tici_soundd.py`: "Alert volume curve on the comma 3".
- `openpilot/common/hardware/comma/amplifier.py`: "Speaker amplifier configuration on the comma 3".
- `tools/bogpilot/tests/test_c3_amplifier.py`: "Speaker amplifier configuration on the comma 3".
- `openpilot/common/hardware/comma/updater`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/common/hardware/comma/updater_magic`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/common/hardware/comma/updater_weston`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `tools/bogpilot/tests/test_c3_updater_wrapper.py`: "AGNOS update screen on stock AGNOS 12.8 (updater wrapper)".
- `openpilot/system/manager/process.py`: "UI restart after a crash".
- `openpilot/system/manager/process_config.py`: "UI restart after a crash".
- `tools/bogpilot/tests/test_c3_ui_restart.py`: "UI restart after a crash".
- `tools/bogpilot/tests/test_c3_ui_restart_engaged.py`: "UI restart after a crash".
- `launch_chffrplus.sh`: "AGNOS updater loop at first boot: retry until it succeeds"; the start-up device guard call is in `DIVERGENCES_C3_device_id.md`; the panda USB rule call, "pandad: panda USB access probe, narrow USB permission rule, image check".
- `openpilot/selfdrive/ui/installer/installer.cc`: "Installer refuses every device but the comma 3".
- `openpilot/selfdrive/ui/installer/installer_logic.h`: "Installer refuses every device but the comma 3".
- `openpilot/selfdrive/ui/installer/tests/test_installer_logic.cc`: "Installer refuses every device but the comma 3".
- `tools/bogpilot/tests/test_c3_installer_refusal.py`: "Installer refuses every device but the comma 3".
- `tools/bogpilot/c3_installer_elf_check.py`: "Installer ELF check".
- `tools/bogpilot/tests/test_c3_installer_elf_check.py`: "Installer ELF check".
- `openpilot/selfdrive/ui/SConscript`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `tools/bogpilot/tests/test_c3_installer_variants.py`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `docs/tici/INSTALLER.md`: "comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)".
- `docs/tesla/DIVERGENCES_C3_device_id.md`: device identification, see "Per-feature divergence files".
- `docs/tesla/DIVERGENCES_C3_launch_tici.md`: comma 3 launch scripts and NVMe mount, see "Per-feature divergence files".
- `docs/tesla/DIVERGENCES_C3_camera_ar0231.md`: AR0231 camera, see "Per-feature divergence files".
- `docs/tesla/DIVERGENCES_C3_pandad_usb.md`: pandad F4 USB gate, see "Per-feature divergence files".
- `launch_env.sh`: device identification (`c3_require_tici`), `DIVERGENCES_C3_device_id.md`; `C3_SWAP_MARKER`, "AGNOS start point: any booted AGNOS, one recorded swap attempt". `c3_panda_usb_rule`: "pandad: panda USB access probe, narrow USB permission rule, image check".
- `tools/bogpilot/tests/test_c3_launch_swap_marker.py`: "AGNOS start point: any booted AGNOS, one recorded swap attempt".
- `openpilot/common/hardware/comma/device_id.h`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/device_id.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/hardware.h`: device identification, `DIVERGENCES_C3_device_id.md`.
- `openpilot/common/hardware/comma/hardware.py`: device identification, `DIVERGENCES_C3_device_id.md`. Panda reset and DFU recovery hold times: "Panda reset and DFU recovery hold times on the comma 3".
- `openpilot/system/manager/manager.py`: device identification, `DIVERGENCES_C3_device_id.md`; the storage watcher call, "Recording storage: internal fallback when the NVMe drive fails".
- `openpilot/system/manager/test/test_manager.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/c3_device_id_test.cc`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/c3_stub/**`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_device_id.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_device_id_cpp.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_launch_guard.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `tools/bogpilot/tests/test_c3_manager_gate.py`: device identification, `DIVERGENCES_C3_device_id.md`.
- `docs/tici/BETA_TESTING.md`: "Beta-test guide and measurement script".
- `docs/tici/PANDA_USB_CHECK.md`: "pandad: panda USB access probe, narrow USB permission rule, image check".
- `tools/bogpilot/agnos_usb_access_evidence.py`: "pandad: panda USB access probe, narrow USB permission rule, image check".
- `tools/bogpilot/evidence/agnos_18.4_usb_access.json`: "pandad: panda USB access probe, narrow USB permission rule, image check".
- `tools/bogpilot/c3_measure.py`: "Beta-test guide and measurement script".
- `tools/bogpilot/tests/test_c3_measure.py`: "Beta-test guide and measurement script".
- `tools/bogpilot/rc_package.py`: "Packaging: updater script and gated updater prebuilts".
- `tools/bogpilot/tests/test_c3_rc_package_updater.py`: "Packaging: updater script and gated updater prebuilts".
- `SConstruct`: `DIVERGENCES_C3_camera_ar0231.md` (camerad build) and the "Panda (F4)" entries.
- `docs/tici/AGNOS_C3.md`: AGNOS work: see "Per-feature divergence files".
- `openpilot/selfdrive/assets/training/step9.png`: "First-boot Improve Driver Monitoring page removed".
- `openpilot/selfdrive/ui/layouts/onboarding.py`: "First-boot Improve Driver Monitoring page removed".
- `openpilot/selfdrive/ui/tests/test_onboarding_training_pages.py`: "First-boot Improve Driver Monitoring page removed".
- `docs/tici/ROLLBACK.md`: AGNOS work: see "Per-feature divergence files".
- `openpilot/common/hardware/comma/agnos.json`: AGNOS 18.4 manifest, `docs/tici/AGNOS_C3.md`.
- `openpilot/common/hardware/comma/all-partitions.json`: AGNOS 18.4 manifest, `docs/tici/AGNOS_C3.md`; the `userdata_30` row: "AGNOS: userdata_30 row in the composed all-partitions list".
- `openpilot/common/hardware/comma/agnos.py`: AGNOS swap through the preflight, `docs/tici/AGNOS_C3.md`.
- `openpilot/common/hardware/comma/c3_*`: AGNOS preflight, manifest and boot chain check, updater loop and hold screen, `docs/tici/AGNOS_C3.md`.
- `openpilot/common/hardware/comma/tests/**`: AGNOS tests and fixtures, `docs/tici/AGNOS_C3.md`.
- `openpilot/selfdrive/pandad/**`: pandad F4 USB gate, `DIVERGENCES_C3_pandad_usb.md`.
- `openpilot/system/manager/storage_fallback.py`: "Recording storage: internal fallback when the NVMe drive fails".
- `openpilot/selfdrive/selfdrived/selfdrived.py`: the ui left out of `processNotRunning`, "UI restart after a crash".
- `openpilot/system/camerad/**`: AR0231 camera, `DIVERGENCES_C3_camera_ar0231.md`.
- `tools/bogpilot/rc_build_gate.py`: comma 3 packaging and release gates, `DIVERGENCES_C3_launch_tici.md` and `docs/tici/AGNOS_C3.md`.
- `tools/bogpilot/tests/**`: host tests for the entries above (device identification, AGNOS, pandad, camera, packaging).
- `tools/bogpilot/panda_tici_prebuilt_guard.py`: "Panda (F4): prebuilt guard and firmware evidence gate".
- `tools/bogpilot/rc_firmware_gate_f4.py`: "Panda (F4): prebuilt guard and firmware evidence gate".
- `tools/bogpilot/RC_FIRMWARE_GATE_F4.md`: "Panda (F4): prebuilt guard and firmware evidence gate".
- `tools/bogpilot/tests/test_panda_tici_prebuilt_guard.py`: "Panda (F4): prebuilt guard and firmware evidence gate".
- `tools/bogpilot/tests/test_rc_firmware_gate_f4.py`: "Panda (F4): prebuilt guard and firmware evidence gate".
- `tools/bogpilot/tests/test_err4_panda_pairing.py`: "H7 panda identity checks retired on the comma 3".
- `tools/bogpilot/tests/test_panda_prebuilt_guard.py`: "H7 panda identity checks retired on the comma 3".
- `tools/bogpilot/tests/test_c3_rc_package_184.py`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `tools/bogpilot/tests/test_rc_package.py`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `tools/bogpilot/tests/test_rc_build_gate.py`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `tools/bogpilot/RC_BUILD_GATE.md`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `tools/bogpilot/docs/rc_package.md`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `tools/bogpilot/err4_panda_pairing.py`: "Packaging: release package and build gate for AGNOS 18.4 and the F4 panda".
- `openpilot/selfdrive/ui/installer/installer_c3_weston.cc`: "Installer: comma 3 weston installer from the v0.10.0 source".
- `tools/bogpilot/tests/test_c3_installer_weston.py`: "Installer: comma 3 weston installer from the v0.10.0 source".
- `panda_tici/**`: Tesla-only F4 panda firmware source and its tests, the "Panda (F4)" entries.
- `compile_commands.json`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `msgq_repo/msgq/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `rednose_repo/rednose/helpers/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/cereal/messaging/bridge`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/cereal/gen/cpp/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/common/libparams_c.so`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/selfdrive/controls/lib/longitudinal_mpc_lib/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/selfdrive/locationd/models/generated/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".
- `openpilot/system/loggerd/**`: rebuilt prebuilts for AGNOS 18.4, "Rebuilt prebuilts for AGNOS 18.4 userspace".

- `docs/media/bogpilot_ui_demo_comma3x_regen_bar_github.mp4`: "Upstream commits left out on the comma 3".
- `docs/media/bogpilot_ui_demo_comma4_regen_bar_github.mp4`: "Upstream commits left out on the comma 3".
- `docs/media/bogpilot_ui_regen_clip_comma3x_github.mp4`: "Upstream commits left out on the comma 3".
- `docs/media/bogpilot_ui_replay_poster_c3x_*.png`: "Upstream commits left out on the comma 3".
- `docs/media/bogpilot_ui_replay_poster_c4_*.png`: "Upstream commits left out on the comma 3".
- `panda/board/obj/**`: H7 prebuilt kept at the earlier build, "Upstream commits left out on the comma 3".
- `panda/tests/libpanda/libpanda.so`: "Upstream commits left out on the comma 3".
- `openpilot/selfdrive/controls/tests/test_params_flash_writes.py`: "Upstream tests: neutral temp dir prefix".
- `openpilot/selfdrive/controls/tests/test_phase3_speed_control.py`: "Upstream tests: neutral temp dir prefix".
- `openpilot/selfdrive/controls/lib/stop_hold.py`: "Stop release after 0.35 s of continuous launch request".
- `openpilot/selfdrive/controls/lib/longitudinal_planner.py`: "Stop release after 0.35 s of continuous launch request".
- `openpilot/selfdrive/controls/tests/test_stop_hold.py`: "Stop release after 0.35 s of continuous launch request".
- `RELEASES.md`: "Stop release after 0.35 s of continuous launch request".
- `openpilot/common/tests/test_prebuilt_device_hardware.py`: "Prebuilt device hardware check".
- `openpilot/jetlink_adapter.py`: "Jetlink carState reader shared with modeld".
- `openpilot/selfdrive/modeld/modeld.py`: "Jetlink carState reader shared with modeld".
- `openpilot/selfdrive/test/test_carstate_readers.py`: "Jetlink carState reader shared with modeld".
- `openpilot/system/bogpilot/osm/mapd_v2.py`: "Mapd v2 GPS fix and accuracy gate".
- `openpilot/system/bogpilot/osm/tests/test_mapd_v2.py`: "Mapd v2 GPS fix and accuracy gate".
- `openpilot/selfdrive/controls/tests/test_csc_map_curvature.py`: "Mapd v2 GPS fix and accuracy gate".
- `opendbc_repo/opendbc/car/tesla_ap1/slc_raise.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `opendbc_repo/opendbc/car/tesla_ap1/tests/test_ap1_op_long_set_speed.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `opendbc_repo/opendbc/car/tesla_ap1/tests/test_stalk_repeat_1mph.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/car/cruise.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/lib/ap1_curve_arbitration.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_down_tap_accel_cut.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_phase3_speed_control_pull_modes.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_preap_restore_last_set.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_stalk_gas_override_taps.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_stalk_up_exits_slc_from_target_speed.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/selfdrive/controls/tests/test_tap_latch_travel_speed.py`: "Stalk up tap from cruise target and smooth tap-down ramp".
- `openpilot/system/hardware/bg_reads.py`: "System and camera reliability updates".
- `openpilot/system/hardware/tests/test_hardwared_params_stall.py`: "System and camera reliability updates".
- `openpilot/selfdrive/ui/onroad/cameraview.py`: "System and camera reliability updates".
- `openpilot/selfdrive/locationd/calibrationd.py`: "System and camera reliability updates".
- `openpilot/selfdrive/locationd/test/test_calibrationd.py`: "System and camera reliability updates".
- `openpilot/common/realtime.py`: "System and camera reliability updates".
- `openpilot/system/qcomgpsd/modemdiag.py`: "System and camera reliability updates".
- `openpilot/selfdrive/selfdrived/helpers.py`: "System and camera reliability updates".
- `openpilot/common/params_keys.h`: "System and camera reliability updates".
- `openpilot/common/bogpilot_fresh_defaults.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/common/bogpilot_params.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/common/params_keys_bogpilot.h`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/common/tests/test_bogpilot_params.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/common/tests/test_lane_change_fresh_defaults.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/controls/lib/phase3_lanechange.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/bogpilot/bogpilot_defaults.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/bogpilot/phase3_lanechange.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/bogpilot/phase3_system_settings_feature_specs.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/tests/test_phase3_lanechange_section_reset.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/system/manager/bogpilot_startup.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `jetlink/openpilot/link.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `jetlink/openpilot/status.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `jetlink/openpilot/warp.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/jetlink_offline.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/test/test_jetlink_offline.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/jetlink_ui.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/onroad/bogpilot/jetlink_icon.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/bogpilot/phase2_vehicle_info.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".
- `openpilot/selfdrive/ui/tests/test_phase2_vehicle_info.py`: "Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row".

- `opendbc_repo/opendbc/car/tesla_ap1/**`: AP2 / AP2.5 Model S and X car port, auto-detection, stalk, radar/lead filters, dash takeover, and powertrain DAS_control counter ("AP2 / AP2.5 Model S and X and second-panda support").
- `opendbc_repo/opendbc/car/torque_data/substitute.toml`: AP2 Model S and X torque data substitution ("AP2 / AP2.5 Model S and X and second-panda support").
- `opendbc_repo/opendbc/safety/modes/tesla.h`: AP2 powertrain safety mode dispatch ("AP2 / AP2.5 Model S and X and second-panda support").
- `opendbc_repo/opendbc/safety/modes/tesla_ap2_pt.h`: AP2 powertrain panda safety mode ("AP2 / AP2.5 Model S and X and second-panda support").
- `opendbc_repo/opendbc/safety/tests/test_tesla_ap2_*.py`: AP2 powertrain panda safety and engage-hold tests ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/common/bogpilot_ap1_profile.py`: AP2 / AP2.5 parity with AP1 profile ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/common/bogpilot_onroad_toggles.py`: AP2 / AP2.5 onroad toggles parity ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/common/tests/test_decel_profile_forced_eco_plus.py`: AP2 / AP2.5 decel profile tests ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/common/tests/test_legacy_tesla_long_defaults.py`: AP2 / AP2.5 longitudinal defaults tests ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/selfdrive/car/**`: AP2 / AP2.5 stalk, runtime, longitudinal mode, trim persistence, and engage-hold tests ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/selfdrive/controls/**`: AP2 / AP2.5 radar/lead filters, planning, regen/decel, lane change, and parity tests ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/selfdrive/ui/**`: AP2 / AP2.5 Car Selection, Vehicle, Vehicle Info, tuning, gas/brake mounts, and pedal gauge parity ("AP2 / AP2.5 Model S and X and second-panda support").
- `openpilot/system/hardware/**`: AP2 / AP2.5 stale-thermal policy scope ("AP2 / AP2.5 Model S and X and second-panda support").
- `panda/SConscript`: STM32F4 black-panda build support and per-MCU include directory ("AP2 / AP2.5 Model S and X and second-panda support").
- `panda/board/**`: STM32F4 black-panda firmware source and rebuilt H7 + F4 prebuilts ("AP2 / AP2.5 Model S and X and second-panda support").
- `panda/python/**`: STM32F4 black-panda Python host support ("AP2 / AP2.5 Model S and X and second-panda support").
- `panda/tests/**`: STM32F4 black-panda MISRA/Python tests and rebuilt libpanda.so ("AP2 / AP2.5 Model S and X and second-panda support").

- `openpilot/selfdrive/selfdrived/alerts_offroad.json`: Offroad_SecondPandaFirmware alert ("AP2 / AP2.5 Model S and X and second-panda support").

- `opendbc_repo/opendbc/dbc/tesla_preap_buddy.dbc`: Pre-AP Tinkla Buddy display frame DBC ("Pre-AP Tinkla Buddy instrument cluster display").
- `opendbc_repo/opendbc/safety/modes/tesla_preap.h`: Pre-AP Tinkla Buddy safety flag and display-only TX checks ("Pre-AP Tinkla Buddy instrument cluster display").
- `opendbc_repo/opendbc/safety/tests/test_tesla_preap_tinkla_buddy.py`: Pre-AP Tinkla Buddy panda safety tests ("Pre-AP Tinkla Buddy instrument cluster display").

## Per-feature divergence files
Some changes are explained in their own file next to this one, in the same entry format. They are part of this record,
and their paths are listed in the index above.

- `docs/tesla/DIVERGENCES_C3_device_id.md`: positive comma 3 identification from the device tree model; refusal at
  start-up (`launch_env.sh` `c3_require_tici`, called first in `launch_chffrplus.sh`), in the manager and in
  `hardware.h`.
- `docs/tesla/DIVERGENCES_C3_launch_tici.md`: tici-only launch: removal of the overlay-swap `agnos.py --verify` line,
  NVMe partition 1 mount (`c3_mount_nvme`), stock loggerd-crash handling.
- `docs/tesla/DIVERGENCES_C3_camera_ar0231.md`: AR0231 sensor in the shared camerad (comma `release-tici` registers).
- `docs/tesla/DIVERGENCES_C3_pandad_usb.md`: pandad talks to the comma 3 F4 panda over USB, v16 health, IRQ affinity.
  An optional external second panda (black panda or external H7) is described in "AP2 / AP2.5 Model S and X and
  second-panda support".
- `docs/tici/AGNOS_C3.md` and `docs/tici/ROLLBACK.md`: AGNOS 18.4 manifest with the 12.8 abl and boot, swap preflight,
  boot chain check, updater loop that retries until the update succeeds, and the way back to stock with flash.comma.ai.
- "Panda (F4)" entries below: the Tesla-only F4 panda firmware source in `panda_tici/`.

## Committed binaries
Every committed binary that differs from the base is listed here with its sha256 and source. Each one must pass the
release-artifact gate on the exact outgoing tree before any release: the bytes must match the cited source, and binaries
built from this tree must be newer than their last source change.

- `openpilot/common/hardware/comma/updater_weston`: sha256
  `eba5f44e6a763e1f74d1c718993218adcc72cba4caafe99b595fa701151a4c54`, 10,448,792 bytes, ELF 64-bit aarch64. Byte copy
  of comma `release-tici` `system/hardware/tici/updater` at `551d088497144425feb14299c6d725b63f1b942e` (git blob
  `5773489ecaa783d455c6b9cd39a40d74afdd6373`), openpilot 0.10.0, MIT. Not built from this tree: the gate must check the
  bytes against that blob, not a rebuild. **Release-artifact gate: pending.**
- `openpilot/common/hardware/comma/updater_magic`: sha256
  `f92c0a9b41613e063b6a1cd086729f5555d9df6482249e171ed1e276272cad7d`, 24,709,520 bytes. The same bytes as the base's
  `openpilot/common/hardware/comma/updater` (renamed only; the report lists it as added and the old name as replaced by
  the wrapper script). **Release-artifact gate: pending** (unchanged bytes; it still has to run on AGNOS 18.4).
- Packaging: `tools/bogpilot/rc_package.py` treats `openpilot/common/hardware/comma/updater` as the wrapper script and
  the two binaries above as gated prebuilts; see "Packaging: updater script and gated updater prebuilts".

## Rebuilt prebuilts for AGNOS 18.4 userspace
The prebuilt binaries inherited from the base were built for AGNOS 19.9 against a different Python environment.
They are rebuilt for the comma 3: on the AGNOS 18.4 system image (glibc 2.39, aarch64) with its `/usr/local/venv` Python 3.12.3
(the interpreter `/etc/profile` activates for openpilot; nothing on the device creates another), from a tree at
`/data/openpilot`, with `scons -j6`. Source: the commit before the outputs commit, no source changes. Two clean builds at the
same path are byte-identical, except the rednose car and pose generated sources, whose output-argument names come from Python
hash randomisation (the compiled libraries are identical for identical sources). Every ELF is aarch64, needs at most
GLIBC_2.38 and resolves its libraries on 18.4. The previous loggerd and encoderd needed shared libavformat, libavcodec and
libavutil that 18.4 does not ship; the rebuilt ones link ffmpeg statically. The generated sources listed in the path index
(Cython C and C++, acados JSON and Makefile, rednose car and pose code, `compile_commands.json`) come from the same build
and carry only `/data/openpilot` and `/usr/local/venv` paths. `camerad`, `encoderd` and `visionipc_pyx.so` were rebuilt
with `/dev/ion` visible, so they use the ION VisionBuf (`tools/bogpilot/rc_ion_gate.py` passes); the hashes below are the
ION builds. Release-artifact gate: pending.

Later rebuilds on the same 18.4 system image, each from the commit before its outputs commit: `libparams_c.so` for the
Jetlink params keys; then `bridge`, `pandad`, `camerad`, `encoderd`, `loggerd` and `bootlog` for the services added
since (`bogpilotUIEvent`, `bogpilotCarGps`, `bogpilotCarState` at 20 Hz) and the current params table, together with
the regenerated `openpilot/cereal/gen/cpp` sources they compile against and the F4 panda images. Two clean builds of
those targets in separate trees are byte-identical; `camerad` and `encoderd` again see `/dev/ion`.

- `msgq_repo/msgq/ipc_pyx.so`: sha256 `dde78924ed809d99a08384285c3b8bc9b7c5abeed386ab8d400b7538af538b2f`
- `msgq_repo/msgq/visionipc/visionipc_pyx.so`: sha256 `e6d3960dcf67fe89b906d33a48613dc4b23cd0d83eb931c6706d90403495e1e6`
- `openpilot/cereal/messaging/bridge`: sha256 `7fe42a358e3595eb233335401e67b3c35696d06156b6e688638809c967a8fedf`
- `openpilot/common/libparams_c.so`: sha256 `5761a299bc334c66f8c600fc6f1ebe84bcf1c7c752f787e81f23b5d2057cc31a`
- `openpilot/selfdrive/controls/lib/longitudinal_mpc_lib/c_generated_code/acados_ocp_solver_pyx.so`: sha256 `1be699045149305dc5509a43e7797ca9ee55c355e7f701a871fe6cce28ca2415`
- `openpilot/selfdrive/controls/lib/longitudinal_mpc_lib/c_generated_code/libacados_ocp_solver_long.so`: sha256 `d60f7f310f95eb700b0bd688312d830801e88ceb82cacbedef34a123ff37c6f9`
- `openpilot/selfdrive/locationd/models/generated/libcar.so`: sha256 `7352d8cf738c486d58aedf65bf3a16ecd7f94c7254cff0b7eed5535fc40d5d65`
- `openpilot/selfdrive/locationd/models/generated/libpose.so`: sha256 `940bc9df65e7095208ae13e3d29ef7999d7ee0cfa32b13b7f784875b9b0f256c`
- `openpilot/selfdrive/pandad/pandad`: sha256 `b7cfb632b655ddd5a0d43d911f049bca4427b099dcf3e444f5e31291579dbfe7`
- `openpilot/system/camerad/camerad`: sha256 `d7592004b8f9c5dab8b751540a85b56cade47fb77a6d53f00d98b259456561d1`
- `openpilot/system/loggerd/bootlog`: sha256 `368fe8d0d46c7f6fa8881a3b3e1de5dbfa189b39cee5acf392bdd66ad9fdbe3c`
- `openpilot/system/loggerd/encoderd`: sha256 `c3aa3cabca4abaf4eee08236fb04b092ec5befbb19e0e3d3e4493081ff6acbcc`
- `openpilot/system/loggerd/loggerd`: sha256 `7ff9135207229b3eab6e57b343649b8ec66d02652759a5e0e5561a87ca9efa02`
- `panda_tici/board/obj/bootstub.panda.bin`: sha256 `4301935346dd910ac22cddc60db4990e74a422ca297cf7473e57ffb3efe74295`
- `panda_tici/board/obj/panda.bin.signed`: sha256 `ca1a2840f982743b889422d8e235d7952b37d01858d60e272a870b333fe73c07`
- `rednose_repo/rednose/helpers/ekf_sym_pyx.so`: sha256 `6bd31f2f237d242f0437cf0991cb2f0359b60472d497a3df03e17ad5d829bbf9`

Current committed prebuilts on this branch (rebuilt for the AP2 / AP2.5 and second-panda support, and the panda
firmware and libpanda again for the Pre-AP Tinkla Buddy display). These replace the hashes listed above for the
files that were rebuilt since:

- `openpilot/common/libparams_c.so`: sha256 `f1c7ea7a486fe8ddbedb97a321bde0ec28c4fd313a401125e142763054e553c9`
- `openpilot/selfdrive/pandad/pandad`: sha256 `e829be164cb0b8b57a1a519155e6b0d87d366e884bfded8917bc3a57c275e48a`
- `openpilot/system/camerad/camerad`: sha256 `8a041beeb6919d34e295bb247b5a3d189ebcba52b1e9022ee3b8e92e8f3288cd`
- `openpilot/system/loggerd/bootlog`: sha256 `9567058d9ce760e7680ea11e8a82ed6d7a1a99e4e9b9f17c1eccdb9fa8b884dd`
- `openpilot/system/loggerd/encoderd`: sha256 `971e9cc56d4f7fc899fbbfd9ca8f0adbeada4f8312e2b0458823e101f5004504`
- `openpilot/system/loggerd/loggerd`: sha256 `4933ed0a93b4530dc27747c06ebe83c63a7806215052a9c888172a35eea1428c`
- `panda_tici/board/obj/bootstub.panda.bin`: sha256 `d7f3f5d6315374631b4170a5bb14feb461c73da83f099dbff58b437849696219`
- `panda_tici/board/obj/panda.bin.signed`: sha256 `a2170f454ff0dde1b6503b3b06b9e37fce406a12a8aecbd530b8fea7c8489c04`,
  version `DEV-f62279c682709d3c4f1b5d1164d82728e0ca12ff-c-48fad563-DEBUG` (F4 source identity `48fad563`)
- `panda/board/obj/panda_h7.bin.signed`: sha256 `233b6902faa9a774ca42c19ef4c4a913607c379e8f90b1033813c330bde80586`
- `panda/board/obj/body_h7.bin.signed`: sha256 `37a25775d23fb7edf9f83ff53a247b5375a98962fcc37827fe5e5c145efa0337`
- `panda/board/obj/panda.bin.signed` (STM32F4 black panda): sha256 `be407a97c710ec2db8fc97694241fbd2626294010215f8f1642c71b7d624d81c`
- `panda/board/obj/bootstub.panda.bin` (STM32F4 black panda): sha256 `19aa56fb161d4668a66ec6c9e44364d40b42a15e375c75fd806e14ecb3094ea1`
- `panda/board/obj/version`: `DEV-f62279c682709d3c4f1b5d1164d82728e0ca12ff-c-c9a8312c-DEBUG` (panda source identity `c9a8312c`)
- `panda/tests/libpanda/libpanda.so`: sha256 `be0608a5e7794ac6ba78b9070d01ed70d93d3c6fd8591b02a87e8da9968820e8`

The other files listed above (`ipc_pyx.so`, `visionipc_pyx.so`, `bridge`, the acados libraries, `libcar.so`,
`libpose.so` and `ekf_sym_pyx.so`) are unchanged.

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
- Platforms: comma 3 (the comma 3X default is set to the same value).
- Reference behavior: `bogpilot-tesla` `openpilot/system/ui/lib/application.py:25` sets a 20 FPS target for `tizi`
  and 60 FPS for everything else, so a comma 3 would target 60. The comma four (`mici`) runs at 60 FPS paced by
  vblank control. Stock openpilot v0.10.0, the last release for the comma 3, draws its UI at 20 Hz
  (`selfdrive/ui/ui.h` `UI_FREQ = 20`).
- Our behavior: the table is `{'tici': 20, 'tizi': 20}`, so the comma 3 and the comma 3X default to 20 FPS; any other
  device falls back to 60, and the `mici` vblank control is unchanged. The `FPS` environment override is unchanged.
- Why: 20 FPS on comma 3 and comma 3X, matching stock openpilot v0.10.0's UI rate (selfdrive/ui/ui.h UI_FREQ = 20) and
  upstream's comma 3X target.
- Safety-relevant: no. Display rate only; no alert, control or panda change.
- Tests: `openpilot/system/ui/tests/test_c3_tici_fps.py`.
- Credits: comma openpilot v0.10.0 `selfdrive/ui/ui.h` and the comma openpilot raylib UI (MIT).

## Alert volume curve on the comma 3
- Platforms: comma 3.
- Reference behavior: `bogpilot-tesla` `openpilot/selfdrive/ui/soundd.py` uses `AMBIENT_DB = 22` and `VOLUME_BASE = 20`
  by default, and `AMBIENT_DB = 30` / `VOLUME_BASE = 10` only on `tizi`.
- Our behavior: `soundd.py` is the same as the main branch, so the comma 3 (`tici`) uses the main branch curve
  (22 / 20). BogPilot's per-alert volume settings and safety floors are unchanged.
- Why: the comma 3 follows the main branch alert volume curve.
- Safety-relevant: yes (alert audibility). Same curve and safety floors as the main branch.
- Tests: `openpilot/selfdrive/ui/tests/test_c3_tici_soundd.py` (device branch, comma 3 constants and curve values).
- Credits: BogPilot `bogpilot-tesla` soundd.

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

## AGNOS update screen on stock AGNOS 12.8 (updater wrapper)
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `launch_chffrplus.sh:27-29` runs `openpilot/common/hardware/comma/updater`
  (a Python zipapp that gets the display from AGNOS `magic` over `/tmp/drmfd.sock`). A comma 3 starts from stock AGNOS
  12.8, where weston owns the display and there is no `magic`, so that updater cannot draw the AGNOS update progress.
  Stock comma 3 (`release-tici` `system/hardware/tici/updater`) is a Wayland client for weston.
- Our behavior: the old zipapp is renamed `updater_magic` (bytes unchanged), the stock comma 3 updater is added as
  `updater_weston` (bytes unchanged), and `updater` is a bash wrapper written for this branch that picks what the
  running AGNOS can draw, as bogpilot-tesla-alpha does: `updater_weston` when `weston-ready` is active and it is
  runnable, else `updater_magic` when `pyray` imports and it is runnable, else `agnos.py --swap` directly (with
  `agnos_progress.py` reading its log when PyQt5 imports) and a reboot only when `agnos.py` exits 0. Even-numbered tries
  (`C3_AGNOS_TRY`, passed by `c3_agnos_update.sh`) use the direct path, so a screen updater that cannot run on the
  starting AGNOS is not the only path tried. It requires exactly two arguments. Every path runs this branch's
  `agnos.py`, so every flash still goes through the comma 3 checks. The path called by `launch_chffrplus.sh` is
  unchanged.
- Why: without it the first boot on stock 12.8 shows no update progress, or the update never starts.
- Safety-relevant: device bring-up only (which updater UI runs during the AGNOS install); no driving code. What gets
  flashed is decided by `agnos.py` and the manifest, not by this wrapper.
- Tests: `tools/bogpilot/tests/test_c3_updater_wrapper.py` (sha256 and size pins, ELF aarch64 header, fake systemctl:
  weston-ready active, inactive, no systemctl; bad argument counts; missing or non-executable updater; launch path
  unchanged; shellcheck when installed). Unverified on comma 3 hardware.
- Credits: comma `release-tici` updater (MIT); the wrapper is written for this branch.

## UI restart after a crash
- Platforms: comma 3.
- Reference behavior: stock openpilot's manager (`openpilot/system/manager/process.py`, `ensure_running`, `start`) never
  relaunches a process that exited on its own: `start()` returns while `proc` is set, so a crashed `ui` stays down
  until the manager restarts. Stock `selfdrived` raises `processNotRunning` (no entry, soft disable) for every process
  that should run and does not, the ui included.
- Our behavior: a generic opt-in, `ManagerProcess.restart_if_crash` (default False) and a `restart_if_crash` argument on
  `PythonProcess`; only `ui` uses it (`process_config.py`). `ensure_running` calls `restart_if_crashed()` for each
  process that should run. When a marked process has exited on its own (any exit code) and is not being stopped, the
  crash is logged with its exit code and count, and the restart waits `crash_wait_s`: 1, 2, 4, 8 and 16 s, then 30 s
  (`CRASH_WAIT_MAX_S`) for every further crash, with no limit on the number of restarts. Each restart is logged. A run
  that stays up for 60 s (`CRASH_COUNT_RESET_S`) starts the count again at 1, and a process that should no longer run
  has its count cleared. Every other process is unchanged and stays down after it exits. In `selfdrived.py`,
  `RESTARTED_UI_PROCESSES` (`ui` only) is left out of the `processNotRunning` check, so a ui that is down or waiting
  for its restart does not block engaging or disengage an engaged drive; it is still logged as `process_not_running`.
  Every other process that should run and does not still raises `processNotRunning`.
- Why: on the comma 3 the UI runs on a new display stack (AGNOS 18.4 userspace on the comma 3 kernel); an EGL or
  display failure would otherwise leave the boot background on screen with no driving UI until a reboot. A growing wait
  keeps a UI that fails at once from respawning on every manager loop.
- Safety-relevant: yes, the ui is the only process whose absence no longer disengages. The ui only draws: control,
  panda, alert generation and alert sounds (`soundd`) do not depend on it, so alerts are still sounded while it
  restarts. A dead controlsd, selfdrived, modeld, camerad, pandad or any other process still soft-disables.
- Tests: `tools/bogpilot/tests/test_c3_ui_restart.py` (wait sequence and cap; crashed ui restarted after the wait; no
  restart limit; count reset after 60 s up; any exit code counts; unmarked Python and native processes stay down; not
  restarted when it should not run or while stopping; running ui untouched; only ui is marked);
  `tools/bogpilot/tests/test_c3_ui_restart_engaged.py` (a dead ui alone raises no `processNotRunning` and is logged;
  each dead driving process still raises it, also together with a dead ui; `processNotRunning` is no entry and soft
  disable).
- Credits: written for this branch on comma's manager (MIT).

## AGNOS updater loop at first boot: retry until it succeeds
- Platforms: comma 3.
- Reference behavior: stock comma 3 (`release-tici` `launch_chffrplus.sh`) runs the updater once per boot and stays on
  its "Update failed" screen until a reboot, which runs it again; current stock runs it in `while true`. Neither ever
  gives up or starts openpilot on a mismatched AGNOS.
- Our behavior: `agnos_init` calls `openpilot/common/hardware/comma/c3_agnos_update.sh`, which runs the updater again
  after every failed try, without a limit: 10 s between the first 5 tries (`C3_AGNOS_SCREEN_AFTER`), then 5 minutes
  (`C3_AGNOS_LONG_DELAY_S`, the stock background updater's wait after a failed update). One failure log per boot under
  `/data/log` gets a line per try. During each long wait it starts the hold screen `c3_hold_screen.py` (raylib when
  pyray imports, with or without weston, else PyQt5, a Wayland client under weston; stock AGNOS 12.8 has no PyQt5 and
  draws its own `/usr/comma/setup` and `/usr/comma/reset` with raylib under weston) and stops it before the next try,
  so the update screens can draw. The screen shows the way out a tester can take without SSH (it tries again by itself;
  a power-cycle also runs it; flash.comma.ai to go back to stock). It only draws text; if it cannot start or exits, the
  tries go on with the logs only. If the loop ever returned, `launch_chffrplus.sh` still waits instead of starting
  openpilot. The updater it runs is the wrapper script `openpilot/common/hardware/comma/updater` (see "AGNOS update
  screen on stock AGNOS 12.8 (updater wrapper)"), which picks `updater_weston` or `updater_magic`. Inside one try,
  `agnos.py` gives each partition 10 download tries, rotating through the partition's URLs (`c3_manifest.image_urls`:
  the primary on `commadist.azureedge.net` plus optional `mirror_urls` on `OFFICIAL_IMAGE_HOSTS` only; the committed
  manifest has none, as comma's manifests use one host) and waiting 10 s after each full pass; network errors, a hash
  or size mismatch and a corrupt xz stream are retried, safety refusals are not. Before any write,
  `c3_manifest.check_boot_chain` refuses any boot chain other than the pinned one (abl and boot from AGNOS 12.8; xbl,
  xbl_config, aop and devcfg from AGNOS 18.4). The target slot stays unbootable until a full read-back has passed.
  Details: `docs/tici/AGNOS_C3.md` (rules 3a, 3b, 7, 7a and 7b).
- Why: as stock, a device that cannot finish the update keeps trying instead of stopping for good, and never runs
  openpilot on the wrong AGNOS; the long wait and the single log per boot keep a device left waiting from spinning or
  filling `/data`.
- Safety-relevant: device bring-up only. Fails closed: no path from a failed update to starting openpilot, and no
  bootloader other than the pinned comma 3 chain is ever written.
- Tests: `test_c3_agnos_update_sh.py` (tries past the old limit of 5; runs until killed; short then long waits; one
  log per run; messages with and without a recorded swap; the screen stopped before each try; the launcher never
  starts openpilot on a mismatch); `test_c3_agnos_retry.py` (10 download tries per partition, waits, rotation through
  mirrors, corrupt downloads retried, safety refusals not retried, no slot switch after failed downloads, the target
  left unbootable; boot chain refusal before any write, including the stock AGNOS 18.4 abl; only the official host);
  `test_c3_hold_screen.py` (screen text, which screen is picked: pyray first with and without weston, PyQt5 only
  without pyray, logs only with neither; the tries go on when the screen fails; `XDG_RUNTIME_DIR` is set for raylib
  only under weston; offscreen renders when PyQt5 or pyray is installed); `tools/bogpilot/tests/test_c3_updater_wrapper.py`
  checks that the launch script hands the wrapper path to the loop.
- Credits: written for this branch; retry behavior as stock openpilot (MIT).

## Installer refuses every device but the comma 3
- Platforms: comma 3 (refusal shown on every other device).
- Reference behavior: bogpilot-tesla-fix `openpilot/selfdrive/ui/installer/installer.cc` reads the device tree model
  only to choose the screen layout (`big_ui` for tici or tizi) and installs on any device. Stock comma 3
  (`release-tici` `selfdrive/ui/installer/installer.cc`) has no device check either.
- Our behavior: `installer::device_supported()` (new, `installer_logic.h`) accepts only the model `tici`. Before
  anything else runs (also before the "finishing setup" path when `/data/continue.sh` exists), any other device, or a
  model that cannot be read, gets a "Wrong device" screen ("<branch> is for the comma 3 only. This device is <model>.
  Nothing was downloaded or installed."), a `refused:` line in `/data/bogpilot_installer.log`, and the installer exits
  1, so AGNOS returns to setup. Nothing is cloned and `/data/continue.sh` is not written. The comma 3 path is unchanged.
  Under `INSTALLER_TEST` the model file is read under `INSTALLER_TEST_ROOT`, like the other test paths.
- Why: defence in depth. The branch's own start-up guard is the real protection; the installer is the first place a
  wrong device can be stopped before a download.
- Safety-relevant: fails closed; no change to driving code.
- Tests: `openpilot/selfdrive/ui/installer/tests/test_installer_logic.cc` (accept and refuse cases);
  `tools/bogpilot/tests/test_c3_installer_refusal.py` (host build with `INSTALLER_TEST` and a fake git: tizi, mici,
  look-alike and missing or empty models are refused with no git call and nothing written; refused even with an
  existing install; tici goes on to clone `bogpilot-tesla-c3` from `https://github.com/BogPilot/openpilot.git`).
- Credits: BogPilot installer; written for this branch.

## Installer ELF check
- Platforms: comma 3 (build tooling, host only).
- Reference behavior: bogpilot-tesla-fix only checks an installer's size at build time (`selfdrive/ui/SConscript`).
- Our behavior: `tools/bogpilot/c3_installer_elf_check.py` (new) reads a built installer without running it: ELF64
  aarch64, the `NEEDED` libraries, the highest `GLIBC_` version it needs (default limit 2.39, the glibc of AGNOS 12.8
  and 18.4), and the patchable repository and branch fields (`https://github.com/BogPilot/openpilot.git?` and
  `bogpilot-tesla-c3?`). Profile `weston` (stock AGNOS 12.8 / 13 and older) needs `libwayland-client` and
  `libwayland-egl` and must not link `libdrm` or `libgbm`; profile `drm` (AGNOS 14 and newer) needs `libdrm`, allows
  but does not need `libgbm`, and fails on any Wayland library (`libwayland-*`).
- Why: the installer served to a stock comma 3 has to be a Wayland client; the current DRM installer cannot draw on
  AGNOS 12.8 because weston holds the display and there is no `magic`. This catches the wrong variant before it is
  published.
- Safety-relevant: no runtime change.
- Tests: `tools/bogpilot/tests/test_c3_installer_elf_check.py` (synthetic ELF files for pass and fail cases of each
  rule, including `drm` with `libdrm` only, `libdrm` plus `libgbm`, no `libdrm`, and each Wayland library; CLI exit
  codes; and the committed aarch64 `updater_weston` parsed for real).
- Credits: written for this branch. The library sets follow comma's stock installers: the AGNOS 12.8 one links
  `libwayland-client.so.0`, `libwayland-egl.so.1`, `libEGL_adreno.so`, `libGLESv2_adreno.so` (GLIBC 2.29 at most).

## comma 3 installer variants (weston for AGNOS 13 and older, drm for 14 and newer)
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix `openpilot/selfdrive/ui/SConscript:16-36` builds `installer_bogpilot` and
  `installer_bogpilot_fix`, both with the raylib comma DRM backend (`raylib_comma`, `GLESv2`, `EGL`, `gbm`, `drm`),
  which gets the display from AGNOS `magic`. A stock comma 3 on AGNOS 12.8 has weston and no `magic`. Stock comma 3
  (`release-tici` `selfdrive/ui/SConscript:66-98`) linked its installer against a Wayland raylib with `raylib`,
  `GLESv2`, `wayland-client`, `wayland-egl` and `EGL` on larch64.
- Our behavior: only this branch's installer is built: `installer_bogpilot_c3` (DRM, unchanged libraries, for AGNOS 14
  and newer) and, only when `C3_WESTON_RAYLIB_DIR` points at a Wayland-platform raylib (`include/raylib.h`,
  `lib/libraylib.a`) for the AGNOS 12.8 userspace, `installer_bogpilot_c3_weston` with the stock comma 3 library set
  and `INSTALLER_WESTON=1`. Same `installer.cc`; it logs `variant=weston` or `variant=drm` at start. The default build is
  unchanged apart from the installer list. `docs/tici/INSTALLER.md` describes the routes and what the
  installer.bogpilot.app host would need; nothing here changes the host.
- Why: the installer a stock comma 3 downloads has to be a Wayland client, while a comma 3 that already runs this
  branch's AGNOS 18.4 needs the DRM one.
- Safety-relevant: no driving code. Both variants refuse every device but the comma 3.
- Tests: `tools/bogpilot/tests/test_c3_installer_variants.py` (installer list, DRM libraries unchanged, Wayland
  libraries and defines, opt-in guard, variant logged by host builds of both). Not built for a device yet: the
  `weston` variant needs a build environment that does not exist yet, and every built file must pass
  `tools/bogpilot/c3_installer_elf_check.py`.
- Credits: comma `release-tici` installer build (MIT); BogPilot installer.

## Beta-test guide and measurement script
- Platforms: comma 3.
- Reference behavior: bogpilot-tesla-fix has no comma 3 test guide or measurement tool.
- Our behavior: `docs/tici/BETA_TESTING.md` (new) gives the install steps, starting best from stock (0.10.0 on AGNOS 12.8, SSH
  with a GitHub SSH key, power and a PC ready for flash.comma.ai, install address and fallback, do not interrupt the
  AGNOS step, what to send back), the black-screen checks and the way back to stock. `tools/bogpilot/c3_measure.py`
  (new) runs on the device: it reads the model, `/VERSION`, kernel version, boot slot, memory, NVMe mounts, AGNOS logs
  and `arm-smmu` faults, and samples `deviceState` (`cpuTempC`, `gpuTempC`, `thermalZones`, `memoryUsagePercent`,
  `started`), `uiDebug` (`frameTimeMillis`, message rate), `modelV2` (`frameDropPerc`, `modelExecutionTime`) and the
  camera states (`frameId` rate). With `--wait-ui` it records the uptime at the first UI frame (boot to UI). Times are
  US Eastern, temperatures °F; it flags a GPU at or over 203 °F. It writes only its own JSON and text report.
- Why: comma 3 figures come from measurements on comma 3 devices.
- Safety-relevant: no runtime change; the script is read-only and never runs sudo.
- Tests: `tools/bogpilot/tests/test_c3_measure.py` (°F, ET with and without zoneinfo including the DST switch hours,
  parsers, sampling with a fake message source and clock, boot-to-UI, report files only in the output folder, a
  failed message sample still writes the report).
- Credits: field names from this tree's `openpilot/cereal/log.capnp` and `services.py`.

## Packaging: updater script and gated updater prebuilts
- Platforms: comma 3 (packaging tool, host only).
- Reference behavior: bogpilot-tesla-fix `tools/bogpilot/rc_package.py` lets `openpilot/common/hardware/comma/updater`
  differ from source when it is in the artifact manifest, the same way as the native build outputs.
- Our behavior: `updater` is the wrapper script. It must be tracked source byte for byte (no manifest override), an
  executable text file starting with `#!`, under 64 KiB, with no NUL bytes and not an ELF, and it is refused if the
  artifact manifest lists it. `updater_magic` (Python zipapp, manifest format `data`) and `updater_weston` (manifest
  format `elf-aarch64`) are gated prebuilts: when the wrapper ships, both must ship and be in the artifact manifest at
  mode 0755 with their own format, size and sha256. The report lists them under `gated_prebuilts` and adds a
  "release-artifact gate still required" prerequisite; `provenance_gate_pass` stays false as before. A tree without
  the wrapper gets the same report as before plus an empty `gated_prebuilts`.
- Why: the old rule would let a manifest replace the wrapper with a different file and would not require either real
  updater to be checksummed.
- Safety-relevant: no runtime change. Packaging only gets stricter; nothing is built or installed.
- Tests: `tools/bogpilot/tests/test_c3_rc_package_updater.py` (paths and formats match this tree; wrapper plus both
  manifested prebuilts pass and stay gated; tree without the wrapper unchanged; wrapper in the manifest, wrapper as ELF,
  not a script, not executable, a zipapp or too big; each prebuilt unmanifested, missing, wrong format, wrong mode, wrong
  checksum; an edited wrapper is source drift). The existing `tools/bogpilot/tests/test_rc_package.py` still passes.
- Credits: written for this branch on top of the existing packaging tool.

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
- Why: a clean, comma-MIT base for the F4 build with a reviewable diff for every later change.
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

## Panda (F4): prebuilt guard and firmware evidence gate
- Platforms: comma 3 internal panda (F4). Host tools only; the H7 guard and gate are unchanged.
- Reference behaviour: BogPilot `tools/bogpilot/panda_prebuilt_guard.py` refuses a commit whose prebuilt H7 firmware
  (`panda/board/obj/version`) does not carry the panda source identity of that commit, and
  `tools/bogpilot/rc_firmware_gate.py` checks the evidence of two preserved H7 builds (source manifest, archive, pinned
  certificates, flags and toolchain, debug signature, repeat build). Neither knows the F4 image.
- Our behaviour: two F4 tools with the same structure.
  `tools/bogpilot/panda_tici_prebuilt_guard.py` (root or git mode) refuses unless `panda_tici/board/obj/version` is a
  clean `DEV-<commit>-c-<id>-DEBUG` whose identity equals the F4 source identity of the tree
  (`panda_tici/build_identity_f4.py` inventory), `gitversion.h` carries it, `panda.bin.signed` has a valid length header
  and VERS 2 footer and embeds exactly that version, and `panda/main.elf` embeds it and passes `panda_tici/f4_link_gate.py`
  with the committed signed size. Root mode also checks the F4 source pins; git mode checks that the version's source
  commit is an ancestor with the same identity. `tools/bogpilot/rc_firmware_gate_f4.py` is the F4 evidence gate: target
  `tici-f4` manifest (`.panda-tici-source.json`), independent F4 re-inventory of source and archive, pinned certificates
  (the F4 build signs with the H7 tree's keys), every flag literal of `panda_tici/SConscript`, the DEBUG signing lines,
  the pinned uv.lock toolchain (13.2.1, Arm GNU Toolchain 13.2.rel1), debug-key signature check, F4 compile flags
  (no H7 or body flags), the size gate on each build and byte-identical repeat builds. It reuses the H7 gate's signature
  helpers and the H7 guard's git inventory helper (imported, not changed).
- Why: the comma 3 runs only the F4 image; the H7 checks say nothing about it, and a stale or oversized F4 image must
  not be committed or released.
- Safety-relevant: yes (release integrity). No firmware or runtime change; no file in the F4 identity scope is touched,
  so the F4 identity of this tree is unchanged.
- Tests: `tools/bogpilot/tests/test_panda_tici_prebuilt_guard.py` (on a copy of this tree's F4 sources with synthetic
  prebuilts: pass in both modes; F4 source, safety mode and version header changes refused; H7-only and test-only
  changes keep the F4 identity; source-pin break, foreign or dirty source commit, gitversion mismatch, stale or doubled
  embedded version, malformed image, size-gate and hook failures, missing files refused; real tree checked once the
  F4 prebuilt is committed). `tools/bogpilot/tests/test_rc_firmware_gate_f4.py` (synthetic RSA key and ELFs; each check
  fails closed; real-tree pins and inventory match `build_identity_f4.py`).
- Credits: BogPilot H7 guard and gate (structure); comma.ai panda (MIT) F4 limits through `f4_link_gate.py`.

## H7 panda identity checks retired on the comma 3
- Platforms: comma 3 (tests only). The H7 guard and the code 4 pairing tool are unchanged.
- Later on this branch: with second-panda support, `panda/board/obj/` holds rebuilt H7, body H7 and STM32F4
  black-panda firmware for an external second panda, built from this tree's panda source. The H7 real-tree guard test is
  still skipped; `tools/bogpilot/panda_prebuilt_guard.py` passes on the committed tree (see "Current committed
  prebuilts" under "Rebuilt prebuilts for AGNOS 18.4 userspace"). The text below describes the earlier state.
- Reference behaviour: bogpilot-tesla-fix checks on the real tree that the committed H7 prebuilt
  (`panda/board/obj/version`) carries the H7 source identity: `test_panda_prebuilt_guard.py::test_real_tree_passes`
  and `test_err4_panda_pairing.py::test_this_tree_passes_with_its_computed_panda_identity` (the AP1 code 4 recovery
  ships only with panda firmware built from the source that holds its rule).
- Our behaviour: the comma 3 never runs the H7 image, and this branch's `SConstruct` adds `usb-1.0` to the allowed
  system libraries for pandad. `SConstruct` is an H7 identity input, so the H7 identity of this tree (f697963a) no longer
  matches the committed H7 prebuilt (9b182e30); rebuilding the H7 image would only produce an image this device does
  not use. On this branch the H7 real-tree guard test is skipped with that reason, and the code 4 pairing test checks
  the F4 firmware instead: the recovery and its rule markers are present, the F4 registry builds the Tesla modes, the
  rule header is an F4 identity input, and the committed F4 prebuilt passes `panda_tici_prebuilt_guard.py` (skipped,
  with a reason, until the F4 prebuilt is committed). All synthetic H7 guard and pairing tests still run.
- Why: keep a real-tree firmware check that matches the firmware this device runs, instead of a permanent failure on
  an unused image.
- Safety-relevant: yes (release integrity). No runtime change. The F4 real-tree checks become mandatory once the F4
  prebuilt is in the tree.
- Tests: the two files above; `tools/bogpilot/tests/test_panda_tici_prebuilt_guard.py::test_real_tree`.
- Credits: BogPilot H7 guard and code 4 pairing tests.

## AGNOS: userdata_30 row in the composed all-partitions list
- Platforms: comma 3. Reference file only; nothing flashes from it.
- Reference behaviour: comma's AGNOS 18.4 `all-partitions.json` (commaai/openpilot `c87f613659fa`) lists
  `userdata_90` and `userdata_89` but no `userdata_30`; the 12.8 list (`release-tici` `551d0884`) has all three.
  flash.comma.ai (`manager.js`) maps every comma 3 UFS part it recognises to `userdata_30`.
- Our behaviour: `c3_manifest.compose_all_partitions` builds the committed `all-partitions.json` as before (18.4 rows,
  12.8 abl and boot) and appends the 12.8 `userdata_30` row when 18.4 has none. The flash manifest `agnos.json`, the
  pinned rows in `c3_manifest.PINNED` and every flash path are unchanged.
- Why: a full-device image list for the comma 3 without the userdata image its flash chips use is incomplete.
- Safety-relevant: no runtime change (`agnos.py` and the preflight never read this file).
- Tests: `openpilot/common/hardware/comma/tests/test_c3_manifest.py` (exact composition; the row is the 12.8 row, last,
  once; the 18.4 userdata rows unchanged; never in `agnos.json` or the pins; fails without the 12.8 row; an 18.4 row
  would win).
- Credits: comma.ai openpilot (MIT) manifests.

## Packaging: release package and build gate for AGNOS 18.4 and the F4 panda

- Reference behavior: the comma 3X package and build gate (`tools/bogpilot/rc_package.py`,
  `tools/bogpilot/rc_build_gate.py`) require `agnos_version` 19.9, the H7 firmware outputs, the H7 code 4 pairing and the
  build environment `agnos:19.9-build/aarch64`.
- This branch: both require `agnos_version` 18.4. `rc_package.py` adds `check_c3_agnos` (shipped `agnos.json` passes
  `c3_manifest.check_manifest`, 18.4 rows with the 12.8 abl and boot; `all-partitions.json` carries every flash row
  unchanged plus the 12.8 `userdata_30` row; the pin still says 18.4 with abl and boot from 12.8) and `check_c3_firmware`
  (F4 prebuilt guard, untracked `.panda-tici-source.json` for the exact candidate checked against the files, F4 source
  pins, and the AP1 code 4 recovery paired with the F4 firmware rule). Required firmware artifacts are the F4
  `panda.bin.signed` and `panda/main.elf`; firmware output rules cover `panda_tici/board/obj/` too. The H7
  `.panda-source.json` check is kept; the H7 pairing call is replaced. The report records both AGNOS manifest hashes and
  the F4 firmware result. `rc_build_gate.py` accepts the untracked F4 provenance file, allows ARM32 firmware ELFs under
  `panda_tici/board/obj/`, and expects the build environment `agnos:18.4-container/aarch64`; the ION VisionBuf evidence
  is still required.
- Why: the comma 3 runs AGNOS 18.4 userspace with the 12.8 abl and boot and only the internal F4 panda, so the 3X values
  would refuse every comma 3 package, and the H7 pairing does not cover the firmware that actually runs.
- Tests: `tools/bogpilot/tests/test_c3_rc_package_184.py` (real composed manifests: pass, missing file, 18.4 boot hash,
  missing `userdata_30`, changed abl row, 19.9 pin; F4 firmware on a copy of the real F4 sources with synthetic
  prebuilts: pass and paired, provenance for another commit, provenance missing, F4 source change, code 4 rule removed).
  `test_rc_package.py` uses the real AGNOS files, synthetic F4 outputs and a stubbed F4 check; 19.9 is now refused.
  `test_rc_build_gate.py` adds the F4 ELF, 19.9 refusal and F4 provenance cases. `test_c3_rc_package_updater.py` and
  `test_err4_panda_pairing.py` follow the new prerequisites and call.
- Validation: host pytest only; no package was built for a device and nothing was installed.

## Installer: comma 3 weston installer from the v0.10.0 source

- Reference behavior: the stock comma 3 installer for AGNOS 12.8 is release-tici (openpilot v0.10.0)
  `selfdrive/ui/installer/installer.cc` (MIT, comma.ai): Wayland raylib, one font, no device check, no retries, asserts on
  failure, no log. This branch's `weston` target previously compiled the v0.11.2-based `installer.cc` with
  `INSTALLER_WESTON`, which uses three fonts and draws for several screen sizes.
- Our behavior: new `openpilot/selfdrive/ui/installer/installer_c3_weston.cc` keeps the v0.10.0 screen (2160x1080,
  embedded `inter-ascii.ttf` only) and only the raylib calls v0.10.0 made, and takes the BogPilot logic from
  `installer.cc` and `installer_logic.h`: comma 3 only refusal before any download, network-time wait, shallow
  single-branch clone, factory-cache fetch of only `bogpilot-tesla-c3` with fallback to a clean clone, git stall
  limits and retries, error screen returning to setup, `/data/bogpilot_installer.log`, boot background install. The
  comma-internal ssh key/params block is not carried over. `openpilot/selfdrive/ui/SConscript` builds the opt-in
  `installer_bogpilot_c3_weston` target (still only with `C3_WESTON_RAYLIB_DIR`) from this file with the continue
  script and one font; `weston_defines` is now only the branch. The `drm` target and `installer.cc` are unchanged.
- Why: the stock comma 3 runs weston on AGNOS 12.8, and the Wayland raylib of that userspace is the one the v0.10.0
  installer linked; staying on its API keeps the binary linkable there.
- Tests: `tools/bogpilot/tests/test_c3_installer_weston.py` (host build with `-DINSTALLER_TEST`, fake git: refusal of
  other devices, three clone attempts with stall options, successful install writes `continue.sh`, factory-cache fetch of
  only our branch then clone fallback, finishing screen when installed; raylib calls are a subset of the v0.10.0 set;
  credit present; SConscript target). `test_c3_installer_variants.py` follows the new define set.
- Validation: host only (clang++). The ARM binary is not built; that needs an AGNOS 12.8 userspace container.

## Panda (F4) and packaging: bootstub required, device build layout and build order

- Reference behavior: the H7 guard and gates check the app image only against the committed bootstub path; the 3X build
  gate expects a repo `.venv` and does not check the order of the firmware and ARM builds.
- This branch: `tools/bogpilot/panda_tici_prebuilt_guard.py` and `tools/bogpilot/rc_firmware_gate_f4.py` require both
  F4 images. `panda_tici/board/obj/bootstub.panda.bin` must be present (clear "F4 bootstub image missing" refusal while
  its build is pending), raw, at most 16 KiB below the app start, with the F4 stack top and a Thumb reset vector in the
  bootstub sector, and no other firmware version embedded; the evidence gate hashes it with the app outputs.
  `tools/bogpilot/rc_package.py` requires it as a shipped artifact. `tools/bogpilot/rc_build_gate.py` requires the build
  receipt to show the tree bound at `/data/openpilot`, the image Python `/usr/local/venv/bin/python3`, and the F4
  firmware built before the ARM build, and refuses a candidate whose committed F4 version is stamped dirty.
- Why: the comma 3 panda needs a matching bootstub and app; the device runs the image's Python from `/data/openpilot`;
  an F4 build after the ARM outputs land stamps a dirty identity. `panda_tici/board/obj/` is not tracked yet, so the
  checks are written for the paths where the images will be committed and the real-tree tests skip until then.
- Tests: `test_panda_tici_prebuilt_guard.py` (missing bootstub in root and git mode, six bad bootstubs, bootstub without
  a version string), `test_rc_firmware_gate_f4.py` (missing and bad bootstub), `test_rc_build_gate.py` (mount, Python,
  build order, dirty F4 identity). Host only.

## Panda (F4): the committed set is the bootstub, the signed app and the version

- Reference behavior: the H7 guard also requires the committed `gitversion.h` and `main.elf` of the H7 build.
- This branch: the comma 3 outputs-only commit holds `panda_tici/board/obj/bootstub.panda.bin`, `panda.bin.signed` and
  `version`. `panda_tici_prebuilt_guard.py` therefore treats `gitversion.h` and `panda/main.elf` as optional: each is
  checked when present (version string, size gate with stack headroom) and, without the ELF, the signed image must fit
  the app sectors and the result line says the stack headroom was not checked there; the evidence gate
  `rc_firmware_gate_f4.py` runs the ELF checks on the build outputs. `rc_package.py` requires the bootstub and the signed
  image as shipped artifacts and `main.elf` only if shipped. The real-tree tests now run against the committed images.
- Why: the guard must pass on the tree as committed, and the identity is already bound by the version string embedded in
  the signed image and the bootstub.
- Tests: `test_panda_tici_prebuilt_guard.py` (real tree: images, vector, size, identity in tree and git mode; optional
  files checked when present; oversize image refused without the ELF), `test_err4_panda_pairing.py` real-tree pairing.

## Installer: the weston installer was built once and checked on the host

- Reference behavior: the stock comma 3 installer for AGNOS 12.8 is a committed-by-comma download served by the installer
  host; this branch ignores installer outputs (`installer/installers/*`) and had no built weston installer.
- This branch: `docs/tici/INSTALLER.md` records one build of `installer_c3_weston.cc` inside an AGNOS 12.8 container with
  the release-tici Wayland raylib (comma, MIT): byte-identical on a second build, ELF check passing, no missing libraries,
  highest glibc symbol 2.38, no private strings. No code changed; the binary is staged outside the repository and is not
  installed, booted or published.
- Why: so the host-side artifact gate can start from a known binary. Drawing under weston is unverified on
  comma 3 hardware.

## pandad: panda USB access probe, narrow USB permission rule, image check

- Reference behavior: comma's comma 3 release (release-tici, AGNOS 12.8) opens the 3801 panda as the comma user with no
  vendor udev rule and no access step; it relies on the udev default (USB nodes 0664, group root) and on comma being in
  group root. A panda node it cannot open looks the same as no panda (it is counted towards the DFU recovery).
- This branch, probe: `openpilot/selfdrive/pandad/usb_access.py` (written for this branch) is read only. At startup
  pandad logs its uid, gid and groups and each panda node's mode, user and group (`pandad.usb_access`). When no panda
  answers, a panda node that exists but is not readable and writable is a separate state, `no_access` ("No USB access
  (permission denied)" on the Vehicle screen): it is never counted towards the DFU recovery or reflashed, and pandad
  retries at the longest backoff. The probe changes no permission and runs no command.
- This branch, wait: for newer AGNOS (20.4 and later, which has no `udevadm`, so the launch rule below skips itself) pandad
  waits for a panda that is on the USB bus but whose device node it cannot open yet. It only runs when the usual scan
  found no panda and the probe sees a panda node that is missing or not readable and writable. It then polls the probe
  every 0.1 s for up to 15 s (`wait_for_access` in `usb_access.py`), logging when it starts, every 5 s, and how it ended
  (`pandad.usb_access_wait`); once the node is usable it looks for the panda again and carries on. It is bounded and
  fail-open: on timeout (or an error in the wait) it only logs, and the result is the same `no_access` or missing result
  as without the wait. It does nothing when no panda is on the bus (the normal missing-panda wait covers that) or when
  the panda already answered, so on AGNOS 12.8 and 18.4, where the node is usable at once, nothing changes. Python only;
  no committed binary or firmware image changes. Unverified on comma 3 hardware with an image that tightens USB access.
- This branch, rule: `c3_panda_usb_rule` in `launch_env.sh`, called from `launch_chffrplus.sh` right after the NVMe mount and
  before the manager, writes one udev rule file on the run tmpfs (gone at the next boot) that sets mode 0666 for exactly
  USB 3801:ddcc (panda app) and 3801:ddee (panda bootloader), and also for the older panda vendor id, bbaa:ddcc and
  bbaa:ddee, and for the panda in the ST bootloader, 0483:df11, asks udev to reload, and re-applies it to those five
  ids only. It replaces an earlier one-node `sudo -n chmod 0666` run from pandad on a node it could not open.
- Why: newer AGNOS images are built without every rule the comma 3 relied on (vendor 3801 never had its own rule on
  stock AGNOS 12.8 or 18.4; the node was reachable only through the 0664 root-group default). A rule for the panda's own
  ids is the narrow way to keep the node reachable on an image that tightens the default, as the project intends to
  follow newer AGNOS releases on the comma 3. The reason a newer image needs it was not stated by the images' authors
  and is not proven on a comma 3.
- Harmless on AGNOS 12.8 and 18.4: the mode only widens from 0664 to 0666 for those five ids. An image with no `udevadm`
  is skipped with a log line; a rule file already in place with the same content makes no change; any failing step is
  logged and boot continues. What runs as root, each bounded to 5 s with fixed arguments: `mkdir -p` of the rules
  directory, `install` of the rule file, `udevadm control --reload-rules`, and `udevadm trigger` limited to the five ids.
  Not done: batching the image's GPIO udev rules (a bind mount over a file under /etc) is not reproduced; it is not
  needed on 12.8 or 18.4 and would be a broad root change.
- The host test `test_c3_agnos_usb_access.py` checks the recorded AGNOS 18.4 image facts (comma in group root,
  passwordless sudo, USB default 0664 with no tighter rule, comma.service as User=comma, continue.sh not under sudo) from
  `tools/bogpilot/evidence/agnos_18.4_usb_access.json`; `tools/bogpilot/agnos_usb_access_evidence.py refresh` re-collects
  it from an extracted root filesystem. Beta testers run `docs/tici/PANDA_USB_CHECK.md`. Unverified on comma 3 hardware.
- Tests: `test_c3_pandad_usb_access.py` (probe states, logged identity, no change and no command, pandad state
  machine), `test_c3_panda_usb_rule.py` (rule content, exact root commands, already in place, no udevadm, each failing
  step), `test_c3_agnos_usb_access.py` (image facts, each broken fact reported, refresh round trip).

## Recording storage: internal fallback when the NVMe drive fails

- Reference behavior: comma's comma 3 release (v0.10.0) wrote drives to the NVMe drive and its `selfdrived` raised no
  process alert for a `loggerd` crash on a comma 3 with NVMe. Current comma openpilot has no such exception: every
  process that should run and does not raises `processNotRunning` (comma removed its comma 3 specific code in
  `3e2549f2b`, "remove tici-specific code", 2025-08-28).
- This branch: the exception is removed, so a dead `loggerd` shows the stock alert again. In its place
  `openpilot/system/manager/storage_fallback.py` (written for this branch, no device specific code) lets recording
  survive a drive failure. The manager calls it once per loop. It reads the mount table once a second and, when an NVMe
  drive is mounted at or above the recording directory and the mount has turned read-only, its block device is gone, or
  the mount has disappeared, it runs one worker that detaches the failed mount, leaves a writable directory on internal
  storage in its place, proves it with a synced write, and then the manager stops `loggerd` (SIGINT, SIGKILL after 5 s)
  and starts it again so new drives record to internal storage. If `loggerd` dies while the drive still looks healthy, a
  write check in the worker decides whether the drive is bad (checked again at most every 30 s). A device with no NVMe
  mounted on the recording directory (a comma 3X or comma four) is never touched.
- What runs as root: `sudo -n umount --lazy -- <the failed NVMe mount point>`, only after the worker re-reads the mount
  table and finds the same mount, an NVMe source, and a read-only or vanished device; and `sudo -n chown --no-dereference
  -- uid:gid <that same directory>`, only when the directory left behind is owned by someone else. Everything else runs as
  the openpilot user, and the directory left behind must be a real directory on the same filesystem as its parent.
- One attempt per manager run. When the worker fails or hangs (killed after 20 s) nothing else changes and the
  `loggerd` alert stays, which is the stock behavior when there is no working fallback.
- Limits: the stock alert can show for a moment between `loggerd` dying and its restart; the segment being written to a
  failed drive is lost; files `loggerd` still holds on the old mount stay open until it exits. Unverified on a real
  drive failure; tested on the host with a fake mount table.
- Tests: `test_c3_loggerd_storage_fallback.py` (healthy drive, read-only, vanished device, unmounted drive, restart and
  kill, write check on `loggerd` death, no fallback keeps the alert, the worker's checks and exact root commands, the
  stock alert block in `selfdrived.py`, manager wiring).

## Upstream commits left out on the comma 3
- Platforms: comma 3 only. The comma 3X and comma 4 branches take these commits unchanged.
- Reference behaviour: `bogpilot-tesla` at the sync commit includes `861e4421b6fa` (bridge, pandad, camerad, encoderd
  and loggerd rebuilt for the newer AGNOS used by the comma 3X and comma 4), `4a68a686a3cc` (H7 panda and body
  firmware, `panda/board/obj/version` and `gitversion.h`, and `panda/tests/libpanda/libpanda.so`) and `25049c50aaed`
  (README rewrite with comma 3X and comma 4 UI videos and posters under `docs/media/`).
- Our behaviour: none of the three is taken. The five native processes and `libparams_c.so` stay the AGNOS 18.4
  builds listed in "Rebuilt prebuilts for AGNOS 18.4 userspace", rebuilt from the synced source (pandad is the USB
  build). The comma 3 runs the F4 image from `panda_tici/`, so the H7 prebuilt in `panda/board/obj/` stayed at the
  earlier build (see "H7 panda identity checks retired on the comma 3"; it was rebuilt later for the external second panda), and the F4 image is rebuilt from the synced
  safety source. The README keeps its comma 3 section, and the comma 3X / comma 4 media are not shipped. The
  `libparams_c.so` change in `7771f97` (Adaptive Accel Near Lead default on) is also not taken as a binary: the source
  is ported, the library is rebuilt for AGNOS 18.4.
- Why: the newer-AGNOS natives do not run on AGNOS 18.4 userspace and would replace the USB pandad; the H7 firmware
  is not used by this device; the media show other devices.
- Safety-relevant: yes for the panda firmware (the F4 image must carry the same safety source as upstream:
  `opendbc/safety/modes/tesla_preap.h` from 0669544). Release integrity is checked by the F4 prebuilt guard and the
  firmware evidence gate.
- Tests: `tools/bogpilot/tests/test_c3_divergence_report.py`, `test_panda_tici_prebuilt_guard.py::test_real_tree`.

## Upstream tests: neutral temp dir prefix
- Platforms: comma 3 (tests only).
- Reference behaviour: upstream `34d958e` and `e6bdb78` create their temporary directories in
  `test_phase3_speed_control.py` and `test_params_flash_writes.py` with a prefix that looks like an internal work-item
  id.
- Our behaviour: the prefix is `ram_params_mem_`. Nothing else in the two tests changes (commit `9c6cd2d` on the
  port branch).
- Why: the public-code hygiene rules do not allow identifiers that look like ticket numbers in tracked files.
- Safety-relevant: no.
- Tests: the two files above.

## Upstream sync to e3685be: parts left out on the comma 3
- Platforms: comma 3 only. The comma 3X and comma 4 branches take these changes unchanged.
- Reference behaviour: `bogpilot-tesla` from `25049c50aaed` to `e3685bed1fa6` also (1) rebuilds
  `openpilot/common/libparams_c.so` for the Jetlink keys (`f0657be`, `a31be7c`); (2) rewrites `README.md` for the
  comma 3X and comma 4 with a Jetlink section; (3) renames the second installer in `openpilot/selfdrive/ui/SConscript`
  to `bogpilot-tesla-alpha` (`9525dd2`); (4) in `launch_chffrplus.sh`, flashes AGNOS straight with `agnos.py --swap`
  and reboots when the AGNOS in use has no pyray, with an optional PyQt5 progress screen
  (`openpilot/common/hardware/comma/agnos_progress.py`, `08badf7`, `1718a71`).
- Our behaviour: (1) `libparams_c.so` stays the AGNOS 18.4 build; `openpilot/common/params_keys.h` has the new keys and
  the library is rebuilt for AGNOS 18.4 from it. Until then a read of a new key raises on a device, so this tree is not
  for a device before that rebuild. (2) The README keeps its comma 3 section. (3) The comma 3 installer list is kept.
  (4) The AGNOS update keeps the comma 3 path ("AGNOS updater loop at first boot: retry until it succeeds"): every flash goes
  through the comma 3 checks. The updater wrapper now has the same direct `agnos.py --swap` fallback with
  `agnos_progress.py`, but inside the comma 3 updater loop and through this branch's `agnos.py` (see "AGNOS update screen on
  stock AGNOS 12.8 (updater wrapper)"). This tree's `agnos_progress.py` is the older copy without the panel rotation
  handling, so its screen may be rotated on an earlier AGNOS (display only). The first-boot status screen
  and the Jetlink boot hook from the same file are taken, after the comma 3 device check.
- Why: the newer-AGNOS library does not run on AGNOS 18.4; a direct swap would skip the comma 3 flash checks that pin
  the 12.8 abl and boot.
- Safety-relevant: no change to control. The skipped launch path is flash safety.
- Tests: `tools/bogpilot/tests/test_c3_divergence_report.py`, the comma 3 launch tests (`test_c3_*`).

## AGNOS start point: any booted AGNOS, one recorded swap attempt
- Platforms: comma 3 only.
- Reference behavior: bogpilot-tesla-alpha and bogpilot-rollback update AGNOS from whatever version is running, with no
  start-point check. This branch used to flash only from stock AGNOS 12.8 with the 12.8 abl and boot running, which
  refused comma 3 devices on 12.6 and 9.1.
- Our behavior: `c3_preflight.start_decision` returns "already" for 18.4 with the 12.8 abl and boot running, "flash" for
  any readable `/VERSION` (older or newer than 18.4, including 19.9 and 20.5.1, whatever abl and boot are running), and
  refuses an unreadable version before any write. Before `--set_active`, `agnos.py` records one swap attempt in
  `/data/log/agnos_c3_swap_attempted` (`C3_SWAP_MARKER` in `launch_env.sh`); while it exists every flash and swap is
  refused, and `launch_chffrplus.sh` renames it once the target AGNOS has booted. After a fallback the record stays and
  every try of the updater loop is refused while it exists; the message in the logs names the three ways out (remove
  the record by hand after reading the logs, a factory reset, or flash.comma.ai back to stock), and the hold screen
  shows the one a tester without SSH can take (flash.comma.ai). The device gate, pinned manifest,
  inactive-slot writes, full read-back and checked `--set_active` are unchanged. Only
  `comma tici` passes.
- Why: the target slot gets the complete pinned set, so it does not depend on the old chain; the same pinned set
  has installed from AGNOS 10.1 and booted to the UI on a comma 3X. A comma 3 can run newer AGNOS versions (up
  to 20.5.1), and the same pinned set keeps the widest path for the comma 3 into later openpilot ports, so a newer start is
  downgraded to it instead of refused. The record stops a fallback slot from flashing and swapping on every boot.
- Safety-relevant: flash safety only; no driving code. A comma 3 start other than stock 12.8 is unverified on comma 3 hardware.
  The installer process has installed AGNOS 10.1 and 12.8 over AGNOS 19.9 on a comma 3X; a downgrade over a newer AGNOS
  (abl anti-rollback) is unverified on comma 3 hardware.
- Tests: `openpilot/common/hardware/comma/tests/test_c3_preflight.py` (decision table, record),
  `test_c3_agnos_any_start.py` (earlier and newer starts, fallback holds, other devices refused),
  `test_c3_agnos_flash.py`, `tools/bogpilot/tests/test_c3_launch_swap_marker.py` (record retired or kept).
- Credits: written for this branch; update rule as bogpilot-tesla-alpha, no code copied.

## First-boot Improve Driver Monitoring page removed
- Platforms: comma 3 only. The comma four (mici) onboarding is unchanged.
- Reference behavior: bogpilot-tesla `openpilot/selfdrive/ui/layouts/onboarding.py` shows a training page
  (`openpilot/selfdrive/assets/training/step9.png`) that asks whether to share driver-monitoring camera data; a tap on
  that page writes `RecordFront`.
- Our behavior: the page image is removed and the training guide has one tap area per remaining image (18 pages; the
  gap at step9 is intentional, images load by a numeric sort). Step taps never write `RecordFront`. Finishing real
  first-boot onboarding sets `RecordFront` to No unless `RecordFrontLock` is set. The Settings toggle can still turn
  cabin camera recording on later.
- Why: the first-boot data-sharing question is not asked on this branch; cabin camera recording stays off until it is
  turned on in Settings.
- Safety-relevant: no driving code. Driver monitoring itself is unchanged; only the recording choice moves to Settings.
- Tests: `openpilot/selfdrive/ui/tests/test_onboarding_training_pages.py` (one tap area per image, page gone, step taps
  never write `RecordFront`, `RecordFront` off after onboarding and not forced each boot).
- Credits: written for this branch.

## Stop release after 0.35 s of continuous launch request
- Platforms: comma 3.
- Reference behavior: the base `openpilot/selfdrive/controls/lib/stop_hold.py` sets `STOP_HOLD_S = 0.45`, so a stop in
  force is released only after 0.45 s (9 frames at 20 Hz) of continuous launch request.
- Our behavior: `STOP_HOLD_S = 0.35`, so a stop in force is released after 0.35 s (7 frames at 20 Hz) of continuous
  launch request. The stop hold logic is otherwise unchanged: it only delays the release of an existing stop, cannot
  start a stop, cannot raise any acceleration and has no effect once the car is moving. The planner comment and the
  release note state the new value.
- Why: a shorter wait before launching from a stop, while still filtering the brief false releases caused by lead
  speed noise.
- Safety-relevant: yes (launch timing from a stop). It only shortens the delay before an already requested launch;
  no braking, acceleration limit or panda change.
- Tests: `openpilot/selfdrive/controls/tests/test_stop_hold.py` (0.35 s and 7 frames, release waits for the hold time).
- Credits: written for this branch.

## Pre-AP no-pedal auto-detect on by default
- Platforms: comma 3.
- Reference behavior: the base keeps `PREAP_NOPEDAL_AUTODETECT = False` in `opendbc_repo/opendbc/car/tesla_ap1/preap/detection.py`,
  so a Pre-AP Model S is detected automatically only when a Comma Pedal is on the bus; without a pedal it needs Car Selection.
- Our behavior: `PREAP_NOPEDAL_AUTODETECT = True`. A Pre-AP Model S without a Comma Pedal is detected when the chassis
  signature is present, no Autopilot frames are seen on bus 0 or bus 2, no pedal is present, and the gateway car
  configuration (GTW_carConfig, 0x398) reports no forward radar, the pre-AP brake hardware, no DAS / Autopilot and the
  Model S chassis. A missing gateway configuration, or one that does not match, is not detected, so Car Selection is
  still needed in that case. Fingerprinting waits, up to its 2 s cap, for the 1 Hz 0x398 on a candidate bus. Pedal cars
  are detected as before. The README describes how a Pre-AP car without a pedal is found.
- Why: Pre-AP cars without a Comma Pedal should be recognized without Car Selection.
- Safety-relevant: detection only; the no-pedal drive mode, its safety mode and its checks are unchanged.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_nopedal_detection.py` (default on, gateway config match,
  missing config, AP1 with the camera unplugged, any DAS frame, wrong chassis, switch off restores the old rule,
  fingerprint wait and 2 s cap).
- Credits: BogPilot.

## Panda reset and DFU recovery hold times on the comma 3
- Platforms: comma 3.
- Reference behavior: the base `openpilot/common/hardware/comma/hardware.py` waits 0.01 s between the `STM_RST_N` /
  `STM_BOOT0` transitions in `reset_internal_panda()` and `recover_internal_panda()`. The comma 3 release held reset for
  1 s in `reset_internal_panda()` and used 0.5 s holds in `recover_internal_panda()`.
- Our behavior: on a comma 3 (`get_device_type() == "tici"`) `reset_internal_panda()` holds the panda in reset for 1.0 s,
  and `recover_internal_panda()` holds 0.5 s with reset and BOOT0 asserted and 0.5 s after reset is released before
  BOOT0 is cleared. The pin order is unchanged: reset also drives BOOT0 low first, so a panda left in DFU boots its
  firmware. On any other device type the 0.01 s waits stay.
- Why: with 10 ms holds the USB disconnect and the STM32F413 DFU re-enumeration can race on a comma 3.
- Safety-relevant: no; this only changes how pandad resets or recovers the internal panda.
- Tests: `tools/bogpilot/tests/test_c3_panda_reset_timing.py` (pin order and hold times for reset and recovery, on a
  comma 3 and on other device types; GPIO and sleep are recorded).
- Credits: comma.

## Legacy Tesla CarParams cache check: no-pedal Pre-AP
- Platforms: comma 3.
- Reference behavior: `legacy_tesla_can_platform()` in `opendbc_repo/opendbc/car/car_helpers.py` called
  `detect_preap_candidate(finger)` without the gateway car configuration, so on a Pre-AP Model S without a Comma Pedal
  the live platform was never Pre-AP and the cached CarParams were not reused; every later onroad start ran the full
  VIN and firmware query.
- Our behavior: it passes `car_config(LAST_CAR_CONFIG)` when 0x398 was seen, the same as the full fingerprinting path in
  `get_car()`. A no-pedal Pre-AP Model S whose 0x398 matches is recognised and its cached CarParams are reused. Without
  0x398, or with a gateway configuration that does not match, the result is unchanged and the full query runs.
- Why: saves the full query (about 5 s) on later onroad starts in the same boot.
- Safety-relevant: detection only; the cached platform is reused only when it equals the live one.
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_nopedal_detection.py` (cached boot with 0x398 reuses the
  cache; no 0x398, an AP1 gateway configuration, or DAS frames do not).
- Credits: BogPilot.

## Comment wording
- `openpilot/common/bogpilot_models/__init__.py`: the module docstring now reads "BogPilot driving-model registry and
  selector runtime, written for openpilot 0.11.2." Only the docstring changed; the code is unchanged.
- `launch_env.sh`: the NVMe comment says the mount follows the stock fstab line. Only the comment changed.
- Model X and log upload wording: comments in `opendbc_repo/opendbc/car/tesla_ap1/carcontroller.py`, `opendbc_repo/opendbc/car/tesla_ap1/interface.py`, `opendbc_repo/opendbc/car/tesla_ap1/regen_aware.py`, `openpilot/selfdrive/controls/lib/comfort_regen.py`, `openpilot/selfdrive/controls/lib/csc_platform.py`, `openpilot/selfdrive/controls/radard.py` and text in `docs/bogpilot_c3x.md` and `docs/tesla/DIVERGENCES_ap1_vision_only_lead_gate.md` now say the AP1 Model X has openpilot longitudinal on unless Disable openpilot Longitudinal Control is on, that there are few Model X logs so far and the Model X values stay provisional, and that the AP1 Model S is the most tested car. Only comments and docs text changed; the code is unchanged.

- Development environment wording: docs, comments, docstrings, skip reasons and tool messages in
  `docs/c3x_settings_backup.md`, `docs/c3x_startup_smoke.md`, `docs/port_c3x_s4_raylib.md`, `docs/port_c3x_s8_cluster.md`, `docs/rc_startup_gate.md`, `opendbc_repo/opendbc/safety/tests/test_tesla_ap1_epas_rate_req.py`, `openpilot/common/bogpilot_models/source.py`, `openpilot/selfdrive/selfdrived/tests/test_ap1_stalk_experimental_pending.py`, `openpilot/system/bogpilot/osm/resume.py`, `openpilot/system/bogpilot/osm/tests/test_resume.py`, `openpilot/system/bogpilot/tests/test_drive_tracking_final_save.py`, `openpilot/system/bogpilot/tests/test_preap_hwfail_key_stays_file_backed.py`, `openpilot/system/bogpilot/tests/test_toggle_reset.py`, `openpilot/tools/bogpilot/rc_controls_gate.py`, `openpilot/tools/bogpilot/rc_startup_gate.py`, `openpilot/tools/bogpilot/startup_smoke.py`, `panda/BUILD_IDENTITY.md`, `tools/bogpilot/RC_FIRMWARE_GATE.md`, `tools/bogpilot/rc_recorder_gate.py`, `tools/bogpilot/settings_row_dump.py`
  and in other docs, comments and tests now describe only what the code does, without references to development
  machines, storage locations, build environments or internal patch names. The Device Controls fallback text shown when
  `runtime_hooks` is off reads "This preference is not shown as working until the runtime hooks are in place." Only
  comments, docstrings, docs text and message strings changed; behavior, defaults and safety limits are unchanged.

## BogPilot Log Upload on the comma 3
- Platforms: comma 3.
- Reference behavior: the base has no on-device log upload; drive logs leave the device only by copying them off.
- Our behavior: adds the opt-in BogPilot Log Upload described in `docs/tesla/DIVERGENCES_log_upload.md`. The rows
  `Enable BogPilot Log Upload`, link (invite code), `Upload`, pause / cancel and status are added at the end of
  `Settings > Developer` (`openpilot/selfdrive/ui/layouts/settings/developer.py`). The manager starts
  `bogpilot_log_uploadd` only offroad and only while the toggle is on (off by default). The feature is Python only; no
  native binary, params key, panda, safety or cereal change. The comma 4 card page is not included.
- Why: testers can send drive logs cleaned on the device, without copying files off by hand.
- Safety-relevant: no; the process runs only while the car is off.
- Tests: `openpilot/system/bogpilot/log_upload/tests/`, `openpilot/selfdrive/ui/tests/test_log_upload_panel.py`,
  `openpilot/system/manager/test/test_log_upload_gate.py`.
- Credits: BogPilot.

## Prebuilt device hardware check
- Platforms: comma 3.
- Reference behavior: no automated test checks whether committed native binaries target comma hardware instead of PC mode.
- Our behavior: rebuilds `openpilot/selfdrive/pandad/pandad` for comma hardware (`/data/params`) and adds `openpilot/common/tests/test_prebuilt_device_hardware.py` to verify that committed params binaries target comma hardware (`HardwareComma`, `/data/params`) and no tracked ELF binary contains `HardwarePC`.
- Why: prevents committed device binaries from keeping params under `~/.comma` on the RAM-only tmpfs overlay (fix tmpfs overlay on AGNOS).
- Safety-relevant: no; build artifact verification and params storage path only.
- Tests: `openpilot/common/tests/test_prebuilt_device_hardware.py`.
- Credits: BogPilot.

## Jetlink carState reader shared with modeld
- Platforms: comma 3.
- Reference behavior: Jetlink's in-control check (`jetlink/openpilot/stock.py`, `in_control()`) opens its own SubMaster on
  `carState`, `carControl` and `selfdriveState` inside modeld, so with Jetlink on, modeld holds two `carState` readers.
- Our behavior: modeld hands its SubMaster to `openpilot/jetlink_adapter.py` (`set_modeld_sm()`), and the BogPilot adapter's
  `in_control()` reads `carState` and `carControl` from it and subscribes only to `selfdriveState`. The answer is the same as
  before: in control when any of the three is late or invalid, when openpilot is engaged, or on any failure. Without
  modeld's SubMaster the check answers in control and opens nothing.
- Why: each msgq queue holds 15 readers. While driving, 14 programs read `carState` (loggerd, ui, controlsd, selfdrived,
  paramsd, lagd, locationd, calibrationd, torqued, radard, plannerd, dmonitoringd, modeld, bogpilot_trackd), and Jetlink's
  extra reader made 15, with no room left. `openpilot/system/updated/updated.py` runs only offroad on this branch and does
  not read `carState`. With the change the count is 14 with Jetlink off or on.
- Safety-relevant: no direct control change; it keeps the `carState` readers from being reset by a reader over the limit.
- Tests: `openpilot/selfdrive/test/test_carstate_readers.py`.
- Credits: BogPilot; Jetlink (MIT).

## Mapd v2 GPS fix and accuracy gate
- Platforms: comma 3.
- Reference behavior: MapdOutReader subscribed only to mapdOut, so during a GPS cold start or poor accuracy mapd v2 could snap to nearby streets and emit false low curve or speed-limit targets.
- Our behavior: MapdOutReader subscribes to mapdOut, gpsLocation, and gpsLocationExternal and requires a fresh (<= 3.0 s) usable GPS fix via gps_fix.position_usable (valid fix, finite non-zero coordinates, horizontalAccuracy <= 30 m, keeping the qcomdiag zero-accuracy exception). Unusable or stale GPS immediately clears cached mapdOut. Existing MapdV2 toggle behavior is unchanged.
- Why: prevents false low curve targets and speed limits during GPS cold starts or poor accuracy.
- Safety-relevant: yes; prevents unexpected braking from bogus map curve speeds when GPS has no usable fix.
- Tests: openpilot/system/bogpilot/osm/tests/test_mapd_v2.py, openpilot/selfdrive/controls/tests/test_csc_map_curvature.py.
- Credits: BogPilot.

## Stalk up tap from cruise target and smooth tap-down ramp
- Platforms: comma 3.
- Reference behavior: the first moving stalk UP tap latched travel speed, dropping set speed when slowed behind traffic, and above-set down taps snapped carried positive accel to zero on the first frame.
- Our behavior: the first moving stalk UP tap leaves Speed Limit Control and steps up from the active cruise target speed (+1 light, +5 deep, never below the travel-speed rule) in both AP1 (slc_raise.py) and Pre-AP pedal (cruise.py), while stalk DOWN stays unchanged. Above the set speed, carried positive accel lifts off smoothly at >= ABOVE_SET_LIFTOFF_JERK (1.5 m/s^3) and comfort output slews down instead of snapping to zero.
- Why: matches expected cruise-target resume behavior when following slower traffic and removes the abrupt throttle cut on down taps.
- Safety-relevant: yes; longitudinal set-speed and acceleration shaping within existing cruise/jerk bounds.
- Tests: openpilot/selfdrive/controls/tests/test_stalk_up_exits_slc_from_target_speed.py, openpilot/selfdrive/controls/tests/test_down_tap_accel_cut.py, opendbc_repo/opendbc/car/tesla_ap1/tests/test_ap1_op_long_set_speed.py.
- Credits: BogPilot.

## System and camera reliability updates
- Platforms: comma 3.
- Reference behavior: lock-taking Params writes ran on hardwared's deviceState loop; camerad lacked a poll-stall watchdog and treated ISP IOMMU handle 0 as invalid; cameraview recreated camera clients; calibrationd did not reset on car change or seed warp on the first block; Ratekeeper ran catch-up frames after stalls; qcomgpsd left stale DIAG bytes; selfdrived had excessive-actuation false positives; ControlsReady, FirmwareQueryDone, and OBD multiplexing params were not cleared on offroad transition.
- Our behavior: hardwared offloads lock-taking Params writes to ParamsWriteWorker (bg_reads.py); camerad adds a poll-stall watchdog with rate-limited onroad cycle recovery (stall_watchdog.h) and accepts ISP IOMMU handle 0 (spectra.cc/spectra.h) while preserving comma 3 AR0231 support; UI caches camera clients; calibrationd resets on car change (ignoring mock) and seeds warp on the first block; Ratekeeper resyncs after stalls; qcomgpsd drains leftover DIAG bytes; selfdrived fixes excessive-actuation false positives; params_keys.h clears ControlsReady, FirmwareQueryDone, and OBD multiplexing params on offroad transition. Prebuilt comma 3 binaries rebuilt cleanly for AGNOS 18.4 with -D__COMMA_HARDWARE__ and ION VisionBuf (libparams_c.so SHA-256 98c17ab7de34fbac14be3c82700ee152b942700ed6e1227a6bd39ebf6a4fc56d, pandad SHA-256 7a685ed8395139c009b4bb132285ba42b8b5446f4eef2dd02e4b633a2d037184, camerad SHA-256 d08a6c3bcef76ddf235e499212ae64768d9d13cd92ac38461c9538dce9d59586).
- Why: prevents storage-stall commIssue, camera poll stalls, stale safety-mode params across drives, and other long-drive reliability issues.
- Safety-relevant: yes; improves daemon liveness, camera recovery, calibration reset on car change, and offroad safety-param cleanup.
- Tests: openpilot/system/hardware/tests/test_hardwared_params_stall.py, openpilot/system/camerad/tests/test_stall_watchdog.py, openpilot/selfdrive/locationd/test/test_calibrationd.py, openpilot/common/tests/test_prebuilt_device_hardware.py, openpilot/common/tests/test_prebuilt_params_keys.py.
- Credits: BogPilot; comma.ai (MIT).

## Fresh-install lane change defaults, Jetlink offline alerts, and Vehicle Info BSM row
- Platforms: comma 3.
- Reference behavior: fresh installs used earlier lane-change defaults; Jetlink lacked offline missing model-list alerts, loaded-model fallback, and swapped-buffer reset; Vehicle Info had no Blind Spot Monitoring row.
- Our behavior: fresh installs default MinimumLaneChangeSpeed to 35 mph and LaneChangeTime to 1.5 s via apply_unset_lane_change_defaults (ALC stays off, existing saved settings preserved); Jetlink adds offline alerts, loaded-model fallback, and swapped-buffer reset (openpilot/jetlink_offline.py, jetlink/openpilot/link.py, warp.py, status.py) without adding any carState msgq reader; Vehicle Info shows a read-only Blind Spot Monitoring row.
- Why: aligns comma 3 defaults, Jetlink offline resilience, and Vehicle Info diagnostics.
- Safety-relevant: no direct safety change; ALC remains off by default.
- Tests: openpilot/common/tests/test_lane_change_fresh_defaults.py, openpilot/selfdrive/test/test_jetlink_offline.py, openpilot/selfdrive/ui/tests/test_phase2_vehicle_info.py.
- Credits: BogPilot; Jetlink (MIT).

## AP2 / AP2.5 Model S and X and second-panda support
- Files: `opendbc_repo/opendbc/safety/modes/tesla_ap2_pt.h`, `opendbc_repo/opendbc/safety/modes/tesla.h`, `opendbc_repo/opendbc/car/tesla_ap1/**`, `openpilot/common/params_keys.h`, `openpilot/selfdrive/selfdrived/alerts_offroad.json`, `openpilot/selfdrive/pandad/**`, `panda/**`, `panda_tici/board/obj/**`, and rebuilt params-carrying device binaries (`openpilot/common/libparams_c.so`, `openpilot/selfdrive/pandad/pandad`, `openpilot/system/camerad/camerad`, `openpilot/system/loggerd/bootlog`, `openpilot/system/loggerd/encoderd`, `openpilot/system/loggerd/loggerd`).
- What changed: adds AP2 and AP2.5 Model S and X car port, auto-detection (AP1 by CAN -> Pre-AP by CAN -> AP2, with Car Selection as fallback only), Car Selection UI, AP1 stalk/radar/lead filters, AP1 instrument cluster takeover and lane scaling, regen/decel tuning, powertrain-bus-only independent `DAS_control` counter, AP2 powertrain panda safety mode (`tesla_ap2_pt.h`), STM32F4 black-panda firmware build support in `panda/`, and `Offroad_SecondPandaFirmware`.
- Comma 3 (`tici`) specifics: `openpilot/selfdrive/pandad/` keeps comma 3's USB-only internal `dos` panda gate (`panda_f4.h`, `panda_comms_usb.cc`, `usb_access.py`, `panda_tici/board/obj/panda.bin.signed`, v16 health struct) intact while discovering an optional external second panda (STM32F4 black panda or external H7 panda) on USB in any enumeration order, assigning it buses 4-7 (`bus_offset = 4`), decoding its `panda/board/health.h` health packet into `health_t`, and verifying its signature against `panda/board/obj/panda.bin.signed` (black panda) or `panda/board/obj/panda_h7.bin.signed` (external H7). Second-panda automatic app updates in `pandad.py` stay strictly gated on an existing development (`-DEBUG`) bootloader and ignition off, never touching bootloaders or using DFU.
- Why: brings verified AP2 / AP2.5 lateral, openpilot longitudinal, and Experimental Mode support to comma 3 while preserving comma 3's internal USB F4 panda isolation.
- Safety-relevant: yes (`tesla_ap2_pt.h` powertrain safety mode, strict internal vs external panda identity separation, dev-bootloader-only second-panda app flashing).
- Tests: `test_ap2_platform.py`, `test_ap2_autodetect_dash.py`, `test_ap2_das_counter.py`, `test_ap2_fingerprint.py`, `test_ap2_stalk.py`, `test_tesla_ap2_pt.py`, `test_tesla_ap2_engage_hold.py`, `test_ap2_engage_hold.py`, `test_ap2_parity.py`, `test_pandad_multipanda.py`, `test_pandad_second_panda.py`, `test_black_panda_python.py`, and `tools/bogpilot/tests/test_c3_pandad_*.py`.
- Credits: BogPilot; Tinkla; comma.ai panda (MIT).

## Pre-AP Tinkla Buddy instrument cluster display
- Files: `opendbc_repo/opendbc/car/tesla_ap1/preap/buddy_hud.py`, `opendbc_repo/opendbc/car/tesla_ap1/preap/carcontroller.py`, `opendbc_repo/opendbc/car/tesla_ap1/preap/carstate.py`, `opendbc_repo/opendbc/car/tesla_ap1/interface.py`, `opendbc_repo/opendbc/car/tesla_ap1/safety_flags.py`, `opendbc_repo/opendbc/car/tesla_ap1/values.py`, `opendbc_repo/opendbc/dbc/tesla_preap_buddy.dbc`, `opendbc_repo/opendbc/safety/modes/tesla_preap.h`, `opendbc_repo/opendbc/safety/tests/test_tesla_preap_tinkla_buddy.py`, `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_buddy_hud.py`, `openpilot/selfdrive/car/card.py`, `openpilot/selfdrive/ui/bogpilot/phase2_vehicle.py`, `openpilot/selfdrive/ui/bogpilot/toggle_help.py`, `panda/board/obj/**`, `panda/tests/libpanda/libpanda.so`, and `panda_tici/board/obj/**`.
- What changed: adds the opt-in, default-off Pre-AP Tinkla Buddy instrument cluster display setting (`/data/params_bogpilot/EnableTinklaBuddy`) with a Pre-AP-only Vehicle Settings toggle and help text. When enabled on a Pre-AP Model S, BogPilot sends the Tinkla display frames on chassis bus 0 (`0x399`, `0x389`, `0x659`, `0x239`, `0x309`, `0x3A9`, `0x329`, `0x369`, `0x349`) packed from `tesla_preap_buddy.dbc`. Panda safety (`tesla_preap.h`) allows these frames only when `TESLA_FLAG_PREAP_TINKLA_BUDDY` (8192) is set, requires `controls_allowed` for active states, and enforces that `0x659` steering and pedal bits remain display-only. Rebuilds `panda_tici` internal F4, `panda` H7/body_h7/F4 black panda firmware, and `libpanda.so` cleanly.
- Why: enables optional Autopilot instrument cluster graphics on Pre-AP Model S vehicles equipped with MCU1 and a Tinkla Buddy while keeping default-off and strict display-only panda enforcement.
- Safety-relevant: yes (`TESLA_FLAG_PREAP_TINKLA_BUDDY` gating, `controls_allowed` checks for active states, display-only bit enforcement in `tesla_preap.h`).
- Tests: `opendbc_repo/opendbc/car/tesla_ap1/tests/test_preap_buddy_hud.py`, `opendbc_repo/opendbc/safety/tests/test_tesla_preap_tinkla_buddy.py`.
- Credits: BogPilot; Tinkla (BogGyver/openpilot and BogGyver/panda).

## Documentation aligned with AP2 / AP2.5, second-panda and comma 3 support on this branch
- Files: `README.md`, `docs/bogpilot_c3x.md`, `docs/jetlink.md`, `docs/tesla/DIVERGENCES.md`, `docs/tesla/DIVERGENCES_C3.md`,
  `docs/tesla/DIVERGENCES_C3_camera_ar0231.md`, `docs/tesla/DIVERGENCES_C3_pandad_usb.md`, `docs/tesla/DIVERGENCES_ap1_lead_side_check.md`,
  `docs/tesla/DIVERGENCES_ap1_stopped_lead.md`, `docs/tesla/DIVERGENCES_ap1_vision_only_lead_gate.md`, `docs/tici/AGNOS_C3.md`,
  `docs/tici/BETA_TESTING.md`, `docs/tici/INSTALLER.md`, `docs/tici/ROLLBACK.md`.
- What changed: documentation only. The README names the comma 3 install URLs (`installer.bogpilot.app/bogpilot-tesla-c3` and
  `installer.bogpilot.app/c3`), lists AP2 / AP2.5 Model S and X, the second panda and the Pre-AP Tinkla Buddy display for this
  branch, and says Car Selection is a fallback only. The divergence docs give the AP2 / AP2.5 scope of the lead filters and of
  Conditional Experimental Mode, list the current prebuilt hashes and firmware versions, and record the rebuilt `camerad` with the
  AR0231 sensor, the committed internal panda images and the H7 firmware rebuilt for the external second panda.
  `docs/tici/INSTALLER.md` says installer.bogpilot.app serves this branch. The comma 3 guides say to use flash.comma.ai from your
  web browser. `docs/jetlink.md` includes the comma 3.
- Why: keep the documentation aligned with the code on this branch.
- Safety-relevant: no; text only.
- Tests: `tools/bogpilot/tests/test_c3_divergence_report.py`, `openpilot/common/tests/test_release_notes.py`.
- Credits: BogPilot.
