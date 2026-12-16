#ifndef SAFETY_MODES_DEFAULTS_H
#define SAFETY_MODES_DEFAULTS_H

#include <stddef.h>

#include "opendbc/safety/declarations.h"

// *** no output safety mode ***
static safety_config nooutput_init(uint16_t param) {
  SAFETY_UNUSED(param);
  return (safety_config){NULL, 0, NULL, 0, true};  // NOLINT(readability/braces)
}

// no RX checks or TX msgs, so the RX and TX hooks are never called
static const safety_hooks nooutput_hooks = {
  .init = nooutput_init,
};

#endif  // SAFETY_MODES_DEFAULTS_H
