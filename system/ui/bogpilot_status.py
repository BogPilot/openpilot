#!/usr/bin/env python3
"""BogPilot status drawing for the 0.9.7 line (comma 3X and comma 3).

On this branch it draws the AGNOS change that 0.9.7 needs: system/ui/bogpilot_agnos_updater.py uses
StatusScreen for the BogPilot Install prompt (above AGNOS's own Install and Connect to Wi-Fi buttons)
and for the progress screen after Install is tapped. The download and flash itself is the stock
agnos.py with the stock manifest; this file only draws. It can also run on its own as a status window
that follows $BOGPILOT_STATUS_FILE, and "--snapshot" draws review previews off-device.

Rules this file keeps:
- Imports only the standard library and pyray from the AGNOS system venv. Nothing here needs
  scons output, so it works from second 0 of a fresh source clone.
- Display goes through AGNOS's own pyray: on AGNOS 14+ (19.9) that build gets the DRM fd from magic
  (/tmp/drmfd.sock); on AGNOS 13.x (Weston) it is a Wayland client. Older AGNOS (10.x, which 0.9.7
  pins) has no pyray, so launch_chffrplus.sh never starts this file there.
  When this process exits, magic redraws /usr/comma/bg.png and the next display client takes over.
- Writes $BOGPILOT_STATUS_FILE.ready after its first frame is on screen. The launcher only takes the
  BogPilot AGNOS path when that file appears; otherwise it runs the stock updater unchanged.
- Fail-open: it only READS a small status file. If it crashes, the install and build are unchanged.
- Exits by itself on stage "done", when the status file goes stale, when its parent dies,
  on SIGTERM, or after a hard lifetime cap.

Status file (JSON, written atomically by launch_chffrplus.sh / build.py):
  {"stage": "...", "detail": "...", "percent": 0-100 or null, "started": <unix time>, "updated": <unix time>}
"""
import json
import math
import os
import signal
import sys
import time

STATUS_FILE = os.environ.get("BOGPILOT_STATUS_FILE", "/tmp/bogpilot_status.json")
READY_FILE = STATUS_FILE + ".ready"
MAX_LIFETIME_S = float(os.environ.get("BOGPILOT_STATUS_MAX_S", str(50 * 60)))
STALE_S = 15 * 60  # no status update for this long: give the display back
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))  # repo root on the 0.9.7 layout (system/ui/ -> ../..)
ASSETS = os.path.join(ROOT, "selfdrive", "assets")
# Clean BogPilot road emblem (no lily pads), bundled in the repo. No fallback to /usr/comma/bg.png
# or bogpilot_bg.png: both carry the lily-pad art.
LOGO_CANDIDATES = [os.path.join(ASSETS, "bogpilot", "button_home.png")]
FONT_BOLD = os.path.join(ASSETS, "fonts", "Inter-Bold.ttf")
FONT_REG = os.path.join(ASSETS, "fonts", "Inter-Regular.ttf")

NOTE = "Keep the device powered - do not unplug until BogPilot starts."
NOTE_SMALL = "Keep powered - do not unplug"

# BogPilot dark palette
BG = (0, 0, 0, 255)  # matches the logo art's black, so no visible box
FG = (240, 242, 245, 255)
MUTED = (150, 156, 168, 255)
TRACK = (38, 42, 52, 255)
ACCENT = (46, 204, 113, 255)   # BogPilot green
ACCENT2 = (26, 140, 255, 255)  # sweep highlight

_stop = False


def _on_term(*_):
  global _stop
  _stop = True


def read_status(path=STATUS_FILE):
  try:
    with open(path) as f:
      s = json.load(f)
    return s if isinstance(s, dict) else {}
  except Exception:
    return {}


def big_ui():
  try:
    with open("/sys/firmware/devicetree/base/model") as f:
      return "mici" not in f.read().lower()  # comma 4 (mici) has the small 536x240 panel
  except Exception:
    return os.environ.get("BOGPILOT_STATUS_SMALL") != "1"


def fmt_elapsed(sec):
  sec = max(0, int(sec))
  return f"{sec // 60}:{sec % 60:02d}"


