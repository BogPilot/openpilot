#pragma once

// Positive comma 3 (tici) identification, C++ twin of device_id.py and c3_require_tici() in launch_env.sh.
// The only identity source is the devicetree model string, which must be exactly "comma tici" once
// trailing NULs and whitespace are stripped (same file as release-tici system/hardware/tici/hardware.h).
// No fallback: anything else is refused. Pure and dependency free so a host test can compile it alone.

#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <string>

namespace c3 {

inline constexpr const char *MODEL_PATH = "/sys/firmware/devicetree/base/model";
inline constexpr const char *TICI_MODEL = "comma tici";
inline constexpr const char *TICI_NAME = "tici";
inline constexpr size_t MAX_MODEL_BYTES = 256;  // a devicetree model string is short; more is not a model file

inline std::string normalize_model(const std::string &raw) {
  static const std::string ws("\0 \t\n\r\v\f", 7);
  const size_t start = raw.find_first_not_of(ws);
  if (start == std::string::npos) return "";
  return raw.substr(start, raw.find_last_not_of(ws) - start + 1);
}

// exact compare: no prefix, substring or case folding
inline bool is_tici_model(const std::string &raw) {
  return raw.size() <= MAX_MODEL_BYTES && normalize_model(raw) == TICI_MODEL;
}

// "tici" for a comma 3, "" for everything else (including an empty or missing model file)
inline std::string name_from_model(const std::string &raw) {
  return is_tici_model(raw) ? TICI_NAME : "";
}

// explicit abort, not an assert, so it still fires in an NDEBUG build
[[noreturn]] inline void refuse_and_abort(const std::string &raw) {
  std::fprintf(stderr, "unsupported hardware: model '%s'; this build runs only on a comma 3 (%s)\n",
               normalize_model(raw).substr(0, 64).c_str(), TICI_MODEL);
  std::abort();
}

}  // namespace c3
