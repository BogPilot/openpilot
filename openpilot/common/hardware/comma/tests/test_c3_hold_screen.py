"""The comma 3 AGNOS hold screen: its text, how c3_agnos_update.sh picks and starts it, and that the hold holds."""
import importlib.util
import os
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMA = os.path.dirname(HERE)
SCRIPT = os.path.join(COMMA, "c3_agnos_update.sh")
SCREEN = os.path.join(COMMA, "c3_hold_screen.py")

spec = importlib.util.spec_from_file_location("c3_hold_screen", SCREEN)
hold = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hold)


def _all_text(kind):
  title, body, footer = hold.screen_text(kind)
  return "\n".join([title, *body, footer])


def _has(module):
  return importlib.util.find_spec(module) is not None


class TestHoldScreenText(unittest.TestCase):
  def test_swap_text(self):
    text = _all_text("swap")
    self.assertEqual(hold.screen_text("swap")[0], "AGNOS update stopped")
    self.assertIn("A reboot or power-cycle does not clear this.", text)
    self.assertIn("flash.comma.ai", text)
    self.assertIn("a computer with Chrome", text)
    self.assertNotIn("power-cycle runs the update again", text)

  def test_update_text(self):
    text = _all_text("update")
    self.assertEqual(hold.screen_text("update")[0], "AGNOS update did not finish")
    self.assertIn("A power-cycle runs the update again", text)
    self.assertIn("flash.comma.ai", text)
    self.assertNotIn("does not clear", text)

  def test_no_step_the_tester_cannot_take(self):
    # no SSH during this hold, Settings is not reachable, and testers are not told to pre-flash 12.8
    for kind in ("swap", "update"):
      low = _all_text(kind).lower()
      for word in ("ssh", "factory reset", "settings", "12.8", "remove", "agnos_c3_swap_attempted", "/data"):
        self.assertNotIn(word, low, (kind, word))

  def test_screen_only_draws(self):
    with open(SCREEN) as f:
      src = f.read()
    for word in ("subprocess", "os.system", "os.exec", "HARDWARE", "abctl", "agnos.py", "sudo", "unlink", "remove("):
      self.assertNotIn(word, src, word)
    self.assertTrue(os.access(SCREEN, os.X_OK))

  def test_usage(self):
    for args in ([], ["qt"], ["gtk", "swap"], ["qt", "other"]):
      r = subprocess.run(["python3", SCREEN, *args], capture_output=True, text=True, timeout=30)
      self.assertEqual(r.returncode, 2, args)


@unittest.skipUnless(_has("PyQt5"), "PyQt5 not installed")
class TestQtRender(unittest.TestCase):
  def test_renders_offscreen(self):
    d = tempfile.mkdtemp(prefix="c3hold_")
    for kind in ("swap", "update"):
      shot = os.path.join(d, f"qt_{kind}.png")
      env = dict(os.environ, QT_QPA_PLATFORM="offscreen", C3_HOLD_SCREEN_SCREENSHOT=shot)
      subprocess.run(["python3", SCREEN, "qt", kind], env=env, check=True, capture_output=True, timeout=60)
      self.assertGreater(os.path.getsize(shot), 10000)


@unittest.skipUnless(_has("pyray"), "pyray not installed")
class TestRaylibRender(unittest.TestCase):
  def test_renders_hidden_window(self):
    d = tempfile.mkdtemp(prefix="c3hold_")
    for kind in ("swap", "update"):
      shot = os.path.join(d, f"raylib_{kind}.png")
      env = dict(os.environ, C3_HOLD_SCREEN_SCREENSHOT=shot)
      r = subprocess.run(["python3", SCREEN, "raylib", kind], env=env, capture_output=True, timeout=60)
      if r.returncode != 0 and not os.path.exists(shot):
        self.skipTest("no window system for raylib here")
      self.assertGreater(os.path.getsize(shot), 10000)


