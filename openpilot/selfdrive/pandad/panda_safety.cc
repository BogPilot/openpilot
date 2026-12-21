#include "selfdrive/pandad/pandad.h"
#include "openpilot/cereal/messaging/messaging.h"
#include "common/swaglog.h"

void PandaSafety::configureSafetyMode(bool is_onroad) {
  if (is_onroad && !safety_configured_) {
    updateMultiplexingMode();

    auto car_params = fetchCarParams();
    if (!car_params.empty()) {
      LOGW("got %lu bytes CarParams", car_params.size());
      setSafetyMode(car_params);
      safety_configured_ = true;
    }
  } else if (!is_onroad) {
    initialized_ = false;
    safety_configured_ = false;
    log_once_ = false;
  }
}

void PandaSafety::updateMultiplexingMode() {
  // Initialize to ELM327 without OBD multiplexing for initial fingerprinting
  if (!initialized_) {
    prev_obd_multiplexing_ = false;
    for (Panda *panda : pandas_) {
      panda->set_safety_model(cereal::CarParams::SafetyModel::ELM327, 1U);
    }
    initialized_ = true;
  }

  // Switch between multiplexing modes based on the OBD multiplexing request
  bool obd_multiplexing_requested = params_.getBool("ObdMultiplexingEnabled");
  if (obd_multiplexing_requested != prev_obd_multiplexing_) {
    const uint16_t safety_param = obd_multiplexing_requested ? 0U : 1U;
    for (Panda *panda : pandas_) {
      panda->set_safety_model(cereal::CarParams::SafetyModel::ELM327, safety_param);
    }
    prev_obd_multiplexing_ = obd_multiplexing_requested;
    params_.putBool("ObdMultiplexingChanged", true);
  }
}

std::string PandaSafety::fetchCarParams() {
  if (!params_.getBool("FirmwareQueryDone")) {
    return {};
  }

  if (!log_once_) {
    LOGW("Finished FW query, Waiting for params to set safety model");
    log_once_ = true;
  }

  if (!params_.getBool("ControlsReady")) {
    return {};
  }
  return params_.get("CarParams");
}

void PandaSafety::setSafetyMode(const std::string &params_string) {
  AlignedBuffer aligned_buf;
  capnp::FlatArrayMessageReader cmsg(aligned_buf.align(params_string.data(), params_string.size()));
  cereal::CarParams::Reader car_params = cmsg.getRoot<cereal::CarParams>();

  auto safety_configs = car_params.getSafetyConfigs();
  uint16_t alternative_experience = car_params.getAlternativeExperience();

  if (safety_configs.size() > pandas_.size()) {
    LOGW("CarParams has %u safety configs but %lu panda(s) are in use, the extra configs are not applied",
         safety_configs.size(), pandas_.size());
  }

  // Internal panda first. A panda with no config of its own is never left in a live mode.
  for (size_t i = 0; i < pandas_.size(); i++) {
    if (i < safety_configs.size()) {
      cereal::CarParams::SafetyModel safety_model = safety_configs[i].getSafetyModel();
      uint16_t safety_param = safety_configs[i].getSafetyParam();

      LOGW("setting safety model for panda %lu: %d, param: %d, alternative experience: %d", i, (int)safety_model, safety_param, alternative_experience);
      pandas_[i]->set_alternative_experience(alternative_experience);
      pandas_[i]->set_safety_model(safety_model, safety_param);
    } else {
      LOGW("panda %lu has no safety config, setting NO_OUTPUT", i);
      pandas_[i]->set_safety_model(cereal::CarParams::SafetyModel::NO_OUTPUT);
    }
  }
}
