#pragma once

// Pure helpers for the installer: git command lines and progress parsing.
// Kept free of UI and filesystem calls so they can be unit tested on a PC.

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdlib>
#include <string>
#include <vector>

namespace installer {

struct Stage {
  const char *prefix;
  int weight;  // share of the git progress bar, in percent
};

inline constexpr std::array<Stage, 3> STAGES = {{
  {"Receiving objects: ", 91},
  {"Resolving deltas: ", 2},
  {"Updating files: ", 7},
}};

// git aborts a transfer that stays below LOW_SPEED_LIMIT bytes/s for LOW_SPEED_TIME seconds,
// so a dead connection becomes an error (and a retry) instead of a frozen progress bar.
inline constexpr int LOW_SPEED_LIMIT = 1024;
inline constexpr int LOW_SPEED_TIME = 60;

inline constexpr int FRESH_CLONE_ATTEMPTS = 3;
inline constexpr int CACHED_FETCH_ATTEMPTS = 2;

// Overall git progress (0-100) for one output segment, or -1 if the segment has none.
inline int parse_git_progress(const std::string &seg) {
  int base = 0;
  for (const auto &stage : STAGES) {
    size_t pos = seg.find(stage.prefix);
    if (pos != std::string::npos) {
      size_t pct = seg.find('%', pos);
      if (pct == std::string::npos) return -1;
      size_t start = pct;
      int digits = 0;
      while (start > pos && digits < 3 && std::isdigit(static_cast<unsigned char>(seg[start - 1]))) {
        --start;
        ++digits;
      }
      if (digits == 0) return -1;
      int percent = std::clamp(std::atoi(seg.substr(start, digits).c_str()), 0, 100);
      return base + percent * stage.weight / 100;
    }
    base += stage.weight;
  }
  return -1;
}

// Map a 0-100 git progress into the [lo, hi] part of the on-screen bar.
inline int scale_progress(int git_progress, int lo, int hi) {
  return lo + (hi - lo) * std::clamp(git_progress, 0, 100) / 100;
}

// git rewrites its progress line with '\r'. Split a chunk of output on '\r' and '\n';
// an unfinished tail stays in `pending` for the next chunk.
inline std::vector<std::string> split_segments(std::string &pending, const char *data, size_t len) {
  std::vector<std::string> out;
  for (size_t i = 0; i < len; i++) {
    char c = data[i];
    if (c == '\r' || c == '\n') {
      if (!pending.empty()) out.push_back(pending);
      pending.clear();
    } else {
      pending.push_back(c);
    }
  }
  return out;
}

inline std::string shell_quote(const std::string &s) {
  std::string out = "'";
  for (char c : s) {
    if (c == '\'') out += "'\\''";
    else out.push_back(c);
  }
  return out + "'";
}

inline std::string git_net_opts() {
  return "-c http.lowSpeedLimit=" + std::to_string(LOW_SPEED_LIMIT) +
         " -c http.lowSpeedTime=" + std::to_string(LOW_SPEED_TIME);
}

inline std::string fresh_clone_cmd(const std::string &url, const std::string &branch, const std::string &dest) {
  return "git " + git_net_opts() + " clone --progress --single-branch --depth=1 --no-tags" +
         " --recurse-submodules --shallow-submodules -b " + shell_quote(branch) + " " +
         shell_quote(url) + " " + shell_quote(dest) + " 2>&1";
}

// The factory cache is a shallow clone of another branch. Point it at our repo and track only our branch.
inline std::vector<std::string> cached_prepare_cmds(const std::string &cache, const std::string &dir,
                                                    const std::string &url, const std::string &branch) {
  const std::string d = shell_quote(dir);
  return {
    "cp -rp " + shell_quote(cache) + " " + d,
    "git -C " + d + " remote set-url origin " + shell_quote(url),
    "git -C " + d + " remote set-branches origin " + shell_quote(branch),
  };
}

// Fetch only the tip of our branch.
inline std::string cached_fetch_cmd(const std::string &dir, const std::string &branch) {
  return "git -C " + shell_quote(dir) + " " + git_net_opts() + " fetch --progress --depth=1 --no-tags origin " +
         shell_quote("+refs/heads/" + branch + ":refs/remotes/origin/" + branch) + " 2>&1";
}

inline std::vector<std::string> finish_cmds(const std::string &dir, const std::string &branch) {
  const std::string d = shell_quote(dir);
  const std::string remote = shell_quote("origin/" + branch);
  return {
    "git -C " + d + " checkout -B " + shell_quote(branch) + " " + remote,
    "git -C " + d + " reset --hard " + remote,
    "git -C " + d + " submodule update --init --depth=1",
  };
}

// Greedy word wrap by character count, for the error screen.
inline std::vector<std::string> wrap_text(const std::string &text, size_t width) {
  std::vector<std::string> lines;
  std::string line, word;
  auto flush_word = [&]() {
    while (word.size() > width) {
      if (!line.empty()) { lines.push_back(line); line.clear(); }
      lines.push_back(word.substr(0, width));
      word = word.substr(width);
    }
    if (word.empty()) return;
    if (line.empty()) line = word;
    else if (line.size() + 1 + word.size() <= width) line += " " + word;
    else { lines.push_back(line); line = word; }
    word.clear();
  };
  for (char c : text) {
    if (c == '\n') { flush_word(); lines.push_back(line); line.clear(); }
    else if (c == ' ') flush_word();
    else word.push_back(c);
  }
  flush_word();
  if (!line.empty()) lines.push_back(line);
  return lines;
}

// This branch runs only on the comma 3 (device tree model "comma tici"). Every other device, including one whose
// model cannot be read, is refused before anything is downloaded.
// Test branch only (see TEST_BRANCH.md): the comma 3X ("tizi") is accepted too while TIZI_TEST_BRANCH is true.
#ifndef C3_TIZI_TEST_BRANCH
#define C3_TIZI_TEST_BRANCH 1  // host tests build with -DC3_TIZI_TEST_BRANCH=0 to get the comma 3 branch behaviour
#endif
inline constexpr bool TIZI_TEST_BRANCH = C3_TIZI_TEST_BRANCH != 0;
inline bool device_supported_with(const std::string &type, bool tizi_test) {
  return type == "tici" || (tizi_test && type == "tizi");
}
inline bool device_supported(const std::string &type) {
  return device_supported_with(type, TIZI_TEST_BRANCH);
}

inline std::string refusal_text(const std::string &type, const std::string &branch) {
  return branch + " is for the comma 3 only. This device is " + (type.empty() ? std::string("unknown") : type) +
         ". Nothing was downloaded or installed. Choose software made for this device.";
}

}  // namespace installer
