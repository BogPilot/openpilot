#pragma once

// comma 3 (tici) internal panda: STM32F413 (F4), USB only, firmware built from comma release-tici's panda.
//
// The version numbers and the two packed structs below are comma release-tici 551d0884 panda/board/health.h (MIT),
// byte for byte; the firmware this branch ships uses the same header. The board type value is release-tici
// panda/board/boards/board_declarations.h; the F4 board list is release-tici panda/python/__init__.py (F4_DEVICES).
// USB ids, endpoints and the 0xdd reply order are release-tici selfdrive/pandad/panda_comms.cc and
// panda/board/main_comms.h. See docs/tesla/DIVERGENCES_C3_pandad_usb.md.
//
// pandad accepts exactly one device: the application firmware (USB PID 0xddcc) on an F4 board of type dos (6)
// that reports versions [16, 4, 5]. Everything else is refused before any safety mode or CAN is sent.

#include <cstddef>
#include <cstdint>

#define HEALTH_PACKET_VERSION 16
struct __attribute__((packed)) health_t {
  uint32_t uptime_pkt;
  uint32_t voltage_pkt;
  uint32_t current_pkt;
  uint32_t safety_tx_blocked_pkt;
  uint32_t safety_rx_invalid_pkt;
  uint32_t tx_buffer_overflow_pkt;
  uint32_t rx_buffer_overflow_pkt;
  uint32_t faults_pkt;
  uint8_t ignition_line_pkt;
  uint8_t ignition_can_pkt;
  uint8_t controls_allowed_pkt;
  uint8_t car_harness_status_pkt;
  uint8_t safety_mode_pkt;
  uint16_t safety_param_pkt;
  uint8_t fault_status_pkt;
  uint8_t power_save_enabled_pkt;
  uint8_t heartbeat_lost_pkt;
  uint16_t alternative_experience_pkt;
  float interrupt_load_pkt;
  uint8_t fan_power;
  uint8_t safety_rx_checks_invalid_pkt;
  uint16_t spi_error_count_pkt;
  uint8_t fan_stall_count;
  uint16_t sbu1_voltage_mV;
  uint16_t sbu2_voltage_mV;
  uint8_t som_reset_triggered;
};

#define CAN_HEALTH_PACKET_VERSION 5
typedef struct __attribute__((packed)) {
  uint8_t bus_off;
  uint32_t bus_off_cnt;
  uint8_t error_warning;
  uint8_t error_passive;
  uint8_t last_error; // real time LEC value
  uint8_t last_stored_error; // last LEC positive error code stored
  uint8_t last_data_error; // DLEC (for CANFD only)
  uint8_t last_data_stored_error; // last DLEC positive error code stored (for CANFD only)
  uint8_t receive_error_cnt; // Actual state of the receive error counter, values between 0 and 127. FDCAN_ECR.REC
  uint8_t transmit_error_cnt; // Actual state of the transmit error counter, values between 0 and 255. FDCAN_ECR.TEC
  uint32_t total_error_cnt; // How many times any error interrupt was invoked
  uint32_t total_tx_lost_cnt; // Tx event FIFO element lost
  uint32_t total_rx_lost_cnt; // Rx FIFO 0 message lost due to FIFO full condition
  uint32_t total_tx_cnt;
  uint32_t total_rx_cnt;
  uint32_t total_fwd_cnt; // Messages forwarded from one bus to another
  uint32_t total_tx_checksum_error_cnt;
  uint16_t can_speed;
  uint16_t can_data_speed;
  uint8_t canfd_enabled;
  uint8_t brs_enabled;
  uint8_t canfd_non_iso;
  uint32_t irq0_call_rate;
  uint32_t irq1_call_rate;
  uint32_t irq2_call_rate;
  uint32_t can_core_reset_cnt;
} can_health_t;


#define CAN_PACKET_VERSION 4

#define HW_TYPE_UNKNOWN 0U
#define HW_TYPE_DOS 6U

#define PANDA_USB_VID 0x3801U
#define PANDA_USB_PID_APP 0xddccU
#define PANDA_USB_PID_BOOTSTUB 0xddeeU

#define HEALTH_PACKET_SIZE 58U      // sizeof(struct health_t), whole 0xd2 reply
#define CAN_HEALTH_PACKET_SIZE 64U  // sizeof(can_health_t), whole 0xc2 reply
#define F4_VERSIONS_SIZE 3U         // 0xdd reply: health, CAN packet, CAN health versions
#define F4_CAN_DATA_LEN_MAX 8U      // classic CAN only

