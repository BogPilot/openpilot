#pragma once
// Host-test stand-in for common/util.h: only util::read_file, as panda.cc uses it.
#include <fstream>
#include <sstream>
#include <string>
namespace util {
inline std::string read_file(const std::string &fn) {
  std::ifstream f(fn, std::ios::binary);
  std::stringstream ss;
  ss << f.rdbuf();
  return ss.str();
}
}  // namespace util