class TestHoldScreenLaunch(unittest.TestCase):
  """c3_agnos_update.sh with stub systemctl and python3 on PATH."""

  def run_script(self, weston=False, qt=False, pyray=False, marker=False, screen_rc=0, hold=False, screen=True):
    d = tempfile.mkdtemp(prefix="c3hold_")
    bin_dir = os.path.join(d, "bin")
    os.mkdir(bin_dir)
    self.screen_calls = os.path.join(d, "screen_calls")
    with open(os.path.join(bin_dir, "systemctl"), "w") as f:
      f.write(f"#!/usr/bin/env bash\nexit {0 if weston else 3}\n")
    with open(os.path.join(bin_dir, "python3"), "w") as f:
      f.write("#!/usr/bin/env bash\n"
              'if [ "$1" = "-c" ]; then\n'
              '  case "$2" in\n'
              f'    "import PyQt5.QtWidgets") exit {0 if qt else 1} ;;\n'
              f'    "import pyray") exit {0 if pyray else 1} ;;\n'
              '  esac\n'
              '  exit 1\n'
              'fi\n'
              f'echo "$@" >> "{self.screen_calls}"\n'
              f'exit {screen_rc}\n')
    for name in ("systemctl", "python3"):
      os.chmod(os.path.join(bin_dir, name), 0o755)
    self.updater_calls = os.path.join(d, "updater_calls")
    updater = os.path.join(d, "updater")
    with open(updater, "w") as f:
      f.write(f'#!/usr/bin/env bash\necho x >> "{self.updater_calls}"\nexit 1\n')
    os.chmod(updater, 0o755)
    swap_marker = os.path.join(d, "agnos_c3_swap_attempted")
    if marker:
      with open(swap_marker, "w") as f:
        f.write("2026-01-01T00:00:00+00:00\n")
    self.log_dir = os.path.join(d, "log")
    env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], C3_AGNOS_UPDATER_TRIES="3",
               C3_AGNOS_RETRY_DELAY_S="0", C3_AGNOS_LOG_DIR=self.log_dir, C3_AGNOS_HOLD="1" if hold else "0",
               C3_SWAP_MARKER=swap_marker, C3_AGNOS_HOLD_SCREEN=SCREEN if screen else os.path.join(d, "missing.py"))
    args = ["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater]
    if hold:
      return subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)

  def screen_args(self):
    for _ in range(50):
      if os.path.exists(self.screen_calls):
        break
      time.sleep(0.1)
    if not os.path.exists(self.screen_calls):
      return []
    with open(self.screen_calls) as f:
      return [line.split() for line in f.read().splitlines()]

  def test_weston_with_pyqt5_uses_qt(self):
    r = self.run_script(weston=True, qt=True, pyray=True)
    self.assertEqual(r.returncode, 1)
    self.assertEqual(self.screen_args(), [[SCREEN, "qt", "update"]])
    self.assertIn("hold screen: started qt (update)", r.stdout)

  def test_weston_without_pyqt5_falls_to_pyray(self):
    self.run_script(weston=True, qt=False, pyray=True)
    self.assertEqual(self.screen_args(), [[SCREEN, "raylib", "update"]])

  def test_no_weston_prefers_pyray(self):
    self.run_script(weston=False, qt=True, pyray=True, marker=True)
    self.assertEqual(self.screen_args(), [[SCREEN, "raylib", "swap"]])

  def test_no_weston_no_pyray_uses_pyqt5(self):
    self.run_script(weston=False, qt=True, pyray=False, marker=True)
    self.assertEqual(self.screen_args(), [[SCREEN, "qt", "swap"]])

  def test_no_toolkit_keeps_logs_only(self):
    r = self.run_script(weston=True, qt=False, pyray=False)
    self.assertEqual(r.returncode, 1)
    self.assertEqual(self.screen_args(), [])
    self.assertIn("neither PyQt5 nor pyray imports, the hold message is in the logs only", r.stdout)
    self.assertIn("did not finish after 3 tries", r.stdout)

  def test_missing_screen_keeps_logs_only(self):
    r = self.run_script(qt=True, screen=False)
    self.assertEqual(r.returncode, 1)
    self.assertEqual(self.screen_args(), [])
    self.assertIn("not found, the hold message is in the logs only", r.stdout)

  def test_screen_failing_to_start_still_holds(self):
    p = self.run_script(pyray=True, marker=True, screen_rc=1, hold=True)
    try:
      self.assertEqual(self.screen_args(), [[SCREEN, "raylib", "swap"]])
      time.sleep(2)
      self.assertIsNone(p.poll(), "the hold must go on when the screen exits")
      with open(self.updater_calls) as f:
        self.assertEqual(len(f.read().splitlines()), 3, "no retry after the hold starts")
      self.assertEqual(len(self.screen_args()), 1, "the screen is started once")
    finally:
      p.kill()
      p.wait(timeout=10)
      p.stdout.close()

  def test_screen_log_next_to_the_failure_log(self):
    self.run_script(qt=True)
    self.screen_args()
    names = sorted(os.listdir(self.log_dir))
    self.assertEqual(len(names), 2, names)
    self.assertTrue(names[0].endswith(".log") and names[1] == names[0][:-4] + "_screen.log", names)


if __name__ == "__main__":
  unittest.main()
