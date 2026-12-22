"""The comma 3 AGNOS hold screen: its text, how c3_agnos_update.sh picks and starts it, and that the tries go on."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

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
    self.assertIn("a computer with your web browser", text)
    self.assertNotIn("Chrome", text)
    self.assertNotIn("power-cycle also runs the update again", text)
    self.assertIn("every new swap is refused until that earlier attempt is cleared", text)
    self.assertNotIn("will not run again by itself", text)

  def test_update_text(self):
    text = _all_text("update")
    self.assertEqual(hold.screen_text("update")[0], "AGNOS update did not finish")
    self.assertIn("tried again by itself every few minutes until it succeeds", text)
    self.assertIn("A power-cycle also runs the update again", text)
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
    self.weston_env = os.path.join(d, "weston_env")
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
              f'echo "w=$C3_HOLD_SCREEN_WESTON" >> "{self.weston_env}"\n'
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
    # hold=True: the real loop without a stop; else one try, which shows the screen once. One-second waits, so a stub
    # screen has time to record its arguments before the script stops it.
    env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], C3_AGNOS_SCREEN_AFTER="1",
               C3_AGNOS_RETRY_DELAY_S="0", C3_AGNOS_LONG_DELAY_S="1", C3_AGNOS_LOG_DIR=self.log_dir,
               C3_SWAP_MARKER=swap_marker, C3_AGNOS_HOLD_SCREEN=SCREEN if screen else os.path.join(d, "missing.py"))
    env.pop("C3_AGNOS_TEST_MAX_TRIES", None)
    if not hold:
      env["C3_AGNOS_TEST_MAX_TRIES"] = "1"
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

  def weston_flags(self):
    with open(self.weston_env) as f:
      return f.read().split()

  def test_weston_with_pyray_uses_raylib(self):
    # stock AGNOS 12.8: weston, pyray in /usr/local/venv, no PyQt5; raylib wins even when PyQt5 is there too
    for qt in (False, True):
      r = self.run_script(weston=True, qt=qt, pyray=True)
      self.assertEqual(r.returncode, 1)
      self.assertEqual(self.screen_args(), [[SCREEN, "raylib", "update"]], qt)
      self.assertEqual(self.weston_flags(), ["w=1"])
      self.assertIn("hold screen: started raylib (update, weston=1)", r.stdout)

  def test_weston_without_pyray_uses_pyqt5(self):
    r = self.run_script(weston=True, qt=True, pyray=False)
    self.assertEqual(self.screen_args(), [[SCREEN, "qt", "update"]])
    self.assertEqual(self.weston_flags(), ["w=1"])
    self.assertIn("hold screen: started qt (update, weston=1)", r.stdout)

  def test_no_weston_prefers_pyray(self):
    self.run_script(weston=False, qt=True, pyray=True, marker=True)
    self.assertEqual(self.screen_args(), [[SCREEN, "raylib", "swap"]])
    self.assertEqual(self.weston_flags(), ["w=0"])

  def test_no_weston_no_pyray_uses_pyqt5(self):
    self.run_script(weston=False, qt=True, pyray=False, marker=True)
    self.assertEqual(self.screen_args(), [[SCREEN, "qt", "swap"]])

  def test_no_toolkit_keeps_logs_only(self):
    for weston in (True, False):
      r = self.run_script(weston=weston, qt=False, pyray=False)
      self.assertEqual(r.returncode, 1)
      self.assertEqual(self.screen_args(), [], weston)
      self.assertIn("neither pyray nor PyQt5 imports, the hold message is in the logs only", r.stdout)
      self.assertIn("not finished after 1 tries", r.stdout)

  def test_missing_screen_keeps_logs_only(self):
    r = self.run_script(qt=True, screen=False)
    self.assertEqual(r.returncode, 1)
    self.assertEqual(self.screen_args(), [])
    self.assertIn("not found, the hold message is in the logs only", r.stdout)

  def test_screen_failing_to_start_and_the_tries_go_on(self):
    for weston, qt, pyray, backend in ((False, False, True, "raylib"), (True, True, True, "raylib"),
                                       (True, True, False, "qt")):
      p = self.run_script(weston=weston, qt=qt, pyray=pyray, marker=True, screen_rc=1, hold=True)
      try:
        self.assertEqual(self.screen_args()[0], [SCREEN, backend, "swap"], (weston, backend))
        time.sleep(3.5)
        self.assertIsNone(p.poll(), "the loop never stops by itself")
        with open(self.updater_calls) as f:
          tries = len(f.read().splitlines())
        self.assertGreaterEqual(tries, 2, "the update is tried again after a wait")
        self.assertGreaterEqual(len(self.screen_args()), 2, "the screen is shown again in each wait")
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


class _StopBeforeDrawing(Exception):
  pass


def _fake_pyray():
  # stands in for pyray so run_raylib stops at its first raylib call, after the environment is set
  mod = types.ModuleType("pyray")

  def getattr_(name):
    raise _StopBeforeDrawing(name)
  mod.__getattr__ = getattr_
  return mod


class TestRaylibEnvironment(unittest.TestCase):
  def run_raylib_env(self, env):
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.dict(sys.modules, {"pyray": _fake_pyray()}):
      with self.assertRaises(_StopBeforeDrawing):
        hold.run_raylib("swap", None)
      return os.environ.get("XDG_RUNTIME_DIR")

  def test_weston_sets_the_weston_runtime_dir(self):
    self.assertEqual(self.run_raylib_env({"C3_HOLD_SCREEN_WESTON": "1"}), "/var/tmp/weston")

  def test_weston_keeps_a_runtime_dir_already_set(self):
    self.assertEqual(self.run_raylib_env({"C3_HOLD_SCREEN_WESTON": "1", "XDG_RUNTIME_DIR": "/run/x"}), "/run/x")

  def test_without_weston_nothing_is_set(self):
    # AGNOS 14 and newer: no weston, raylib gets the display from magic
    self.assertIsNone(self.run_raylib_env({"C3_HOLD_SCREEN_WESTON": "0"}))
    self.assertIsNone(self.run_raylib_env({}))


if __name__ == "__main__":
  unittest.main()