static_assert(sizeof(struct health_t) == HEALTH_PACKET_SIZE, "health_t must match the v16 firmware struct");
static_assert(sizeof(can_health_t) == CAN_HEALTH_PACKET_SIZE, "can_health_t must match the v5 firmware struct");

enum class F4Refusal : uint8_t {
  NONE = 0,
  NOT_APPLICATION,      // USB PID is not the application firmware (bootstub or anything else)
  HW_TYPE_UNREADABLE,   // 0xc1 did not return exactly one byte
  NOT_F4,               // board type is not an F4 board
  HW_TYPE,              // F4, but not dos (the comma 3 internal panda)
  VERSIONS_UNREADABLE,  // 0xdd did not return exactly three bytes
  VERSIONS,             // versions are not [16, 4, 5]
};

// F4 boards in release-tici panda/python/__init__.py F4_DEVICES: white 1, black 3, dos 6.
inline bool f4_board(uint8_t hw_type) {
  return hw_type == 1U || hw_type == 3U || hw_type == HW_TYPE_DOS;
}

// Fail closed: NONE only when every check passes, checked in this order.
inline F4Refusal f4_identity_check(uint16_t usb_pid, int hw_type_len, uint8_t hw_type, int versions_len, const uint8_t *versions) {
  if (usb_pid != PANDA_USB_PID_APP) return F4Refusal::NOT_APPLICATION;
  if (hw_type_len != 1) return F4Refusal::HW_TYPE_UNREADABLE;
  if (!f4_board(hw_type)) return F4Refusal::NOT_F4;
  if (hw_type != HW_TYPE_DOS) return F4Refusal::HW_TYPE;
  if (versions_len != (int)F4_VERSIONS_SIZE || versions == nullptr) return F4Refusal::VERSIONS_UNREADABLE;
  if (versions[0] != HEALTH_PACKET_VERSION || versions[1] != CAN_PACKET_VERSION || versions[2] != CAN_HEALTH_PACKET_VERSION) {
    return F4Refusal::VERSIONS;
  }
  return F4Refusal::NONE;
}

inline const char *f4_refusal_name(F4Refusal r) {
  switch (r) {
    case F4Refusal::NONE: return "none";
    case F4Refusal::NOT_APPLICATION: return "not application firmware";
    case F4Refusal::HW_TYPE_UNREADABLE: return "hw type unreadable";
    case F4Refusal::NOT_F4: return "not an F4 panda";
    case F4Refusal::HW_TYPE: return "F4 panda is not the comma 3 internal panda";
    case F4Refusal::VERSIONS_UNREADABLE: return "versions unreadable";
    case F4Refusal::VERSIONS: return "packet versions mismatch";
  }
  return "unknown";
}

// Exact reply lengths; any other length is refused.
inline bool f4_health_len_ok(int len) { return len == (int)HEALTH_PACKET_SIZE; }
inline bool f4_can_health_len_ok(int len) { return len == (int)CAN_HEALTH_PACKET_SIZE; }
inline bool f4_can_data_len_ok(size_t len) { return len <= F4_CAN_DATA_LEN_MAX; }

// External second panda (AP2 / AP2.5 powertrain bus): black panda (STM32F4, hw_type 3) or external H7 panda
// (red panda 7, red panda v2 8, tres 9, cuatro 10), running firmware built from panda/ (health.h v2 packed struct).
#define HW_TYPE_BLACK 3U
#define HW_TYPE_RED_PANDA 7U
#define HW_TYPE_RED_PANDA_V2 8U
#define HW_TYPE_TRES 9U
#define HW_TYPE_CUATRO 10U

#define EXT_HEALTH_FLAG_IGNITION_LINE            (1U << 0)
#define EXT_HEALTH_FLAG_IGNITION_CAN             (1U << 1)
#define EXT_HEALTH_FLAG_CONTROLS_ALLOWED         (1U << 2)
#define EXT_HEALTH_FLAG_POWER_SAVE_ENABLED       (1U << 3)
#define EXT_HEALTH_FLAG_HEARTBEAT_LOST           (1U << 4)
#define EXT_HEALTH_FLAG_SAFETY_RX_CHECKS_INVALID (1U << 5)
#define EXT_HEALTH_FLAG_SOM_RESET_TRIGGERED      (1U << 6)

