// Host test for the C++ comma 3 identity gate. Build and run by test_c3_device_id_cpp.py.
//   c3_device_id_test matrix       model string matrix through c3::is_tici_model
//   c3_device_id_test hardware     HardwareComma::get_name()/get_device_type() on a host with no devicetree
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "common/hardware/comma/hardware.h"

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

static std::string S(const char *p, size_t n) { return std::string(p, n); }

static int matrix() {
  const std::vector<std::string> accepted = {
    S("comma tici\0", 11), "comma tici", "comma tici\n", S("comma tici\0\0\0", 13), S("  comma tici \0", 14),
  };
  std::vector<std::pair<std::string, std::string>> refused = {
    {"tizi", S("comma tizi\0", 11)}, {"mici", S("comma mici\0", 11)}, {"empty", ""}, {"nul only", S("\0", 1)},
    {"comma only", S("comma\0", 6)}, {"no prefix", S("tici\0", 5)}, {"tici2", S("comma tici2\0", 12)},
    {"tici-x", S("comma tici-x\0", 13)}, {"double space", S("comma  tici\0", 12)}, {"case", S("Comma Tici\0", 11)},
    {"embedded nul", S("comma\0tici\0", 11)}, {"pc", S("Dell Inc. OptiPlex\0", 19)}, {"unknown", S("unknown device\0", 15)},
    {"leading garbage", S("xcomma tici\0", 12)}, {"inside longer", S("a comma tici b\0", 15)},
    {"oversized", "comma tici" + std::string(300, '\0')},
  };
  for (const auto &a : accepted) {
    CHECK(c3::is_tici_model(a));
    CHECK(c3::name_from_model(a) == "tici");
  }
  for (const auto &r : refused) {
    if (c3::is_tici_model(r.second)) std::printf("accepted but must refuse: %s\n", r.first.c_str());
    CHECK(!c3::is_tici_model(r.second));
    CHECK(c3::name_from_model(r.second).empty());
  }
  CHECK(std::strcmp(c3::MODEL_PATH, "/sys/firmware/devicetree/base/model") == 0);
  std::printf(failures ? "matrix FAILED\n" : "matrix ok\n");
  return failures ? 1 : 0;
}

static int hardware() {
  // no /sys/firmware/devicetree on the host: the name is empty and the device type aborts
  CHECK(HardwareComma::get_name().empty());
  std::printf("name empty\n");
  std::fflush(stdout);
  HardwareComma::get_device_type();  // must abort
  std::printf("NOT REFUSED\n");
  return 3;
}

int main(int argc, char **argv) {
  if (argc > 1 && !std::strcmp(argv[1], "matrix")) return matrix();
  if (argc > 1 && !std::strcmp(argv[1], "hardware")) return hardware();
  return 2;
}
