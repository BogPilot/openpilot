#!/usr/bin/env python3
"""BogPilot AGNOS update progress screen for AGNOS releases whose pyray has no raygui (AGNOS 20.x).

launch_chffrplus.sh (agnos_init) runs the stock raylib updater zipapp only when pyray still has raygui
(AGNOS 19.9). On AGNOS 20.x that zipapp crashes at import (pyray lost the raygui text alignment enum and the other
raygui calls), so the launcher runs this screen instead:

    python3 agnos_raylib_progress.py <agnos.py> <agnos.json>

It draws with plain pyray calls only (never raygui), so it works with the AGNOS 20.x pyray and with the
AGNOS 19.9 pyray. It runs exactly what the stock updater runs once Install is tapped,
"<agnos.py> --swap <manifest>", and only reads that command's output (stdout and stderr merged).
Partition writes, hash checks, retries and the slot switch are all done by agnos.py.

Progress: agnos.py prints "Installing <partition>: <percent>" on stdout for every partition; the overall
percent weighs each partition by its size in the manifest. The logging lines on stderr say which
partition is being downloaded and written, which were already flashed, when a download is retried
(waiting for network) and when the verification succeeded and the slot is swapped.

Orientation: on AGNOS 19.9 and 20.x the display belongs to magic, which hands raylib the DRM fd
(/tmp/drmfd.sock) and raylib draws the panel in its upright landscape shape, the same way the stock
updater and the BogPilot first-boot screen do. If the window raylib reports is portrait (a compositor
handing out the sideways panel size, as Weston does on older AGNOS), the landscape screen is drawn into
it turned 90 degrees clockwise, the same turn as the Qt progress screen for older AGNOS
(agnos_progress.py): Weston turns a buffer with transform 270 (what openpilot's own windows use) 90
degrees clockwise, and the sideways panel shows that upright. The one-word file
/data/params_bogpilot/AgnosScreenRotation ("off", "cw" or "ccw") overrides the choice, and
/data/bogpilot_logs/agnos_screen.log records the window size and the choice. A test hook
AGNOS_RAYLIB_WINDOW="WxH" asks for a window size, to exercise the portrait case off the device.

Exit code: agnos.py's exit code (0 = the other slot holds the pinned AGNOS and is active; the launcher
then reboots). If the screen cannot open or fails while drawing, the flash keeps running without it.
If the launcher goes away, agnos.py is stopped (a stopped flash is resumed by the next run; the
running slot is untouched).
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "..", "..", "selfdrive", "assets"))
# Clean BogPilot road emblem (no lily pads), bundled in the repo.
LOGO_CANDIDATES = [os.path.join(ASSETS, "bogpilot", "button_home.png"),
                   os.path.join(ASSETS, "icons", "bogpilot", "icon_bogpilot.png")]
FONT_BOLD = os.path.join(ASSETS, "fonts", "Inter-Bold.ttf")
FONT_REG = os.path.join(ASSETS, "fonts", "Inter-Regular.ttf")

OVERRIDE_FILE = "/data/params_bogpilot/AgnosScreenRotation"
SCREEN_LOG = "/data/bogpilot_logs/agnos_screen.log"

RE_PROGRESS = re.compile(r"Installing (\S+): (\d+)")
RE_WRITING = re.compile(r"Downloading and writing (\S+)")
RE_ALREADY = re.compile(r"Already flashed (\S+)")
RE_RETRY = re.compile(r"Failed to download (\S+), retrying")

FRIENDLY = {"boot": "kernel", "system": "system image", "abl": "bootloader", "xbl": "bootloader",
            "xbl_config": "bootloader config", "devcfg": "device config", "aop": "power firmware"}

# BogPilot dark palette (same as the BogPilot first-boot status screen)
BG = (0, 0, 0, 255)
FG = (240, 242, 245, 255)
MUTED = (150, 156, 168, 255)
TRACK = (38, 42, 52, 255)
ACCENT = (46, 204, 113, 255)   # BogPilot green
FAILED = (235, 87, 87, 255)

NOTE = "Keep the device powered on. This takes a few minutes and the device restarts by itself when done."
NOTE_SMALL = "Keep the device powered on - it restarts by itself when done."

_child = None
_stop = False


def _on_term(*_):
  global _stop
  _stop = True


class Progress:
  """Turns agnos.py output lines into a stage, a detail line and an overall percent."""

  def __init__(self, manifest_path, target_version=""):
    self.target = target_version
    self.sizes = {}
    try:
      with open(manifest_path) as f:
        for p in json.load(f):
          self.sizes[str(p["name"])] = max(1, int(p.get("size") or 1))
    except Exception:
      pass
    self.total = sum(self.sizes.values()) or 1
    self.pct = dict.fromkeys(self.sizes, 0)
    self.current = ""
    self.stage = "Preparing AGNOS update..."
    self.detail = ""
    self.failed = False
    self.done = False

  def overall(self):
    if not self.sizes:
      return 0
    return int(sum(self.sizes[n] * self.pct[n] for n in self.sizes) / self.total)

  def installing(self):
    return f"Installing AGNOS {self.target}..." if self.target else "Installing AGNOS update..."

  def feed(self, line):
    line = line.strip()
    if not line:
      return
    if m := RE_PROGRESS.search(line):
      name, p = m.group(1), min(int(m.group(2)), 100)
      if name in self.pct:
        self.pct[name] = max(self.pct[name], p)
      self.current = name
      self.stage = self.installing()
      what = FRIENDLY.get(name, name)
      if name == "system":
        self.detail = f"Downloading and writing the {what} - {p}%"
      else:
        self.detail = f"Writing the {what} ({name}) - {p}%"
    elif m := RE_WRITING.search(line):
      self.current = m.group(1)
      self.stage = self.installing()
      self.detail = f"Downloading and writing the {FRIENDLY.get(m.group(1), m.group(1))}"
    elif m := RE_ALREADY.search(line):
      if m.group(1) in self.pct:
        self.pct[m.group(1)] = 100
    elif RE_RETRY.search(line):
      self.detail = "Waiting for network, retrying the download..."
    elif "Verification failed" in line:
      self.stage = "Preparing AGNOS update..."
    elif "Verification succeeded" in line:
      self.pct = dict.fromkeys(self.sizes, 100)
      self.stage = "AGNOS update installed"
      self.detail = "Restarting..."
      self.done = True
    elif "aborting" in line or "Maximum retries exceeded" in line or "Traceback" in line:
      self.failed = True

  def mark_failed(self):
    self.failed = True
    self.stage = "AGNOS update did not finish"
    self.detail = "Trying again..."


def read_target_version():
  v = os.environ.get("AGNOS_VERSION", "").strip()
  if v:
    return v
  try:
    with open(os.path.join(HERE, "..", "..", "..", "..", "launch_env.sh")) as f:
      m = re.search(r'AGNOS_VERSION="([^"]+)"', f.read())
      return m.group(1) if m else ""
  except OSError:
    return ""


def read_override(path=None):
  try:
    with open(path or OVERRIDE_FILE) as f:
      return f.read().strip().lower()
  except OSError:
    return ""


def log_screen(text):
  try:
    os.makedirs(os.path.dirname(SCREEN_LOG), exist_ok=True)
    with open(SCREEN_LOG, "a") as f:
      f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "raylib AGNOS screen: " + text + "\n")
  except OSError:
    pass


def choose_turn(win_w, win_h, override=""):
  """Degrees the landscape screen is turned inside the window: 0 (drawn as is), 90 (clockwise) or -90.
  A portrait window is turned clockwise, as the Qt progress screen for older AGNOS does; the override
  file can force it off, clockwise or counter-clockwise."""
  if override == "off":
    return 0
  if override == "ccw":
    return -90
  if override == "cw":
    return 90
  return 90 if win_h > win_w else 0


def canvas_size(win_w, win_h, turn):
  """Size of the landscape screen drawn for this window."""
  return (win_h, win_w) if turn else (win_w, win_h)


def turned_dest(win_w, win_h, turn):
  """(dest rectangle, rotation) for draw_texture_pro that puts the landscape canvas into the window.
  90 degrees clockwise: the canvas top-left lands on the window top-right. -90: on the bottom-left."""
  if turn == 90:
    return (win_w, 0, win_h, win_w), 90
  if turn == -90:
    return (0, win_h, win_h, win_w), -90
  return (0, 0, win_w, win_h), 0


def big_ui():
  try:
    with open("/sys/firmware/devicetree/base/model") as f:
      return "mici" not in f.read().lower()  # comma 4 (mici) has the small 536x240 panel
  except Exception:
    return True


class Screen:
  def __init__(self, rl, width, height):
    self.rl = rl
    self.w, self.h = width, height
    self.small = width < 1000
    self.fonts = {}
    self.logo = None
    for p in LOGO_CANDIDATES:
      if os.path.exists(p):
        try:
          tex = rl.load_texture(p)
          if tex.id:
            rl.set_texture_filter(tex, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
            self.logo = tex
            break
        except Exception:
          pass
    for key, path, size in (("brand", FONT_BOLD, 18 if self.small else 56),
                            ("title", FONT_BOLD, 26 if self.small else 92),
                            ("body", FONT_REG, 14 if self.small else 46),
                            ("mono", FONT_BOLD, 16 if self.small else 50)):
      try:
        self.fonts[key] = rl.load_font_ex(path, size, None, 0) if os.path.exists(path) else rl.get_font_default()
        rl.set_texture_filter(self.fonts[key].texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
      except Exception:
        self.fonts[key] = rl.get_font_default()
      self.fonts[key + "_size"] = size

  def text(self, key, s, x, y, color, center=False, max_w=None):
    rl = self.rl
    font, size = self.fonts[key], self.fonts[key + "_size"]
    m = rl.measure_text_ex(font, s, size, 0)
    if max_w and m.x > max_w:
      size = max(8, int(size * max_w / m.x))
      m = rl.measure_text_ex(font, s, size, 0)
    if center:
      x = x - m.x / 2
    rl.draw_text_ex(font, s, rl.Vector2(x, y), size, 0, rl.Color(*color))
    return m

  def draw(self, progress, now, started):
    rl, w, h = self.rl, self.w, self.h
    rl.clear_background(rl.Color(*BG))
    margin = w * 0.08
    # logo and brand, top
    y = h * (0.04 if self.small else 0.07)
    if self.logo is not None:
      lw, lh = self.logo.width, self.logo.height
      box = h * (0.16 if self.small else 0.20)
      scale = min(1.0, box / lw, box / lh)
      dw, dh = lw * scale, lh * scale
      rl.draw_texture_pro(self.logo, rl.Rectangle(0, 0, lw, lh), rl.Rectangle((w - dw) / 2, y, dw, dh),
                          rl.Vector2(0, 0), 0, rl.WHITE)
      y += dh + h * 0.015
    m = self.text("brand", "BogPilot", w / 2, y, MUTED, center=True)
    y += m.y + h * (0.03 if self.small else 0.05)
    m = self.text("title", progress.stage, w / 2, y, FAILED if progress.failed else FG, center=True, max_w=w - 2 * margin)
    y += m.y + h * 0.02
    if progress.detail:
      m = self.text("body", progress.detail, w / 2, y, MUTED, center=True, max_w=w - 2 * margin)
    y += self.fonts["body_size"] * 1.3 + h * (0.03 if self.small else 0.05)

    pct = max(0, min(100, progress.overall()))
    bar_h = 8 if self.small else 26
    bar_w = w - 2 * margin
    rl.draw_rectangle_rounded(rl.Rectangle(margin, y, bar_w, bar_h), 1.0, 12, rl.Color(*TRACK))
    if pct > 0:
      fill = max(bar_h, bar_w * pct / 100.0)
      rl.draw_rectangle_rounded(rl.Rectangle(margin, y, fill, bar_h), 1.0, 12, rl.Color(*FAILED if progress.failed else ACCENT))
    y += bar_h + h * 0.025
    self.text("mono", f"{pct}%", margin, y, FG)
    el = max(0, int(now - started))
    right = f"elapsed {el // 60}:{el % 60:02d}"
    mr = rl.measure_text_ex(self.fonts["mono"], right, self.fonts["mono_size"], 0)
    self.text("mono", right, margin + bar_w - mr.x, y, MUTED)

    self.text("body", NOTE_SMALL if self.small else NOTE, w / 2, h - self.fonts["body_size"] * 1.9, MUTED,
              center=True, max_w=w - margin)

  def unload(self):
    rl = self.rl
    try:
      if self.logo is not None:
        rl.unload_texture(self.logo)
      default_id = rl.get_font_default().texture.id
      for k, v in self.fonts.items():
        if not k.endswith("_size") and v is not None and v.texture.id and v.texture.id != default_id:
          rl.unload_font(v)
    except Exception:
      pass


class Display:
  """Opens the window and draws the landscape screen, turned when the window is portrait."""

  def __init__(self, rl):
    self.rl = rl
    self.ok = False
    self.rt = None
    self.screen = None
    rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
    req_w, req_h = (2160, 1080) if big_ui() else (536, 240)
    hook = os.environ.get("AGNOS_RAYLIB_WINDOW", "")
    if re.fullmatch(r"\d+x\d+", hook):
      req_w, req_h = (int(v) for v in hook.split("x"))
    rl.init_window(req_w, req_h, "BogPilot AGNOS update")
    w, h = rl.get_screen_width(), rl.get_screen_height()
    if w <= 0 or h <= 0:
      w, h = req_w, req_h
    self.win = (w, h)
    override = read_override()
    self.turn = choose_turn(w, h, override)
    self.canvas = canvas_size(w, h, self.turn)
    log_screen(f"window {w}x{h} override '{override}' -> " +
               ("drawn as is" if not self.turn else f"turned {'clockwise' if self.turn > 0 else 'counter-clockwise'}"))
    if self.turn:
      self.rt = rl.load_render_texture(*self.canvas)
      if not self.rt.texture.id:
        raise RuntimeError("no render texture for the turned screen")
    self.screen = Screen(rl, *self.canvas)
    rl.set_target_fps(20)
    self.ok = True

  def draw(self, progress, now, started):
    rl = self.rl
    if self.turn:
      rl.begin_texture_mode(self.rt)
      self.screen.draw(progress, now, started)
      rl.end_texture_mode()
      (x, y, dw, dh), rot = turned_dest(*self.win, self.turn)
      rl.begin_drawing()
      rl.clear_background(rl.BLACK)
      # render textures are stored bottom-up: negative source height flips them back
      rl.draw_texture_pro(self.rt.texture, rl.Rectangle(0, 0, self.canvas[0], -self.canvas[1]),
                          rl.Rectangle(x, y, dw, dh), rl.Vector2(0, 0), rot, rl.WHITE)
      rl.end_drawing()
    else:
      rl.begin_drawing()
      self.screen.draw(progress, now, started)
      rl.end_drawing()

  def close(self):
    rl = self.rl
    try:
      if self.screen is not None:
        self.screen.unload()
      if self.rt is not None:
        rl.unload_render_texture(self.rt)
      rl.close_window()
    except Exception:
      pass
    self.ok = False


def snapshot(out_path, manifest, lines, width, height, turn=0, small=False):
  """Render one frame offscreen to a PNG (tests and review previews)."""
  import pyray as rl
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  win = (height, width) if turn else (width, height)
  disp = Display.__new__(Display)
  disp.rl, disp.rt, disp.screen, disp.ok = rl, None, None, False
  rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
  rl.init_window(*win, "BogPilot AGNOS update preview")
  disp.win, disp.turn, disp.canvas = win, turn, (width, height)
  if turn:
    disp.rt = rl.load_render_texture(width, height)
  disp.screen = Screen(rl, width, height)
  progress = Progress(manifest, read_target_version())
  for line in lines:
    progress.feed(line)
  if turn:
    rl.begin_texture_mode(disp.rt)
    disp.screen.draw(progress, 100.0, 0.0)
    rl.end_texture_mode()
  target = rl.load_render_texture(*win)
  rl.begin_texture_mode(target)
  if turn:
    (x, y, dw, dh), rot = turned_dest(*win, turn)
    rl.clear_background(rl.BLACK)
    rl.draw_texture_pro(disp.rt.texture, rl.Rectangle(0, 0, width, -height), rl.Rectangle(x, y, dw, dh),
                        rl.Vector2(0, 0), rot, rl.WHITE)
  else:
    disp.screen.draw(progress, 100.0, 0.0)
  rl.end_texture_mode()
  # show the preview texture on the (hidden) window and read the window back: on the AGNOS 20.x software
  # renderer, reading a render texture back directly gives an empty image
  rl.begin_drawing()
  rl.clear_background(rl.BLACK)
  rl.draw_texture_pro(target.texture, rl.Rectangle(0, 0, win[0], -win[1]), rl.Rectangle(0, 0, win[0], win[1]),
                      rl.Vector2(0, 0), 0, rl.WHITE)
  rl.end_drawing()
  img = rl.load_image_from_screen()
  rl.export_image(img, out_path)
  rl.unload_render_texture(target)
  disp.close()
  rl.close_window()


def display_works(timeout=20):
  """True when pyray can open and close a window in a child process (an abort there does not hurt us)."""
  code = ("import pyray as rl; rl.set_trace_log_level(rl.TraceLogLevel.LOG_NONE); "
          "rl.init_window(64, 64, 'BogPilot display check'); ok = rl.is_window_ready(); rl.close_window(); "
          "raise SystemExit(0 if ok else 3)")
  try:
    r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=timeout)
    return r.returncode == 0
  except Exception:
    return False


class Runner:
  """Runs agnos.py --swap and feeds its merged output to Progress."""

  def __init__(self, agnos_py, manifest, progress, log_path=None):
    self.agnos_py = agnos_py
    self.manifest = manifest
    self.progress = progress
    self.log_path = log_path
    self.rc = None
    self.proc = None

  def start(self):
    global _child
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    self.proc = subprocess.Popen([self.agnos_py, "--swap", self.manifest], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, env=env, text=True, errors="replace", bufsize=1)
    _child = self.proc
    threading.Thread(target=self._read, daemon=True).start()

  def _read(self):
    log = None
    try:
      if self.log_path:
        log = open(self.log_path, "a")
    except OSError:
      log = None
    try:
      for line in self.proc.stdout:
        self.progress.feed(line)
        if log:
          try:
            log.write(line)
            log.flush()
          except OSError:
            pass
    except Exception:
      pass
    self.rc = self.proc.wait()

  def stop(self):
    if self.proc is not None and self.proc.poll() is None:
      try:
        self.proc.terminate()
        self.proc.wait(timeout=15)
      except Exception:
        try:
          self.proc.kill()
        except Exception:
          pass


def main(argv):
  if len(argv) >= 2 and argv[1] == "--snapshot":
    # --snapshot out.png manifest [WxH] [turn] [lines file]
    out, manifest = argv[2], argv[3]
    w, h = (int(v) for v in (argv[4] if len(argv) > 4 else "2160x1080").split("x"))
    turn = int(argv[5]) if len(argv) > 5 else 0
    lines = open(argv[6]).read().splitlines() if len(argv) > 6 else []
    snapshot(out, manifest, lines, w, h, turn)
    return 0
  if len(argv) < 3:
    print("usage: agnos_raylib_progress.py <agnos.py> <manifest.json>", file=sys.stderr)
    return 2
  agnos_py, manifest = argv[1], argv[2]
  signal.signal(signal.SIGTERM, _on_term)
  signal.signal(signal.SIGINT, _on_term)
  parent = os.getppid()
  started = time.time()
  progress = Progress(manifest, read_target_version())

  runner = Runner(agnos_py, manifest, progress)
  try:
    runner.start()
  except Exception as e:
    print(f"BogPilot: cannot start agnos.py: {e}", file=sys.stderr)
    return 1

  disp = None
  try:
    # raylib can abort the whole process when it cannot open the display (for example no magic DRM fd),
    # which Python cannot catch: try the window in a child process first, so a display failure only
    # means this update runs without the screen.
    if not display_works():
      raise RuntimeError("display check failed")
    import pyray as rl
    disp = Display(rl)
  except Exception as e:
    log_screen(f"screen not available ({type(e).__name__}: {e}); the update keeps running")
    disp = None

  failed_shown_until = None
  try:
    while True:
      if _stop or (parent != 1 and os.getppid() != parent):
        runner.stop()
        return 143
      rc = runner.rc
      if rc is not None:
        if rc == 0:
          progress.pct = dict.fromkeys(progress.sizes, 100)
          progress.stage, progress.detail, progress.done = "AGNOS update installed", "Restarting...", True
        else:
          progress.mark_failed()
          if failed_shown_until is None:
            failed_shown_until = time.time() + (3 if disp is not None else 0)
      if disp is not None and disp.ok:
        try:
          disp.draw(progress, time.time(), started)
        except Exception as e:
          log_screen(f"drawing failed ({type(e).__name__}: {e}); the update keeps running")
          disp.close()
      else:
        time.sleep(0.1)
      if rc is not None and rc == 0:
        if disp is not None and disp.ok:
          time.sleep(1.5)
        return 0
      if rc is not None and time.time() >= failed_shown_until:
        return rc if rc > 0 else 1
  finally:
    if disp is not None:
      disp.close()


if __name__ == "__main__":
  sys.exit(main(sys.argv))
