#pragma once

#include <cassert>
#include <fstream>
#include <map>
#include <string>
#include <algorithm>  // for std::clamp

#include "common/util.h"
#include "common/hardware/base.h"
#include "common/hardware/comma/device_id.h"

class HardwareComma : public HardwareNone {
public:
  // "tici" on a comma 3, "" on anything else (the stock substr() threw on a short or missing model file)
  static std::string get_name() {
    static const std::string name = c3::name_from_model(util::read_file(c3::MODEL_PATH));
    return name;
  }

  // This branch runs only on a comma 3, and on the test branch a comma 3X: any other model aborts here (release-tici
  // hardware.h get_device_type() also lists tizi and mici; mici is dropped on purpose, tizi only comes back with
  // C3_TIZI_TEST_BRANCH, see device_id.h and docs/tesla/DIVERGENCES_C3.md).
  static cereal::InitData::DeviceType get_device_type() {
    static const std::map<std::string, cereal::InitData::DeviceType> device_map = {
      {"tici", cereal::InitData::DeviceType::TICI},
#if C3_TIZI_TEST_BRANCH
      // test branch only (bp-dual-test): the comma 3X; get_name() only returns "tizi" when this flag is on
      {"tizi", cereal::InitData::DeviceType::TIZI},
#endif
    };
    static const cereal::InitData::DeviceType type = []() {
      const auto it = device_map.find(get_name());
      if (it == device_map.end()) {
        c3::refuse_and_abort(util::read_file(c3::MODEL_PATH));
      }
      return it->second;
    }();
    return type;
  }

  static std::string get_serial() {
    static std::string serial("");
    if (serial.empty()) {
      std::ifstream stream("/proc/cmdline");
      std::string cmdline;
      std::getline(stream, cmdline);

      auto start = cmdline.find("serialno=");
      if (start == std::string::npos) {
        serial = "cccccc";
      } else {
        auto end = cmdline.find(" ", start + 9);
        serial = cmdline.substr(start + 9, end - start - 9);
      }
    }
    return serial;
  }

  static void set_ir_power(int percent) {
    auto device = get_device_type();
    // the comma 3 has no IR LEDs (release-tici hardware.h set_ir_power() returns for tici too)
    if (device == cereal::InitData::DeviceType::TICI) {
      return;
    }

    int value = util::map_val(std::clamp(percent, 0, 100), 0, 100, 0, 300);
    std::ofstream("/sys/class/leds/led:switch_2/brightness") << 0 << "\n";
    std::ofstream("/sys/class/leds/led:torch_2/brightness") << value << "\n";
    std::ofstream("/sys/class/leds/led:switch_2/brightness") << value << "\n";
  }

  static std::map<std::string, std::string> get_init_logs(bool route_log = false) {
    std::map<std::string, std::string> ret = {
      {"/BUILD", util::read_file("/BUILD")},
      {"lsblk", util::check_output("lsblk -o NAME,SIZE,STATE,VENDOR,MODEL,REV,SERIAL")},
      {"SOM ID", util::read_file("/sys/devices/platform/vendor/vendor:gpio-som-id/som_id")},
    };

    std::string bs = util::check_output("abctl --boot_slot");
    ret["boot slot"] = bs.substr(0, bs.find_first_of("\n"));

    std::string temp = util::read_file("/dev/disk/by-partlabel/ssd");
    temp.erase(temp.find_last_not_of(std::string("\0\r\n", 3))+1);
    ret["boot temp"] = temp;

    // TODO: these are too slow to do on route log inits. need to do it async?
    if (!route_log) {
      for (std::string part : {"xbl", "abl", "aop", "devcfg", "xbl_config"}) {
        for (std::string slot : {"a", "b"}) {
          std::string partition = part + "_" + slot;
          std::string hash = util::check_output("sha256sum /dev/disk/by-partlabel/" + partition);
          ret[partition] = hash.substr(0, hash.find_first_of(" "));
        }
      }
    }

    return ret;
  }
};
