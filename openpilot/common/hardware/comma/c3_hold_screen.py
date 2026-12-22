#!/usr/bin/env python3
"""
comma 3 AGNOS hold screen. c3_agnos_update.sh keeps trying the AGNOS update without a limit; once the first tries have
failed it shows this screen during each wait between tries and stops it before the next try, so the tester sees why
the device has not started and the way out without SSH (SSH is turned on from a menu the device never reaches in this
state). It only draws text: it has no buttons, never touches the flash and never reboots. If it fails to start or
exits, the tries go on as before.

usage: c3_hold_screen.py <qt|raylib> <swap|update>
  raylib  pyray, picked first. Stock AGNOS 12.8 has no PyQt5; its /usr/local/venv pyray is built as a Wayland client
          and draws under weston, as comma's own /usr/comma/setup and /usr/comma/reset do on 12.8. On AGNOS 14 and
          newer it is the display path of updater_magic (openpilot/system/ui/tici_updater.py), without weston.
  qt      PyQt5 (Wayland client under weston, the same setup as agnos_progress.py), only when pyray does not import
  swap    a swap attempt is recorded (/data/log/agnos_c3_swap_attempted exists)
  update  no swap attempt is recorded

C3_HOLD_SCREEN_WESTON=1 is set by c3_agnos_update.sh when weston-ready is active.
C3_HOLD_SCREEN_SCREENSHOT=<file.png> is a test hook: render once at 2160x1080, save the image and exit.
"""
import os
import sys
import time

WIDTH, HEIGHT = 2160, 1080
FONT_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../selfdrive/assets/fonts"))

FLASH = ("The way back is flash.comma.ai: on a computer with your web browser, open flash.comma.ai and follow its steps to "
         "restore stock software. This erases the device.")
FOOTER = "Take a photo of this screen for your beta test report."

TEXT = {
  "swap": ("AGNOS update stopped", [
    "A swap to the new AGNOS was already tried, and the device is still on its previous AGNOS. "
    "BogPilot will not start, and every new swap is refused until that earlier attempt is cleared.",
    "A reboot or power-cycle does not clear this.",
    FLASH,
  ]),
  "update": ("AGNOS update did not finish", [
    "The device is still on its current AGNOS, and BogPilot will not start.",
    "The update is tried again by itself every few minutes until it succeeds. Keep the device powered and "
    "connected to the internet.",
    "A power-cycle also runs the update again: unplug the device, wait 10 seconds and plug it back in.",
    "To go back to stock instead, use flash.comma.ai: on a computer with your web browser, open flash.comma.ai and follow "
    "its steps. This erases the device.",
  ]),
}


def screen_text(kind):
  title, body = TEXT[kind]
  return title, list(body), FOOTER


def run_qt(kind, shot):
  os.environ.setdefault("XDG_RUNTIME_DIR", "/var/tmp/weston")
  os.environ.setdefault("QT_QPA_PLATFORM", "wayland")
  from PyQt5.QtCore import Qt, QTimer
  from PyQt5.QtGui import QFont, QFontDatabase
  from PyQt5.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

  app = QApplication(sys.argv[:1])
  for name in ("Inter-SemiBold.ttf", "Inter-Medium.ttf"):
    QFontDatabase.addApplicationFont(os.path.join(FONT_DIR, name))
  app.setFont(QFont("Inter"))
  title, body, footer = screen_text(kind)

  w = QWidget()
  w.setStyleSheet("""
    QWidget { background-color: black; color: white; font-family: Inter; }
    QLabel#brand { font-size: 55px; font-weight: 600; color: #8a8a8a; }
    QLabel#title { font-size: 90px; font-weight: 600; }
    QLabel#body { font-size: 52px; color: #dcdcdc; }
    QLabel#footer { font-size: 42px; color: #8a8a8a; }
  """)
  layout = QVBoxLayout(w)
  layout.setContentsMargins(120, 90, 120, 80)
  layout.setSpacing(34)
  for text, name in [("BogPilot", "brand"), (title, "title")] + [(p, "body") for p in body]:
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    layout.addWidget(label)
  layout.addStretch()
  label = QLabel(footer)
  label.setObjectName("footer")
  label.setWordWrap(True)
  layout.addWidget(label)

  if shot:
    w.resize(WIDTH, HEIGHT)
    return 0 if w.grab().save(shot) else 1

  parent = os.getppid()

  def poll():
    # leave if c3_agnos_update.sh is gone (killed or restarted); the next launch starts its own screen
    if os.getppid() != parent:
      app.quit()

  timer = QTimer(w)
  timer.timeout.connect(poll)
  timer.start(1000)
  w.setCursor(Qt.BlankCursor)
  w.showFullScreen()
  return app.exec_()


