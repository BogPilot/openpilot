#pragma once

#include <string>

#include "common/params.h"
#include "selfdrive/pandad/panda.h"

#include <vector>

// At most this many pandas are used: the internal panda and one external (powertrain) panda
#define MAX_PANDAS 2

void pandad_main_thread(std::string serial);

class PandaSafety {
public:
  // pandas[0] is the internal panda; pandas[i] gets safety_configs[i]
  PandaSafety(std::vector<Panda *> pandas) : pandas_(pandas) {}
  void configureSafetyMode(bool is_onroad);

private:
  void updateMultiplexingMode();
  std::string fetchCarParams();
  void setSafetyMode(const std::string &params_string);

  bool initialized_ = false;
  bool log_once_ = false;
  bool safety_configured_ = false;
  bool prev_obd_multiplexing_ = false;
  std::vector<Panda *> pandas_;
  Params params_;
};
