#!/usr/bin/env python3
"""BogPilot AGNOS update screen for the 0.9.7 line: AGNOS's own Install / Wi-Fi flow, BogPilot progress.

launch_chffrplus.sh runs this when the device's AGNOS is not the one this branch pins (for example 19.9
from the 0.11.2 branches) and the pinned AGNOS is not already on the other slot.

How it stays safe:
- It loads AGNOS's own updater (the /usr/comma/updater app that magic would start for the stock path) and
  subclasses its Updater. The prompt buttons, the Connect to Wi-Fi screen, the Install tap, starting the
  update, rebooting on success and the Reboot button on failure are all AGNOS's own code. Nothing is
  downloaded until Install is tapped.
- BogPilot only changes the drawing: the logo and an explanation above the stock buttons, and the
  progress screen (stage, overall percent, elapsed time) once Install is tapped. Any drawing error falls
  back to the stock drawing for that frame.
- On Install, AGNOS's code runs bogpilot_agnos_progress.py --swap <manifest>, which runs the stock
  "agnos.py --swap <manifest>" and only reads its output.
- If AGNOS's updater app is missing or not the expected shape (anything other than the AGNOS 19.x app),
  this exits with code 10 before drawing anything, and the launcher runs the stock updater unchanged.
  If it ever exits after drawing, it stops the update process first; the launcher then runs the stock
  updater, which resumes the update from where it stopped.

usage: bogpilot_agnos_updater.py <helper> <manifest>   (environment from launch_chffrplus.sh)
"""
import os
import sys
import time

EXIT_UNSUPPORTED = 10
ZIPAPP = os.environ.get("BOGPILOT_AGNOS_UPDATER_APP", "/usr/comma/updater")
HERE = os.path.dirname(os.path.abspath(__file__))

import bogpilot_status  # noqa: E402  (standard library only; this repo's drawing code)


def load_stock():
  """Import AGNOS's updater app without this repo's own 'openpilot' package shadowing it."""
  if not os.path.isfile(ZIPAPP):
    return None
  sys.path[:] = [p for p in sys.path if not os.path.isdir(os.path.join(p or ".", "openpilot"))]
  sys.path.insert(0, ZIPAPP)
  for k in [k for k in sys.modules if k == "openpilot" or k.startswith("openpilot.")]:
    del sys.modules[k]
  import openpilot.system.ui.tici_updater as tu
  from openpilot.system.ui.lib.application import gui_app
  need = ("render_prompt_screen", "render_progress_screen", "render_wifi_screen", "install_update", "_run_update_process", "_render")
  if not all(hasattr(tu.Updater, n) for n in need):
    return None
  if not hasattr(tu, "Screen") or not hasattr(tu.Screen, "PROGRESS") or not hasattr(gui_app, "push_widget"):
    return None
  if hasattr(gui_app, "big_ui") and not gui_app.big_ui():
    return None  # 0.9.7 is comma 3 / 3X only
  return tu, gui_app


def make_updater_class(tu, rl):
  class BogPilotUpdater(tu.Updater):
    def __init__(self, helper, manifest):
      super().__init__(helper, manifest)
      self._bp_screen = None
      self._bp_target = os.environ.get("BOGPILOT_AGNOS_VERSION", "")
      try:
        with open("/VERSION") as f:
          self._bp_current = f.read().strip()
      except Exception:
        self._bp_current = "?"

    def _bp(self, rect):
      w, h = int(rect.width), int(rect.height)
      if self._bp_screen is None or (self._bp_screen.w, self._bp_screen.h) != (w, h):
        self._bp_screen = bogpilot_status.StatusScreen(rl, w, h)
      return self._bp_screen

    def render_prompt_screen(self, rect):
      try:
        top = rect.height - tu.MARGIN - tu.BUTTON_HEIGHT
        title = "BogPilot 0.9.7 needs AGNOS %s" % self._bp_target
        body = ("This device has AGNOS %s. Tap Install to download about 1 GB and move to AGNOS %s; it takes "
                "10-30 minutes, then the device restarts into BogPilot 0.9.7. Connect to Wi-Fi first for the "
                "fastest update. Keep the device powered until BogPilot starts.") % (self._bp_current, self._bp_target)
        self._bp(rect).draw_prompt(title, body, top - 20)
        button_width = (rect.width - tu.MARGIN * 3) // 2
        self._wifi_button.render(rl.Rectangle(tu.MARGIN, top, button_width, tu.BUTTON_HEIGHT))
        self._install_button.render(rl.Rectangle(tu.MARGIN * 2 + button_width, top, button_width, tu.BUTTON_HEIGHT))
      except Exception:
        super().render_prompt_screen(rect)

    def render_progress_screen(self, rect):
      try:
        st = bogpilot_status.read_status()
        if not st:
          st = {"stage": self.progress_text, "detail": "", "percent": None}
        if self.show_reboot_button:
          st = dict(st, stage="AGNOS update didn't finish",
                    detail="Tap Reboot to try again - this device still starts its current system", note=" ")
        self._bp(rect).draw(st, time.time())
        if self.show_reboot_button:
          self._reboot_button.render(rl.Rectangle(tu.MARGIN + 100, rect.height - tu.MARGIN - tu.BUTTON_HEIGHT,
                                                  tu.BUTTON_WIDTH, tu.BUTTON_HEIGHT))
      except Exception:
        super().render_progress_screen(rect)

  return BogPilotUpdater


def stop_update(updater):
  proc = getattr(updater, "process", None) if updater is not None else None
  if proc is not None and proc.poll() is None:
    try:
      proc.terminate()
      proc.wait(timeout=20)
    except Exception:
      try:
        proc.kill()
      except Exception:
        pass


def main(argv):
  if len(argv) != 3:
    print("usage: bogpilot_agnos_updater.py <helper> <manifest>", file=sys.stderr)
    return 2
  helper, manifest = argv[1], argv[2]
  try:
    loaded = load_stock()
  except Exception:
    loaded = None
  if loaded is None:
    return EXIT_UNSUPPORTED
  tu, gui_app = loaded
  import pyray as rl
  updater = None
  try:
    gui_app.init_window("System Update")
    updater = make_updater_class(tu, rl)(helper, manifest)
    gui_app.push_widget(updater)
    for _ in gui_app.render():
      pass
  finally:
    stop_update(updater)
    try:
      gui_app.close()
    except Exception:
      pass
  return 1


if __name__ == "__main__":
  try:
    sys.exit(main(sys.argv))
  except SystemExit:
    raise
  except Exception:
    sys.exit(1)
