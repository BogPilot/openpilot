#pragma once
// Host-test stand-in: struct layout as in comma release-tici third_party/linux/include/media/cam_sensor.h.
#include <cstdint>

struct i2c_random_wr_payload {
  uint32_t reg_addr;
  uint32_t reg_data;
} __attribute__((packed));
