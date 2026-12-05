#pragma once

// AR0231 sensor class (comma 3 / tici). Declaration from comma openpilot release-tici 551d0884
// system/camerad/sensors/sensor.h (MIT), moved into its own header so sensor.h is untouched; the unused
// ar0231_register_lut member is not carried over. Definition: ar0231.cc.

#include <vector>

#include "system/camerad/sensors/sensor.h"

class AR0231 : public SensorInfo {
public:
  AR0231();
  std::vector<i2c_random_wr_payload> getExposureRegisters(int exposure_time, int new_exp_g, bool dc_gain_enabled) const override;
  float getExposureScore(float desired_ev, int exp_t, int exp_g_idx, float exp_gain, int gain_idx) const override;
  int getSlaveAddress(int port) const override;
};