class StatusScreen:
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
    for key, path, size in (("title", FONT_BOLD, 40 if self.small else 92), ("body", FONT_REG, 22 if self.small else 52),
                            ("note", FONT_REG, 16 if self.small else 40), ("mono", FONT_BOLD, 22 if self.small else 52)):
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
    if max_w and m.x > max_w:  # shrink to fit, never wrap off-screen
      size = max(10, int(size * max_w / m.x))
      m = rl.measure_text_ex(font, s, size, 0)
    if center:
      x = x - m.x / 2
    rl.draw_text_ex(font, s, rl.Vector2(x, y), size, 0, rl.Color(*color))
    return m

  def draw(self, status, now):
    rl, w, h = self.rl, self.w, self.h
    rl.clear_background(rl.Color(*BG))
    stage = str(status.get("stage") or "Starting BogPilot...")
    detail = str(status.get("detail") or "")
    pct = status.get("percent")
    try:
      pct = None if pct is None else max(0.0, min(100.0, float(pct)))
    except Exception:
      pct = None
    started = status.get("started") or now
    try:
      elapsed = now - float(started)
    except Exception:
      elapsed = 0

    # logo band (top ~45%)
    band_h = h * (0.34 if self.small else 0.46)
    if self.logo is not None:
      lw, lh = self.logo.width, self.logo.height
      box = band_h * 0.80
      scale = min(1.0, box / lw, box / lh)  # never upscale: keeps the emblem edges sharp
      dw, dh = lw * scale, lh * scale
      top = (band_h - dh) / 2 + h * 0.03
      rl.draw_texture_pro(self.logo, rl.Rectangle(0, 0, lw, lh), rl.Rectangle((w - dw) / 2, top, dw, dh),
                          rl.Vector2(0, 0), 0, rl.WHITE)
    margin = w * 0.08
    y = band_h + h * (0.02 if self.small else 0.04)
    m = self.text("title", stage, w / 2, y, FG, center=True, max_w=w - 2 * margin)
    y += m.y + h * 0.02
    if detail:
      m = self.text("body", detail, w / 2, y, MUTED, center=True, max_w=w - 2 * margin)
      y += m.y
    y += h * (0.03 if self.small else 0.045)

    # progress bar
    bar_h = 8 if self.small else 26
    bar_w = w - 2 * margin
    bar = rl.Rectangle(margin, y, bar_w, bar_h)
    rl.draw_rectangle_rounded(bar, 1.0, 12, rl.Color(*TRACK))
    if pct is not None:
      fill = max(bar_h, bar_w * pct / 100.0)
      rl.draw_rectangle_rounded(rl.Rectangle(margin, y, fill, bar_h), 1.0, 12, rl.Color(*ACCENT))
    else:  # unknown total: smooth sweep so the screen visibly moves
      seg = bar_w * 0.22
      t = (now % 2.4) / 2.4
      x0 = margin + (bar_w + seg) * (0.5 - 0.5 * math.cos(t * math.pi * 2)) - seg
      a, b = max(margin, x0), min(margin + bar_w, x0 + seg)
      if b > a:
        rl.draw_rectangle_rounded(rl.Rectangle(a, y, b - a, bar_h), 1.0, 12, rl.Color(*ACCENT2))
    y += bar_h + h * 0.025
    left = f"{pct:.0f}%" if pct is not None else "working" + "." * (1 + int(now * 2) % 3)
    self.text("mono", left, margin, y, FG)
    right = f"elapsed {fmt_elapsed(elapsed)}"
    mr = self.rl.measure_text_ex(self.fonts["mono"], right, self.fonts["mono_size"], 0)
    self.text("mono", right, margin + bar_w - mr.x, y, MUTED)

    # reassurance note pinned to the bottom (the launcher can override it per stage)
    note = str(status.get("note") or (NOTE_SMALL if self.small else NOTE))
    self.text("note", note, w / 2, h - self.fonts["note_size"] * 1.8, MUTED, center=True, max_w=w - 2 * margin * 0.6)

  def wrap(self, key, s, max_w):
    rl = self.rl
    font, size = self.fonts[key], self.fonts[key + "_size"]
    lines, cur = [], ""
    for word in s.split():
      t = (cur + " " + word).strip()
      if cur and rl.measure_text_ex(font, t, size, 0).x > max_w:
        lines.append(cur)
        cur = word
      else:
        cur = t
    if cur:
      lines.append(cur)
    return lines

  def draw_prompt(self, title, body, bottom):
    """BogPilot logo, title and body above the stock Install / Connect to Wi-Fi buttons (which start at y=bottom)."""
    rl, w, h = self.rl, self.w, self.h
    rl.clear_background(rl.Color(*BG))
    band_h = bottom * 0.36
    if self.logo is not None:
      lw, lh = self.logo.width, self.logo.height
      scale = min(1.0, band_h * 0.85 / lw, band_h * 0.85 / lh)
      dw, dh = lw * scale, lh * scale
      rl.draw_texture_pro(self.logo, rl.Rectangle(0, 0, lw, lh), rl.Rectangle((w - dw) / 2, (band_h - dh) / 2 + bottom * 0.03, dw, dh),
                          rl.Vector2(0, 0), 0, rl.WHITE)
    margin = w * 0.08
    y = band_h + bottom * 0.05
    m = self.text("title", title, w / 2, y, FG, center=True, max_w=w - 2 * margin)
    y += m.y + bottom * 0.04
    line_h = self.fonts["body_size"] * 1.25
    for line in self.wrap("body", body, w - 2 * margin):
      if y + line_h > bottom - 10:
        break
      self.text("body", line, w / 2, y, MUTED, center=True)
      y += line_h

  def unload(self):
    rl = self.rl
    try:
      if self.logo is not None:
        rl.unload_texture(self.logo)
      for k, v in self.fonts.items():
        if not k.endswith("_size") and v is not None and getattr(v, "texture", None) is not None and v.texture.id:
          if v.texture.id != rl.get_font_default().texture.id:
            rl.unload_font(v)
    except Exception:
      pass


