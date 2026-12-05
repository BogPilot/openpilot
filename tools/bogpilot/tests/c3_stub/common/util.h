#pragma once
// Host-test stand-in for common/util.h: only what comma/hardware.h uses.
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>

namespace util {

template <typename T>
T map_val(T x, T a1, T a2, T b1, T b2) {
  return b1 + (x - a1) * (b2 - b1) / (a2 - a1);
}

inline std::string read_file(const std::string &fn) {
  std::ifstream f(fn, std::ios::binary);
  std::stringstream ss;
  ss << f.rdbuf();
  return ss.str();
}

inline std::string strip(const std::string &s) { return s; }
inline std::string check_output(const std::string &) { return ""; }

}  // namespace util
