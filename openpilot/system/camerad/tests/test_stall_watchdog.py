import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


CPP_HARNESS = r"""
#include <cassert>
#include <fstream>
#include <string>

#include "openpilot/system/camerad/cameras/stall_watchdog.h"

int main(int argc, char **argv) {
  assert(argc == 2);
  const std::string state_path = argv[1];

  // PollStallWatchdog: triggers on 3rd consecutive timeout and resets on any event
  PollStallWatchdog wd;
  assert(!wd.on_timeout());
  assert(wd.timeouts() == 1);
  assert(!wd.on_timeout());
  assert(wd.timeouts() == 2);
  wd.on_event();
  assert(wd.timeouts() == 0);
  assert(!wd.on_timeout());
  assert(!wd.on_timeout());
  assert(wd.on_timeout());
  assert(wd.timeouts() == 3);

  // WatchdogRetryLimiter: allows 3 retries in a 120s window, denies 4th, then allows after expiry
  assert(WatchdogRetryLimiter::record_and_allow(100, state_path));
  assert(WatchdogRetryLimiter::record_and_allow(110, state_path));
  assert(WatchdogRetryLimiter::record_and_allow(120, state_path));
  assert(!WatchdogRetryLimiter::record_and_allow(130, state_path));
  // 100 expires at 220 (220 - 100 == 120, not < 120)
  assert(WatchdogRetryLimiter::record_and_allow(220, state_path));
  assert(!WatchdogRetryLimiter::record_and_allow(225, state_path));

  // Corrupt or future timestamps are ignored cleanly
  {
    std::ofstream out(state_path, std::ios::trunc);
    out << "not_a_number\n999999\n";
  }
  assert(WatchdogRetryLimiter::record_and_allow(500, state_path));
  return 0;
}
"""


class TestCameradStallWatchdog(unittest.TestCase):
  def test_stall_watchdog_cpp(self):
    compiler = shutil.which("clang++") or shutil.which("g++")
    if compiler is None:
      self.skipTest("no C++ compiler available")

    repo_root = Path(__file__).resolve().parents[4]
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      src = tmp_path / "harness.cc"
      exe = tmp_path / "harness"
      state = tmp_path / "watchdog_state"
      src.write_text(CPP_HARNESS)

      subprocess.run(
        [compiler, "-std=c++17", "-Wall", "-Werror", f"-I{repo_root}", str(src), "-o", str(exe)],
        check=True,
      )
      subprocess.run([str(exe), str(state)], check=True)


if __name__ == "__main__":
  unittest.main()
