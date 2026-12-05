// Unit tests for installer_logic.h. Build and run on a PC:
//   c++ -std=c++17 -I.. test_installer_logic.cc -o test_installer_logic && ./test_installer_logic
#include <cstdio>
#include <string>
#include <vector>

#include "installer_logic.h"

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

using namespace installer;

int main() {
  // progress per stage
  CHECK(parse_git_progress("Receiving objects:   0% (1/5303)") == 0);
  CHECK(parse_git_progress("Receiving objects:  11% (627/5303), 23.80 MiB | 11.89 MiB/s") == 10);
  CHECK(parse_git_progress("Receiving objects: 100% (5303/5303), 166.10 MiB | 10.61 MiB/s, done.") == 91);
  CHECK(parse_git_progress("Resolving deltas:  50% (268/537)") == 92);
  CHECK(parse_git_progress("Resolving deltas: 100% (537/537), done.") == 93);
  CHECK(parse_git_progress("Updating files: 100% (5251/5251), done.") == 100);
  CHECK(parse_git_progress("remote: Counting objects:  38% (1883/4953)") == -1);
  CHECK(parse_git_progress("remote: Compressing objects: 100% (4394/4394), done.") == -1);
  CHECK(parse_git_progress("Cloning into '/data/tmppilot'...") == -1);
  CHECK(parse_git_progress("Receiving objects: %") == -1);

  CHECK(scale_progress(0, 10, 95) == 10);
  CHECK(scale_progress(100, 10, 95) == 95);
  CHECK(scale_progress(50, 0, 100) == 50);
  CHECK(scale_progress(150, 0, 95) == 95);

  // '\r' progress updates are split, partial tail is kept
  std::string pending;
  const std::string chunk = "Receiving objects:   1% (54/5303)\rReceiving objects:   2% (107/5303)\rReceiving obj";
  auto segs = split_segments(pending, chunk.data(), chunk.size());
  CHECK(segs.size() == 2);
  CHECK(segs[1] == "Receiving objects:   2% (107/5303)");
  CHECK(pending == "Receiving obj");
  const std::string rest = "ects:   3% (160/5303)\nremote: done.\n";
  segs = split_segments(pending, rest.data(), rest.size());
  CHECK(segs.size() == 2);
  CHECK(segs[0] == "Receiving objects:   3% (160/5303)");
  CHECK(pending.empty());

  CHECK(shell_quote("a b") == "'a b'");
  CHECK(shell_quote("it's") == "'it'\\''s'");

  const std::string clone = fresh_clone_cmd("https://github.com/BogPilot/openpilot.git", "bogpilot-tesla", "/data/tmppilot");
  CHECK(clone.find("--single-branch") != std::string::npos);
  CHECK(clone.find("--depth=1") != std::string::npos);
  CHECK(clone.find("http.lowSpeedLimit=1024") != std::string::npos);
  CHECK(clone.find("http.lowSpeedTime=60") != std::string::npos);
  CHECK(clone.find("-b 'bogpilot-tesla'") != std::string::npos);

  const std::string fetch = cached_fetch_cmd("/data/tmppilot", "bogpilot-tesla");
  CHECK(fetch.find("fetch --progress --depth=1 --no-tags origin '+refs/heads/bogpilot-tesla:refs/remotes/origin/bogpilot-tesla'") != std::string::npos);
  CHECK(fetch.find("http.lowSpeedTime=60") != std::string::npos);

  auto prep = cached_prepare_cmds("/data/openpilot", "/data/tmppilot", "https://github.com/BogPilot/openpilot.git", "bogpilot-tesla");
  CHECK(prep.size() == 3);
  CHECK(prep[2] == "git -C '/data/tmppilot' remote set-branches origin 'bogpilot-tesla'");

  auto fin = finish_cmds("/data/tmppilot", "bogpilot-tesla");
  CHECK(fin[0] == "git -C '/data/tmppilot' checkout -B 'bogpilot-tesla' 'origin/bogpilot-tesla'");

  auto lines = wrap_text("Could not resolve host: github.com\nCheck Wi-Fi", 20);
  CHECK(lines.size() == 3);
  CHECK(lines[0] == "Could not resolve");
  CHECK(lines[2] == "Check Wi-Fi");
  for (const auto &l : wrap_text("averyveryverylongwordwithoutspaces here", 10)) CHECK(l.size() <= 10);

  // comma 3 branch: only the comma 3 is supported, everything else (and an unreadable model) is refused
  CHECK(device_supported("tici"));
  CHECK(!device_supported_with("tizi", false));   // the comma 3 branch behaviour
  CHECK(!device_supported_with("mici", true));
  CHECK(device_supported_with("tici", false) && device_supported_with("tici", true));
  // test branch only: the comma 3X is accepted, and nothing else is widened
  CHECK(TIZI_TEST_BRANCH);
  CHECK(device_supported("tizi"));
  CHECK(!device_supported("TIZI"));
  CHECK(!device_supported("tizi "));
  CHECK(!device_supported("comma tizi"));
  CHECK(!device_supported("mici"));
  CHECK(!device_supported(""));
  CHECK(!device_supported("comma tici"));
  CHECK(!device_supported("TICI"));
  CHECK(!device_supported("tici "));
  CHECK(refusal_text("mici", "bogpilot-tesla-c3").find("for the comma 3 only") != std::string::npos);
  CHECK(refusal_text("", "bogpilot-tesla-c3").find("This device is unknown") != std::string::npos);

  if (failures == 0) std::printf("OK: installer logic tests passed\n");
  return failures == 0 ? 0 : 1;
}