struct __attribute__((packed)) external_health_t {
  uint32_t uptime_pkt;
  uint16_t voltage_pkt;
  uint16_t current_pkt;
  uint32_t safety_tx_blocked_pkt;
  uint32_t safety_rx_invalid_pkt;
  uint32_t tx_buffer_overflow_pkt;
  uint32_t rx_buffer_overflow_pkt;
  uint32_t faults_pkt;
  uint16_t flags_pkt;
  uint8_t car_harness_status_pkt;
  uint8_t safety_mode_pkt;
  uint16_t safety_param_pkt;
  uint8_t fault_status_pkt;
  uint16_t alternative_experience_pkt;
  uint8_t interrupt_load_pkt;
  uint8_t fan_power;
  uint16_t spi_error_count_pkt;
  uint16_t sbu1_voltage_mV;
  uint16_t sbu2_voltage_mV;
  uint16_t sound_output_level_pkt;
  uint8_t temperature_pkt;
};

#define EXTERNAL_HEALTH_PACKET_SIZE 48U
static_assert(sizeof(struct external_health_t) == EXTERNAL_HEALTH_PACKET_SIZE, "external_health_t must match panda/board/health.h");

inline bool is_supported_external_panda(uint8_t hw_type) {
  return hw_type == HW_TYPE_BLACK || hw_type == HW_TYPE_RED_PANDA || hw_type == HW_TYPE_RED_PANDA_V2 ||
         hw_type == HW_TYPE_TRES || hw_type == HW_TYPE_CUATRO;
}

inline F4Refusal external_identity_check(uint16_t usb_pid, int hw_type_len, uint8_t hw_type) {
  if (usb_pid != PANDA_USB_PID_APP) return F4Refusal::NOT_APPLICATION;
  if (hw_type_len != 1) return F4Refusal::HW_TYPE_UNREADABLE;
  if (!is_supported_external_panda(hw_type)) return F4Refusal::HW_TYPE;
  return F4Refusal::NONE;
}

inline health_t external_health_to_v16(const external_health_t &ext) {
  health_t h = {};
  h.uptime_pkt = ext.uptime_pkt;
  h.voltage_pkt = ext.voltage_pkt;
  h.current_pkt = ext.current_pkt;
  h.safety_tx_blocked_pkt = ext.safety_tx_blocked_pkt;
  h.safety_rx_invalid_pkt = ext.safety_rx_invalid_pkt;
  h.tx_buffer_overflow_pkt = ext.tx_buffer_overflow_pkt;
  h.rx_buffer_overflow_pkt = ext.rx_buffer_overflow_pkt;
  h.faults_pkt = ext.faults_pkt;
  h.ignition_line_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_IGNITION_LINE) ? 1U : 0U;
  h.ignition_can_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_IGNITION_CAN) ? 1U : 0U;
  h.controls_allowed_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_CONTROLS_ALLOWED) ? 1U : 0U;
  h.car_harness_status_pkt = ext.car_harness_status_pkt;
  h.safety_mode_pkt = ext.safety_mode_pkt;
  h.safety_param_pkt = ext.safety_param_pkt;
  h.fault_status_pkt = ext.fault_status_pkt;
  h.power_save_enabled_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_POWER_SAVE_ENABLED) ? 1U : 0U;
  h.heartbeat_lost_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_HEARTBEAT_LOST) ? 1U : 0U;
  h.alternative_experience_pkt = ext.alternative_experience_pkt;
  h.interrupt_load_pkt = ext.interrupt_load_pkt / 255.0f;
  h.fan_power = ext.fan_power;
  h.safety_rx_checks_invalid_pkt = (ext.flags_pkt & EXT_HEALTH_FLAG_SAFETY_RX_CHECKS_INVALID) ? 1U : 0U;
  h.spi_error_count_pkt = ext.spi_error_count_pkt;
  h.sbu1_voltage_mV = ext.sbu1_voltage_mV;
  h.sbu2_voltage_mV = ext.sbu2_voltage_mV;
  h.som_reset_triggered = (ext.flags_pkt & EXT_HEALTH_FLAG_SOM_RESET_TRIGGERED) ? 1U : 0U;
  return h;
}
