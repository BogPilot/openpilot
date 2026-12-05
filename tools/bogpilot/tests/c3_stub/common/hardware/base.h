#pragma once
// Host-test stand-in for common/hardware/base.h (the real one needs generated capnp headers).
#include <map>
#include <string>

namespace cereal {
namespace InitData {
enum class DeviceType { UNKNOWN, TICI, TIZI, MICI };
}  // namespace InitData
}  // namespace cereal

class HardwareNone {
public:
  static std::string get_name() { return ""; }
  static cereal::InitData::DeviceType get_device_type() { return cereal::InitData::DeviceType::UNKNOWN; }
  static std::string get_serial() { return "cccccc"; }
  static std::map<std::string, std::string> get_init_logs(bool = false) { return {}; }
  static void set_ir_power(int) {}
  static bool PC() { return false; }
};
