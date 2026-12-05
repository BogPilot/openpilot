// BogPilot installer, based on the openpilot v0.11.2 installer.
//
// Changes from stock:
//  - git aborts a stalled transfer (http.lowSpeedLimit/Time) and each download step is retried
//  - failures show a message on screen and return to setup instead of a silent assert
//  - fresh clone uses --single-branch --depth=1
//  - factory cache path fetches only the tip of our branch, and falls back to a clean clone if it fails
//  - progress is parsed per '\r' update, so the bar and byte count move while git downloads
//  - a log of every step is kept in /data/bogpilot_installer.log
//  - after install, the boot background for this device type is installed (best effort)
//  - comma 3 branch: any device other than the comma 3 (tici) is refused before anything is downloaded

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <string>
#include <thread>
#include <vector>

#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "installer_logic.h"

#ifndef INSTALLER_TEST
#include "raylib.h"
#endif

namespace {

std::string get_str(std::string const s) {
  std::string::size_type pos = s.find('?');
  return pos == std::string::npos ? s : s.substr(0, pos);
}

#ifndef BRANCH
#define BRANCH "bogpilot-tesla"
#endif

// Leave some extra space so the URL and branch can be patched in the binary
const std::string GIT_URL = get_str("https://github.com/BogPilot/openpilot.git" "?                                                                ");
const std::string BRANCH_STR = get_str(BRANCH "?                                                                ");

std::string data_path(const char *p) {
#ifdef INSTALLER_TEST
  const char *root = getenv("INSTALLER_TEST_ROOT");
  return std::string(root ? root : ".") + p;
#else
  return p;
#endif
}

const std::string INSTALL_PATH = data_path("/data/openpilot");
const std::string VALID_CACHE_PATH = data_path("/data/.openpilot_cache");
const std::string TMP_INSTALL_PATH = data_path("/data/tmppilot");
const std::string CONTINUE_PATH = data_path("/data/continue.sh");
const std::string LOG_PATH = data_path("/data/bogpilot_installer.log");
const char *LOG_PATH_SHOWN = "/data/bogpilot_installer.log";

const int ERROR_SCREEN_SECONDS = 30;

#ifdef INSTALLER_WESTON
const char *VARIANT = "weston";  // Wayland raylib, for stock AGNOS 12.8 / AGNOS 13 and older
#else
const char *VARIANT = "drm";     // raylib comma DRM backend (AGNOS magic), AGNOS 14 and newer
#endif

#ifndef INSTALLER_TEST
const int FONT_SIZE = 160;

extern const uint8_t str_continue[] asm("_binary_selfdrive_ui_installer_continue_openpilot_sh_start");
extern const uint8_t str_continue_end[] asm("_binary_selfdrive_ui_installer_continue_openpilot_sh_end");
extern const uint8_t inter_ttf[] asm("_binary_selfdrive_ui_installer_inter_ascii_ttf_start");
extern const uint8_t inter_ttf_end[] asm("_binary_selfdrive_ui_installer_inter_ascii_ttf_end");
extern const uint8_t inter_light_ttf[] asm("_binary_selfdrive_assets_fonts_Inter_Light_ttf_start");
extern const uint8_t inter_light_ttf_end[] asm("_binary_selfdrive_assets_fonts_Inter_Light_ttf_end");
extern const uint8_t inter_bold_ttf[] asm("_binary_selfdrive_assets_fonts_Inter_Bold_ttf_start");
extern const uint8_t inter_bold_ttf_end[] asm("_binary_selfdrive_assets_fonts_Inter_Bold_ttf_end");

Font font_inter;
Font font_roman;
Font font_display;
#endif

FILE *g_log = nullptr;

std::string device_type() {
  std::ifstream f(data_path("/sys/firmware/devicetree/base/model"));
  std::string model((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
  model.erase(std::remove(model.begin(), model.end(), '\0'), model.end());
  size_t pos = model.rfind("comma ");
  return pos == std::string::npos ? model : model.substr(pos + 6);
}

const std::string DEVICE_TYPE = device_type();
const bool big_ui = DEVICE_TYPE == "tici" || DEVICE_TYPE == "tizi";

bool file_exists(const std::string &p) {
  struct stat st;
  return stat(p.c_str(), &st) == 0;
}

void sleep_ms(int ms) {
#ifdef INSTALLER_TEST
  if (getenv("INSTALLER_TEST_NO_SLEEP")) return;
#endif
  std::this_thread::sleep_for(std::chrono::milliseconds(ms));
}

double now_s() {
  return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// Same rule as openpilot's util::system_time_valid()
bool system_time_valid() {
  tm min_tm = {};
  min_tm.tm_mday = 26;
  min_tm.tm_mon = 7;
  min_tm.tm_year = 2024 - 1900;
  time_t min_date = mktime(&min_tm);
  struct stat st;
  if (stat("/lib/systemd/systemd", &st) == 0) {
    min_date = std::max(min_date, st.st_mtime + 86400);
  }
  return time(nullptr) > min_date;
}

void open_log() {
  struct stat st;
  bool too_big = stat(LOG_PATH.c_str(), &st) == 0 && st.st_size > 2 * 1024 * 1024;
  g_log = fopen(LOG_PATH.c_str(), too_big ? "w" : "a");
}

void log_line(const std::string &s) {
  time_t t = time(nullptr);
  char ts[32];
  strftime(ts, sizeof(ts), "%Y-%m-%d %H:%M:%S", gmtime(&t));
  if (g_log) {
    fprintf(g_log, "%s %s\n", ts, s.c_str());
    fflush(g_log);
  }
#ifdef INSTALLER_TEST
  printf("[log] %s\n", s.c_str());
  fflush(stdout);
#endif
}

void renderProgress(int progress, const std::string &detail = "") {
  progress = std::clamp(progress, 0, 100);
#ifdef INSTALLER_TEST
  printf("[ui] %d%% %s\n", progress, detail.c_str());
  fflush(stdout);
#else
  BeginDrawing();
    ClearBackground(BLACK);
    if (big_ui) {
      DrawTextEx(font_inter, "Installing...", (Vector2){150, 290}, 110, 0, WHITE);
      Rectangle bar = {150, 570, (float)GetScreenWidth() - 300, 72};
      DrawRectangleRec(bar, (Color){41, 41, 41, 255});
      bar.width *= progress / 100.0f;
      DrawRectangleRec(bar, (Color){70, 91, 234, 255});
      DrawTextEx(font_inter, (std::to_string(progress) + "%").c_str(), (Vector2){150, 670}, 85, 0, WHITE);
      if (!detail.empty()) {
        DrawTextEx(font_roman, detail.substr(0, 70).c_str(), (Vector2){150, 800}, 50, 0, (Color){170, 170, 170, 255});
      }
    } else {
      DrawTextEx(font_display, "installing...", (Vector2){12, 0}, 77, 0, (Color){255, 255, 255, (unsigned char)(255 * 0.9)});
      const std::string percent_str = std::to_string(progress) + "%";
      DrawTextEx(font_inter, percent_str.c_str(), (Vector2){12, (float)(GetScreenHeight() - 154 + 20)}, 154, 0,
                 (Color){255, 255, 255, (unsigned char)(255 * 0.9 * 0.65)});
      if (!detail.empty()) {
        DrawTextEx(font_roman, detail.substr(0, 40).c_str(), (Vector2){14, 80}, 22, 0, (Color){170, 170, 170, 255});
      }
    }
  EndDrawing();
#endif
}

void renderMessage(const std::string &title, const std::string &body) {
#ifdef INSTALLER_TEST
  printf("[ui-message] %s | %s\n", title.c_str(), body.c_str());
  fflush(stdout);
#else
  const float title_size = big_ui ? 110 : 44;
  const float body_size = big_ui ? 56 : 22;
  const size_t wrap = big_ui ? 62 : 44;
  const float x = big_ui ? 150 : 12;
  float y = big_ui ? 150 : 6;
  BeginDrawing();
    ClearBackground(BLACK);
    DrawTextEx(font_display, title.c_str(), (Vector2){x, y}, title_size, 0, (Color){255, 80, 80, 255});
    y += title_size * 1.3f;
    for (const auto &line : installer::wrap_text(body, wrap)) {
      if (y > GetScreenHeight() - body_size) break;
      DrawTextEx(font_roman, line.c_str(), (Vector2){x, y}, body_size, 0, WHITE);
      y += body_size * 1.2f;
    }
  EndDrawing();
#endif
}

int exit_code(int status) {
  if (status == -1) return -1;
  if (WIFEXITED(status)) return WEXITSTATUS(status);
  return 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
}

// Run a short command, logging its output. Returns true on success.
bool run_step(const std::string &cmd, std::string *err = nullptr) {
  log_line("$ " + cmd);
  FILE *pipe = popen((cmd + " 2>&1").c_str(), "r");
  if (!pipe) {
    if (err) *err = "could not start: " + cmd;
    return false;
  }
  std::string last;
  char buf[512];
  while (fgets(buf, sizeof(buf), pipe) != nullptr) {
    std::string line(buf);
    while (!line.empty() && (line.back() == '\n' || line.back() == '\r')) line.pop_back();
    if (!line.empty()) {
      log_line("  " + line);
      last = line;
    }
  }
  int code = exit_code(pclose(pipe));
  if (code != 0) {
    log_line("  exit " + std::to_string(code));
    if (err) *err = last.empty() ? ("step failed (exit " + std::to_string(code) + ")") : last;
    return false;
  }
  return true;
}

// Run a git download command, drawing progress in [lo, hi]. Returns the exit code.
int run_git(const std::string &cmd, int lo, int hi, std::string &last_line) {
  log_line("$ " + cmd);
  FILE *pipe = popen(cmd.c_str(), "r");
  if (!pipe) return -1;

  int fd = fileno(pipe);
  std::string pending;
  int shown = lo;
  int last_logged = -100;
  double last_draw = 0;
  char buf[4096];
  renderProgress(shown, "connecting...");
  while (true) {
    ssize_t n = read(fd, buf, sizeof(buf));
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) break;
    for (const auto &seg : installer::split_segments(pending, buf, (size_t)n)) {
      last_line = seg;
      int p = installer::parse_git_progress(seg);
      if (p < 0) {
        // remote counting/compressing lines repeat per percent; keep only their final line
        if (seg.find('%') == std::string::npos || seg.find("done") != std::string::npos) log_line("  " + seg);
        continue;
      }
      if (p - last_logged >= 10 || p == 100) {
        log_line("  " + seg);
        last_logged = p;
      }
      int v = std::max(shown, installer::scale_progress(p, lo, hi));
      double t = now_s();
      if (v != shown || t - last_draw > 0.5) {
        shown = v;
        last_draw = t;
        // show the moving byte count so a slow download does not look frozen
        size_t pos = seg.find(", ");
        renderProgress(shown, pos == std::string::npos ? "" : seg.substr(pos + 2));
      }
    }
  }
  if (!pending.empty()) {
    log_line("  " + pending);
    last_line = pending;
  }
  int code = exit_code(pclose(pipe));
  log_line("  exit " + std::to_string(code));
  return code;
}

bool cached_fetch(std::string &err) {
  log_line("cached path: fetching only " + BRANCH_STR + " into a copy of the factory cache");
  for (const auto &cmd : installer::cached_prepare_cmds(INSTALL_PATH, TMP_INSTALL_PATH, GIT_URL, BRANCH_STR)) {
    if (!run_step(cmd, &err)) return false;
  }
  std::string last;
  int code = run_git(installer::cached_fetch_cmd(TMP_INSTALL_PATH, BRANCH_STR), 10, 95, last);
  if (code != 0) {
    err = last.empty() ? ("git fetch failed (exit " + std::to_string(code) + ")") : last;
    return false;
  }
  return true;
}

bool fresh_clone(std::string &err) {
  log_line("fresh clone of " + BRANCH_STR);
  std::string last;
  int code = run_git(installer::fresh_clone_cmd(GIT_URL, BRANCH_STR, TMP_INSTALL_PATH), 0, 95, last);
  if (code != 0) {
    err = last.empty() ? ("git clone failed (exit " + std::to_string(code) + ")") : last;
    return false;
  }
  return true;
}

void cleanup_tmp() {
  run_step("rm -rf " + installer::shell_quote(TMP_INSTALL_PATH));
}

bool download(std::string &err) {
  cleanup_tmp();
  if (file_exists(INSTALL_PATH) && file_exists(VALID_CACHE_PATH)) {
    for (int attempt = 1; attempt <= installer::CACHED_FETCH_ATTEMPTS; attempt++) {
      if (cached_fetch(err)) return true;
      log_line("cached fetch attempt " + std::to_string(attempt) + " failed: " + err);
      cleanup_tmp();
      sleep_ms(3000);
    }
    log_line("cached path failed, falling back to a clean clone");
  }
  for (int attempt = 1; attempt <= installer::FRESH_CLONE_ATTEMPTS; attempt++) {
    if (attempt > 1) {
      renderProgress(0, "retrying (" + std::to_string(attempt) + "/" + std::to_string(installer::FRESH_CLONE_ATTEMPTS) + ")...");
      sleep_ms(5000 * (attempt - 1));
    }
    if (fresh_clone(err)) return true;
    log_line("clone attempt " + std::to_string(attempt) + " failed: " + err);
    cleanup_tmp();
  }
  return false;
}

bool write_continue(std::string &err) {
  const std::string tmp = CONTINUE_PATH + ".new";
  FILE *of = fopen(tmp.c_str(), "wb");
  if (of == nullptr) {
    err = "cannot write " + tmp + ": " + strerror(errno);
    return false;
  }
#ifdef INSTALLER_TEST
  const std::string body = "#!/usr/bin/env bash\n\ncd /data/openpilot\nexec ./launch_openpilot.sh\n";
  const uint8_t *data = (const uint8_t *)body.data();
  size_t num = body.size();
#else
  const uint8_t *data = str_continue;
  size_t num = str_continue_end - str_continue;
#endif
  size_t written = fwrite(data, 1, num, of);
  fclose(of);
  if (written != num) {
    err = "short write to " + tmp;
    return false;
  }
  return run_step("chmod +x " + installer::shell_quote(tmp), &err) &&
         run_step("mv " + installer::shell_quote(tmp) + " " + installer::shell_quote(CONTINUE_PATH), &err);
}

void install_boot_background() {
  // best effort: picks the image for this device type and never blocks the install
  const std::string script = INSTALL_PATH + "/openpilot/system/bogpilot/boot_logo.py";
  if (!file_exists(script)) return;
  run_step("cd " + installer::shell_quote(INSTALL_PATH) + " && timeout 90 python3 openpilot/system/bogpilot/boot_logo.py install");
}

bool finish(std::string &err) {
  renderProgress(96, "checking out files...");
  for (const auto &cmd : installer::finish_cmds(TMP_INSTALL_PATH, BRANCH_STR)) {
    if (!run_step(cmd, &err)) return false;
  }
  renderProgress(99, "moving into place...");
  if (!run_step("rm -f " + installer::shell_quote(VALID_CACHE_PATH), &err)) return false;
  if (!run_step("rm -rf " + installer::shell_quote(INSTALL_PATH), &err)) return false;
  if (!run_step("mv " + installer::shell_quote(TMP_INSTALL_PATH) + " " + installer::shell_quote(INSTALL_PATH), &err)) return false;
  if (!write_continue(err)) return false;
  install_boot_background();
  renderProgress(100);
  return true;
}

[[noreturn]] void refuse_device() {
  log_line("refused: device=" + (DEVICE_TYPE.empty() ? std::string("unknown") : DEVICE_TYPE) + ", branch " + BRANCH_STR +
           " is for the comma 3 only; nothing downloaded");
  const std::string text = installer::refusal_text(DEVICE_TYPE, BRANCH_STR);
  for (int s = ERROR_SCREEN_SECONDS; s > 0; s--) {
    renderMessage("Wrong device", text + "\n\nReturning to setup in " + std::to_string(s) + " s.");
    sleep_ms(1000);
#ifdef INSTALLER_TEST
    break;
#endif
  }
  // exiting lets AGNOS start setup again
  exit(1);
}

[[noreturn]] void fail(const std::string &title, const std::string &reason) {
  log_line("FAILED: " + title + ": " + reason);
  cleanup_tmp();
  for (int s = ERROR_SCREEN_SECONDS; s > 0; s--) {
    renderMessage(title, reason + "\n\nCheck Wi-Fi and try again. Returning to setup in " + std::to_string(s) +
                  " s.\nLog: " + LOG_PATH_SHOWN);
    sleep_ms(1000);
#ifdef INSTALLER_TEST
    break;
#endif
  }
  // exiting lets AGNOS start setup again
  exit(1);
}

void finishInstall() {
#ifdef INSTALLER_TEST
  printf("[ui] finishing setup\n");
#else
  BeginDrawing();
    ClearBackground(BLACK);
    if (big_ui) {
      const char *m = "Finishing install...";
      int text_width = MeasureText(m, FONT_SIZE);
      DrawTextEx(font_display, m, (Vector2){(float)(GetScreenWidth() - text_width)/2 + FONT_SIZE, (float)(GetScreenHeight() - FONT_SIZE)/2}, FONT_SIZE, 0, WHITE);
    } else {
      DrawTextEx(font_display, "finishing setup", (Vector2){12, 0}, 77, 0, (Color){255, 255, 255, (unsigned char)(255 * 0.9)});
    }
  EndDrawing();
  sleep_ms(60 * 1000);
#endif
}

}  // namespace

int main() {
#ifndef INSTALLER_TEST
  if (big_ui) {
    InitWindow(2160, 1080, "Installer");
  } else {
    InitWindow(536, 240, "Installer");
  }

  font_inter = LoadFontFromMemory(".ttf", inter_ttf, inter_ttf_end - inter_ttf, FONT_SIZE, NULL, 0);
  font_roman = LoadFontFromMemory(".ttf", inter_light_ttf, inter_light_ttf_end - inter_light_ttf, FONT_SIZE, NULL, 0);
  font_display = LoadFontFromMemory(".ttf", inter_bold_ttf, inter_bold_ttf_end - inter_bold_ttf, FONT_SIZE, NULL, 0);
  SetTextureFilter(font_inter.texture, TEXTURE_FILTER_BILINEAR);
  SetTextureFilter(font_roman.texture, TEXTURE_FILTER_BILINEAR);
  SetTextureFilter(font_display.texture, TEXTURE_FILTER_BILINEAR);
#endif

  // never wait on a terminal prompt, and keep git messages in English for the progress parser
  setenv("GIT_TERMINAL_PROMPT", "0", 1);
  setenv("LC_ALL", "C", 1);

  // fail closed: nothing below runs on a device this branch is not for
  if (!installer::device_supported(DEVICE_TYPE)) {
    open_log();
    refuse_device();
  }

  if (file_exists(CONTINUE_PATH)) {
    finishInstall();
  } else {
    open_log();
    log_line("installer start: " + GIT_URL + " " + BRANCH_STR + " device=" + DEVICE_TYPE + " variant=" + VARIANT);
    renderProgress(0, "waiting for network time...");
    while (!system_time_valid()) {
      sleep_ms(500);
    }

    std::string err;
    if (!download(err)) fail("Download failed", err);
    if (!finish(err)) fail("Install failed", err);
    log_line("install done");
    finishInstall();
  }

#ifndef INSTALLER_TEST
  CloseWindow();
  UnloadFont(font_inter);
  UnloadFont(font_roman);
  UnloadFont(font_display);
#endif
  return 0;
}
