#pragma once

#include "opendbc/safety/declarations.h"

// GCOV_EXCL_START
// Unreachable by design (doesn't define any rx msgs)
void default_rx_hook(const CANPacket_t *msg) {
  SAFETY_UNUSED(msg);
}
// GCOV_EXCL_STOP

// *** no output safety mode ***
static safety_config nooutput_init(uint16_t param) {
  SAFETY_UNUSED(param);
  return (safety_config){NULL, 0, NULL, 0, true};  // NOLINT(readability/braces)
}

// GCOV_EXCL_START
// Unreachable by design (doesn't define any tx msgs)
static bool nooutput_tx_hook(const CANPacket_t *msg) {
  SAFETY_UNUSED(msg);
  return false;
}
// GCOV_EXCL_STOP

const safety_hooks nooutput_hooks = {
  .init = nooutput_init,
  .rx = default_rx_hook,
  .tx = nooutput_tx_hook,
};