def snapshot(out_path, status, width, height):
  """Render one frame offscreen to a PNG (review previews only)."""
  import pyray as rl
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  rl.init_window(width, height, "BogPilot status preview")
  scr = StatusScreen(rl, width, height)
  target = rl.load_render_texture(width, height)
  rl.begin_texture_mode(target)
  if status.get("_prompt"):
    # buttons here are a drawn approximation for previews; on the device they are AGNOS's own Install / Wi-Fi buttons
    margin, bh = 50, 160
    top = height - margin - bh
    scr.draw_prompt(status.get("stage", ""), status.get("detail", ""), top - 20)
    bw = (width - margin * 3) // 2
    for i, (label, col) in enumerate((("Connect to Wi-Fi", (51, 51, 51, 255)), ("Install", (70, 91, 234, 255)))):
      x = margin + i * (bw + margin)
      rl.draw_rectangle_rounded(rl.Rectangle(x, top, bw, bh), 0.25, 10, rl.Color(*col))
      scr.text("mono", label, x + bw / 2, top + (bh - scr.fonts["mono_size"]) / 2, FG, center=True)
  else:
    scr.draw(status, float(status.get("_now", time.time())))
    if status.get("_reboot"):  # drawn approximation of AGNOS's own Reboot button, previews only
      rl.draw_rectangle_rounded(rl.Rectangle(150, height - 210, 400, 160), 0.25, 10, rl.Color(51, 51, 51, 255))
      scr.text("mono", "Reboot", 350, height - 210 + (160 - scr.fonts["mono_size"]) / 2, FG, center=True)
  rl.end_texture_mode()
  img = rl.load_image_from_texture(target.texture)
  rl.image_flip_vertical(img)
  rl.export_image(img, out_path)
  rl.unload_image(img)
  rl.unload_render_texture(target)
  scr.unload()
  rl.close_window()


def main():
  signal.signal(signal.SIGTERM, _on_term)
  signal.signal(signal.SIGINT, _on_term)
  if len(sys.argv) >= 2 and sys.argv[1] == "--snapshot":
    out = sys.argv[2]
    st = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    small = st.pop("_small", False)
    snapshot(out, st, 536 if small else 2160, 240 if small else 1080)
    return 0

  import pyray as rl  # AGNOS system pyray picks the right backend (magic DRM or Weston)
  parent = os.getppid()
  t0 = time.monotonic()
  big = big_ui()
  w, h = (2160, 1080) if big else (536, 240)
  rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
  rl.init_window(w, h, "BogPilot setup")
  if rl.get_screen_width() > 0:
    w, h = rl.get_screen_width(), rl.get_screen_height()
  rl.set_target_fps(30)
  scr = StatusScreen(rl, w, h)
  last_read = 0.0
  status = {}
  ready_written = False
  try:
    while not _stop:
      now = time.time()
      if now - last_read > 0.25:
        status = read_status()
        last_read = now
      if status.get("stage") == "done":
        break
      if time.monotonic() - t0 > MAX_LIFETIME_S:
        break
      upd = status.get("updated")
      if isinstance(upd, (int, float)) and now - upd > STALE_S:
        break
      if parent != 1 and os.getppid() != parent:  # launcher gone
        break
      rl.begin_drawing()
      scr.draw(status, now)
      rl.end_drawing()
      if not ready_written:
        ready_written = True
        try:
          with open(READY_FILE, "w") as f:
            f.write(str(os.getpid()))
        except Exception:
          pass
  finally:
    try:
      os.unlink(READY_FILE)
    except Exception:
      pass
    scr.unload()
    rl.close_window()  # releases the DRM fd / Wayland surface before the UI starts
  return 0


if __name__ == "__main__":
  try:
    sys.exit(main())
  except Exception:
    sys.exit(0)  # never surface an error from a cosmetic screen