def _wrap(rl, font, text, size, width):
  lines, line = [], ""
  for word in text.split():
    test = (line + " " + word).strip()
    if line and rl.measure_text_ex(font, test, size, 0).x > width:
      lines.append(line)
      line = word
    else:
      line = test
  if line:
    lines.append(line)
  return lines


def run_raylib(kind, shot):
  if os.environ.get("C3_HOLD_SCREEN_WESTON") == "1":
    # the Wayland raylib of AGNOS 12.8 finds weston's socket here (/etc/profile sets the same); a value already set
    # wins, and without weston (AGNOS 14 and newer, display from magic) nothing is set
    os.environ.setdefault("XDG_RUNTIME_DIR", "/var/tmp/weston")
  import pyray as rl

  rl.set_trace_log_level(rl.TraceLogLevel.LOG_WARNING)
  if shot:
    rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  else:
    rl.set_config_flags(rl.ConfigFlags.FLAG_MSAA_4X_HINT)
  rl.init_window(WIDTH, HEIGHT, "AGNOS update")
  rl.set_target_fps(10)

  def font(name, size):
    path = os.path.join(FONT_DIR, name)
    f = rl.load_font_ex(path, size, None, 0) if os.path.isfile(path) else None
    if f is None or f.glyphCount == 0:
      f = rl.get_font_default()
    return f

  title_f, body_f, small_f = font("Inter-SemiBold.ttf", 90), font("Inter-Medium.ttf", 52), font("Inter-Medium.ttf", 42)
  title, body, footer = screen_text(kind)
  grey, light = rl.Color(138, 138, 138, 255), rl.Color(220, 220, 220, 255)

  def draw(w, h):
    rl.clear_background(rl.BLACK)
    x, y, width = 120, 90, w - 240
    rl.draw_text_ex(title_f, "BogPilot", rl.Vector2(x, y), 55, 0, grey)
    y += 55 + 34
    for line in _wrap(rl, title_f, title, 90, width):
      rl.draw_text_ex(title_f, line, rl.Vector2(x, y), 90, 0, rl.WHITE)
      y += 100
    y += 30
    for p in body:
      for line in _wrap(rl, body_f, p, 52, width):
        rl.draw_text_ex(body_f, line, rl.Vector2(x, y), 52, 0, light)
        y += 64
      y += 30
    fy = h - 80 - 42
    rl.draw_text_ex(small_f, footer, rl.Vector2(x, max(fy, y)), 42, 0, grey)

  if shot:
    target = rl.load_render_texture(WIDTH, HEIGHT)
    rl.begin_drawing()
    rl.begin_texture_mode(target)
    draw(WIDTH, HEIGHT)
    rl.end_texture_mode()
    rl.end_drawing()
    img = rl.load_image_from_texture(target.texture)
    rl.image_flip_vertical(img)
    ok = rl.export_image(img, shot)
    rl.close_window()
    return 0 if ok else 1

  parent = os.getppid()
  last = time.monotonic()
  while not rl.window_should_close():
    if time.monotonic() - last > 1.0:
      last = time.monotonic()
      if os.getppid() != parent:
        break
    rl.begin_drawing()
    draw(rl.get_screen_width(), rl.get_screen_height())
    rl.end_drawing()
  rl.close_window()
  return 0


def main(argv):
  if len(argv) != 3 or argv[1] not in ("qt", "raylib") or argv[2] not in TEXT:
    print("usage: c3_hold_screen.py <qt|raylib> <swap|update>", file=sys.stderr)
    return 2
  shot = os.environ.get("C3_HOLD_SCREEN_SCREENSHOT")
  return run_qt(argv[2], shot) if argv[1] == "qt" else run_raylib(argv[2], shot)


if __name__ == "__main__":
  sys.exit(main(sys.argv))
