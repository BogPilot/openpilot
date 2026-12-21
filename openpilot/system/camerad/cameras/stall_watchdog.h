#pragma once

#include <cstdint>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

class PollStallWatchdog {
public:
  static constexpr int POLL_TIMEOUT_MS = 1000;
  static constexpr int MAX_CONSECUTIVE_TIMEOUTS = 3;

  explicit PollStallWatchdog(int max_timeouts = MAX_CONSECUTIVE_TIMEOUTS)
      : max_timeouts_(max_timeouts) {}

  void on_event() { consecutive_timeouts_ = 0; }

  bool on_timeout() {
    ++consecutive_timeouts_;
    return consecutive_timeouts_ >= max_timeouts_;
  }

  int timeouts() const { return consecutive_timeouts_; }

private:
  int max_timeouts_;
  int consecutive_timeouts_ = 0;
};

class WatchdogRetryLimiter {
public:
  static constexpr int MAX_RETRIES_IN_WINDOW = 3;
  static constexpr int64_t WINDOW_SECONDS = 120;
  static constexpr const char *DEFAULT_STATE_PATH = "/dev/shm/camerad_watchdog_restarts";

  static bool record_and_allow(int64_t now_monotonic_sec,
                               const std::string &state_path = DEFAULT_STATE_PATH,
                               int max_retries = MAX_RETRIES_IN_WINDOW,
                               int64_t window_sec = WINDOW_SECONDS) {
    std::vector<int64_t> kept;
    {
      std::ifstream in(state_path);
      int64_t ts = 0;
      while (in >> ts) {
        if (ts >= 0 && ts <= now_monotonic_sec && (now_monotonic_sec - ts) < window_sec) {
          kept.push_back(ts);
        }
      }
    }

    const bool allowed = static_cast<int>(kept.size()) < max_retries;
    if (allowed) {
      kept.push_back(now_monotonic_sec);
    }

    const std::string tmp_path = state_path + ".tmp";
    {
      std::ofstream out(tmp_path, std::ios::trunc);
      if (out.is_open()) {
        for (int64_t ts : kept) {
          out << ts << "\n";
        }
      }
    }
    std::rename(tmp_path.c_str(), state_path.c_str());
    return allowed;
  }
};
