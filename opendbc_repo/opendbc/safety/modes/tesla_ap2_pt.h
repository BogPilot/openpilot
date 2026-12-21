#pragma once
// BogPilot AP2 / AP2.5 Model S and X: powertrain (second) panda. Selected when
// TESLA_FLAG_AP1 and TESLA_FLAG_AP2_POWERTRAIN are both set on SAFETY_TESLA.
// This panda sits on the powertrain bus (host bus 4, panda bus 0) and the
// Autopilot-side powertrain bus (host bus 6, panda bus 2). The only frame it
// may send is DAS_control 0x2bf on its bus 0, under the same accel limits and
// AEB rule as AP1 chassis DAS_control. Steering and every other frame are
// blocked here: they belong to the chassis panda.

// 512: the first bit no other tesla mode uses (256 is the Pre-AP radar emulation bit).
#define TESLA_FLAG_AP2_POWERTRAIN 512U

// safety_setup.tesla_ap2_pt and safety_setup.tesla_ap2_pt_longitudinal: in the safety copies (SafetySetup, declarations.h)
// safety.tesla_ap2_pt_stock_aeb, safety.tesla_ap2_pt_last_long_tx_ts, safety.tesla_ap2_pt_long_tx_seen: in the safety copies (SafetyState, declarations.h)

static void tesla_ap2_pt_rx_hook(const CANPacket_t *msg) {
  if (msg->bus == 0U) {
    // DI_torque2 (0x116): vehicle speed, same layout as chassis 0x118
    if (msg->addr == 0x116U) {
      float speed = (((((msg->data[3] & 0x0FU) << 8) | (msg->data[2])) * 0.05) - 25) * 0.447;
      safety.vehicle_moving = (speed > 0.1) || (speed < -0.1);
      UPDATE_VEHICLE_SPEED(speed);
    }

    // DI_torque1 (0x106): gas pressed
    if (msg->addr == 0x106U) {
      safety.gas_pressed = (msg->data[6] != 0U);
    }

    // BrakeMessage (0x1f8)
    if (msg->addr == 0x1f8U) {
      safety.brake_pressed = (((msg->data[0] & 0x0CU) >> 2) != 1U);
    }

    // DI_state (0x256): cruise
    if (msg->addr == 0x256U) {
      int cruise_state = (msg->data[1] >> 4);

      safety.acc_main_on = (cruise_state == 1) ||  // STANDBY
                    (cruise_state == 2) ||  // ENABLED
                    (cruise_state == 3) ||  // STANDSTILL
                    (cruise_state == 4) ||  // OVERRIDE
                    (cruise_state == 6) ||  // PRE_FAULT
                    (cruise_state == 7);    // PRE_CANCEL

      bool cruise_engaged = (cruise_state == 2) ||
                            (cruise_state == 3) ||
                            (cruise_state == 4) ||
                            (cruise_state == 6) ||
                            (cruise_state == 7);
      pcm_cruise_check(cruise_engaged);
    }
  }

  // Stock AEB from DAS_control on the Autopilot side
  if (msg_matches(msg, 0x2bfU, 2U)) {
    safety.tesla_ap2_pt_stock_aeb = ((msg->data[2] & 0x03U) == 1U);
  }
}

static bool tesla_ap2_pt_tx_hook(const CANPacket_t *msg) {
  bool tx = true;
  bool violation = false;

  if (msg->addr == 0x2bfU) {
    if (safety_setup.tesla_ap2_pt_longitudinal) {
      int aeb_event = msg->data[2] & 0x03U;
      if (aeb_event != 0) {
        violation = true;
      }
      if (safety.tesla_ap2_pt_stock_aeb) {
        violation = true;
      }

      int raw_accel_max = ((msg->data[6] & 0x1FU) << 4) | (msg->data[5] >> 4);
      int raw_accel_min = ((msg->data[5] & 0x0FU) << 5) | (msg->data[4] >> 3);
      // As on the AP1 chassis frame: both accel limits negative could make the car reverse after it comes to a standstill.
      if ((raw_accel_max < TESLA_AP1_LONG_LIMITS.inactive_accel) && (raw_accel_min < TESLA_AP1_LONG_LIMITS.inactive_accel)) {
        violation = true;
      }
      violation |= longitudinal_accel_checks(raw_accel_max, TESLA_AP1_LONG_LIMITS);
      violation |= longitudinal_accel_checks(raw_accel_min, TESLA_AP1_LONG_LIMITS);
    } else {
      violation = true;
    }
  }

  if (violation) {
    tx = false;
  }

  if (tx && (msg->addr == 0x2bfU)) {
    safety.tesla_ap2_pt_last_long_tx_ts = microsecond_timer_get();
    safety.tesla_ap2_pt_long_tx_seen = true;
  }

  return tx;
}

static bool tesla_ap2_pt_fwd_hook(int bus_num, int addr) {
  const uint32_t TESLA_AP2_PT_LONG_SUBSTITUTE_TIMEOUT_US = 50000U;  // 50 ms
  bool block_msg = false;

  // Drop the stock DAS_control only while openpilot is sending its own.
  if ((bus_num == 2) && (addr == 0x2bf) && safety_setup.tesla_ap2_pt_longitudinal && !safety.tesla_ap2_pt_stock_aeb) {
    block_msg = tesla_ap1_op_recently_sent(safety.tesla_ap2_pt_last_long_tx_ts, safety.tesla_ap2_pt_long_tx_seen,
                                           TESLA_AP2_PT_LONG_SUBSTITUTE_TIMEOUT_US);
  }

  return block_msg;
}

static safety_config tesla_ap2_pt_init_config(uint16_t param) {
  safety_setup.tesla_ap2_pt_longitudinal = GET_FLAG(param, 1U);  // TeslaSafetyFlags.LONG_CONTROL

  safety.tesla_ap2_pt_stock_aeb = false;
  safety.tesla_ap2_pt_long_tx_seen = false;
  safety.tesla_ap2_pt_last_long_tx_ts = 0;

  static const CanMsg TESLA_AP2_PT_TX_MSGS[] = {
    {0x2bf, 0, 8, .check_relay = true, .disable_static_blocking = true},  // DAS_control
  };

  static const RxCheck tesla_ap2_pt_rx_checks[] = {
    {.msg = {{0x2bf, 2, 8, 25U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},  // DAS_control
    {.msg = {{0x106, 0, 8, 100U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}}, // DI_torque1
    {.msg = {{0x116, 0, 6, 100U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}}, // DI_torque2
    {.msg = {{0x1f8, 0, 8, 50U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},  // BrakeMessage
    {.msg = {{0x256, 0, 8, 10U, .ignore_checksum = true, .ignore_counter = true, .ignore_quality_flag = true}, { 0 }, { 0 }}},  // DI_state
  };

  return BUILD_SAFETY_CFG(tesla_ap2_pt_rx_checks, TESLA_AP2_PT_TX_MSGS);
}
