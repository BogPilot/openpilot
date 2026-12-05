// Host test for selfdrive/pandad/panda_f4.h (no capnp, no USB).
//   c3_panda_f4_test sizes
//   c3_panda_f4_test gate <usb_pid> <hw_type_len> <hw_type> <versions_len> [v0 v1 v2]
//   c3_panda_f4_test len <health|can_health|can_data> <n>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "selfdrive/pandad/panda_f4.h"

#define H(f) std::printf("health.%s=%zu\n", #f, offsetof(struct health_t, f))
#define C(f) std::printf("can_health.%s=%zu\n", #f, offsetof(can_health_t, f))

int main(int argc, char **argv) {
  const char *mode = argc > 1 ? argv[1] : "sizes";
  if (!std::strcmp(mode, "gate")) {
    uint8_t v[3] = {0, 0, 0};
    for (int i = 0; i < 3 && 6 + i < argc; i++) v[i] = (uint8_t)std::strtol(argv[6 + i], nullptr, 0);
    F4Refusal r = f4_identity_check((uint16_t)std::strtol(argv[2], nullptr, 0), std::atoi(argv[3]),
                                    (uint8_t)std::strtol(argv[4], nullptr, 0), std::atoi(argv[5]), v);
    std::printf("%d %s\n", (int)r, f4_refusal_name(r));
    return 0;
  }
  if (!std::strcmp(mode, "len")) {
    int n = std::atoi(argv[3]);
    bool ok = !std::strcmp(argv[2], "health") ? f4_health_len_ok(n)
            : !std::strcmp(argv[2], "can_health") ? f4_can_health_len_ok(n)
            : f4_can_data_len_ok((size_t)n);
    std::printf("%d\n", ok ? 1 : 0);
    return 0;
  }
  std::printf("sizeof.health=%zu\nsizeof.can_health=%zu\n", sizeof(struct health_t), sizeof(can_health_t));
  std::printf("HEALTH_PACKET_VERSION=%d\nCAN_PACKET_VERSION=%d\nCAN_HEALTH_PACKET_VERSION=%d\nHW_TYPE_DOS=%u\n",
              HEALTH_PACKET_VERSION, CAN_PACKET_VERSION, CAN_HEALTH_PACKET_VERSION, HW_TYPE_DOS);
  H(uptime_pkt); H(voltage_pkt); H(current_pkt); H(safety_tx_blocked_pkt); H(safety_rx_invalid_pkt);
  H(tx_buffer_overflow_pkt); H(rx_buffer_overflow_pkt); H(faults_pkt); H(ignition_line_pkt); H(ignition_can_pkt);
  H(controls_allowed_pkt); H(car_harness_status_pkt); H(safety_mode_pkt); H(safety_param_pkt); H(fault_status_pkt);
  H(power_save_enabled_pkt); H(heartbeat_lost_pkt); H(alternative_experience_pkt); H(interrupt_load_pkt); H(fan_power);
  H(safety_rx_checks_invalid_pkt); H(spi_error_count_pkt); H(fan_stall_count); H(sbu1_voltage_mV); H(sbu2_voltage_mV);
  H(som_reset_triggered);
  C(bus_off); C(bus_off_cnt); C(error_warning); C(error_passive); C(last_error); C(last_stored_error); C(last_data_error);
  C(last_data_stored_error); C(receive_error_cnt); C(transmit_error_cnt); C(total_error_cnt); C(total_tx_lost_cnt);
  C(total_rx_lost_cnt); C(total_tx_cnt); C(total_rx_cnt); C(total_fwd_cnt); C(total_tx_checksum_error_cnt); C(can_speed);
  C(can_data_speed); C(canfd_enabled); C(brs_enabled); C(canfd_non_iso); C(irq0_call_rate); C(irq1_call_rate);
  C(irq2_call_rate); C(can_core_reset_cnt);
  return 0;
}
