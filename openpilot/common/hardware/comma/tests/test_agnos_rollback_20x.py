"""Tests for the AGNOS 20.x -> 19.9 rollback path: launch_chffrplus.sh agnos_init routing and the
BogPilot pure-pyray AGNOS progress screen (agnos_raylib_progress.py).

Runs with unittest (python3 -m unittest) and with pytest. The launcher tests run the real agnos_init
function from launch_chffrplus.sh in bash with stub programs (python3, sudo, abctl, the updater zipapp,
agnos.py, the progress screen) in a temporary folder, so no device, display or network is needed.
The screen tests check the source for raygui use, the progress parsing and the orientation logic; when
pyray can open a window (for example RAYLIB_BACKEND=headless on AGNOS 20.x) they also render frames.
"""
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMA = os.path.dirname(HERE)
ROOT = os.path.abspath(os.path.join(COMMA, "..", "..", "..", ".."))
LAUNCH = os.path.join(ROOT, "launch_chffrplus.sh")
SCREEN = os.path.join(COMMA, "agnos_raylib_progress.py")
MANIFEST = os.path.join(COMMA, "agnos.json")


def load_screen_module():
  spec = importlib.util.spec_from_file_location("agnos_raylib_progress", SCREEN)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  return mod


def write_exec(path, text):
  with open(path, "w") as f:
    f.write(text)
  os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ---------------------------------------------------------------- launch_chffrplus.sh routing

STUB_PYTHON = r'''#!/bin/bash
# stub python3: answers the launcher's import checks from $STUB_PYRAY and logs everything else
if [ "$1" = "-c" ]; then
  case "$2" in
    *"import pyray; pyray.GuiTextAlignment"*) [ "$STUB_PYRAY" = "raygui" ] && exit 0 || exit 1 ;;
    *"import pyray"*) [ "$STUB_PYRAY" = "none" ] && exit 1 || exit 0 ;;
    *"PyQt5"*) exit 1 ;;
  esac
fi
if [ "$1" = "$REAL_SCREEN" ]; then
  echo "SCREEN raylib" >> "$EVENTS"
  case "$STUB_SCREEN" in
    fastfail) exit 1 ;;
    slowfail) n=$(grep -c "SCREEN raylib" "$EVENTS"); [ "$n" -lt 3 ] && { sleep 11; exit 1; }; exit 0 ;;
    ok) exit 0 ;;
  esac
fi
echo "PYTHON $*" >> "$EVENTS"
exit 0
'''

STUB_SUDO = r'''#!/bin/bash
if [ "$1" = "reboot" ]; then
  echo "REBOOT" >> "$EVENTS"
  kill "$LAUNCHER_PID" 2> /dev/null
  exit 0
fi
exit 0
'''

STUB_UPDATER = r'''#!/bin/bash
echo "SCREEN zipapp" >> "$EVENTS"
case "$STUB_ZIPAPP" in
  fastfail) exit 1 ;;
  ok) exit 0 ;;
esac
exit 0
'''

STUB_AGNOS = r'''#!/bin/bash
if [ "$1" = "--verify" ]; then exit 1; fi
echo "HEADLESS agnos.py $*" >> "$EVENTS"
touch "$EVENTS.headless"
kill "$LAUNCHER_PID" 2> /dev/null
exit 0
'''


class LauncherCase(unittest.TestCase):
  def run_launcher(self, pyray, screen="ok", zipapp="ok", drop_screen=False, timeout=120):
    tmp = tempfile.mkdtemp(prefix="agnos_launch_")
    self.addCleanup(shutil.rmtree, tmp, True)
    repo = os.path.join(tmp, "repo")
    comma = os.path.join(repo, "openpilot", "common", "hardware", "comma")
    os.makedirs(comma)
    bindir = os.path.join(tmp, "bin")
    os.makedirs(bindir)
    events = os.path.join(tmp, "events.txt")
    open(events, "w").close()

    src = open(LAUNCH).read()
    m = re.search(r"\nfunction agnos_init \{\n.*?\n\}\n", src, re.S)
    self.assertIsNotNone(m, "agnos_init not found")
    func = m.group(0)
    version = os.path.join(tmp, "VERSION")
    with open(version, "w") as f:
      f.write("20.8\n")
    func = func.replace("$(< /VERSION)", f"$(< {version})")
    self.assertNotIn("< /VERSION>", func)
    with open(os.path.join(tmp, "harness.sh"), "w") as f:
      f.write("DIR=" + repo + "\nAGNOS_VERSION=19.9\n" + func + "\nagnos_init\n")

    write_exec(os.path.join(bindir, "python3"), STUB_PYTHON)
    write_exec(os.path.join(bindir, "sudo"), STUB_SUDO)
    for tool in ("abctl", "chgrp"):
      write_exec(os.path.join(bindir, tool), "#!/bin/bash\nexit 0\n")
    write_exec(os.path.join(comma, "updater"), STUB_UPDATER)
    write_exec(os.path.join(comma, "agnos.py"), STUB_AGNOS)
    if not drop_screen:
      shutil.copy(SCREEN, os.path.join(comma, "agnos_raylib_progress.py"))
    shutil.copy(MANIFEST, os.path.join(comma, "agnos.json"))

    env = dict(os.environ)
    env.update(PATH=bindir + ":" + env.get("PATH", ""), EVENTS=events, STUB_PYRAY=pyray,
               STUB_SCREEN=screen, STUB_ZIPAPP=zipapp,
               REAL_SCREEN=os.path.join(comma, "agnos_raylib_progress.py"))
    wrapper = os.path.join(tmp, "run.sh")
    with open(wrapper, "w") as f:
      f.write(f"export LAUNCHER_PID=$$\nexec bash {os.path.join(tmp, 'harness.sh')}\n")
    t0 = time.time()
    r = subprocess.run(["bash", wrapper], env=env, capture_output=True, text=True, timeout=timeout)
    ev = open(events).read()
    return ev, r.stdout + r.stderr, time.time() - t0


class TestLauncherRouting(LauncherCase):
  def test_199_pyray_with_raygui_uses_stock_zipapp(self):
    ev, out, _ = self.run_launcher("raygui", zipapp="ok")
    self.assertIn("SCREEN zipapp", ev, ev + out)
    self.assertNotIn("SCREEN raylib", ev, ev)
    self.assertNotIn("HEADLESS", ev, ev)
    self.assertIn("REBOOT", ev, ev)

  def test_20x_pyray_without_raygui_uses_new_screen(self):
    ev, out, _ = self.run_launcher("noraygui", screen="ok")
    self.assertIn("SCREEN raylib", ev, ev + out)
    self.assertNotIn("SCREEN zipapp", ev, ev)
    self.assertNotIn("HEADLESS", ev, ev)
    self.assertIn("REBOOT", ev, ev)

  def test_no_pyray_runs_headless(self):
    ev, out, _ = self.run_launcher("none")
    self.assertIn("HEADLESS agnos.py --swap", ev, ev + out)
    self.assertNotIn("SCREEN", ev, ev)

  def test_three_fast_screen_crashes_fall_back_to_headless(self):
    ev, out, dt = self.run_launcher("noraygui", screen="fastfail")
    self.assertEqual(ev.count("SCREEN raylib"), 3, ev + out)
    self.assertIn("strike 3/3", out, out)
    self.assertIn("HEADLESS agnos.py --swap", ev, ev)
    self.assertLess(ev.index("SCREEN raylib"), ev.index("HEADLESS"))
    # never busy-loops: 3 fast crashes with a 2 s pause after each take at least 6 s
    self.assertGreaterEqual(dt, 6.0, dt)

  def test_three_fast_zipapp_crashes_on_199_fall_back_to_headless(self):
    ev, out, dt = self.run_launcher("raygui", zipapp="fastfail")
    self.assertEqual(ev.count("SCREEN zipapp"), 3, ev + out)
    self.assertIn("HEADLESS", ev, ev)
    self.assertGreaterEqual(dt, 6.0, dt)

  def test_slow_screen_failure_is_retried_not_counted(self):
    # a screen that ran for a while and failed (for example no network) is tried again, not sent headless:
    # the stub fails slowly twice, then succeeds
    ev, out, _ = self.run_launcher("noraygui", screen="slowfail")
    self.assertEqual(ev.count("SCREEN raylib"), 3, ev + out)
    self.assertNotIn("HEADLESS", ev, ev + out)
    self.assertNotIn("strike", out, out)
    self.assertIn("REBOOT", ev, ev)

  def test_missing_screen_file_on_20x_runs_headless(self):
    ev, out, _ = self.run_launcher("noraygui", drop_screen=True)
    self.assertIn("HEADLESS", ev, ev + out)
    self.assertNotIn("SCREEN", ev, ev)


class TestLauncherSource(unittest.TestCase):
  def test_guard_checks_raygui(self):
    src = open(LAUNCH).read()
    self.assertIn('python3 -c "import pyray; pyray.GuiTextAlignment"', src)
    self.assertIn("agnos_raylib_progress.py", src)
    self.assertIn("AGNOS_UI_MAX_STRIKES=3", src)
    self.assertIn("AGNOS_UI_FAST_S=10", src)


# ---------------------------------------------------------------- progress screen

class TestScreenSource(unittest.TestCase):
  def test_no_raygui_references(self):
    src = open(SCREEN).read()
    hits = [line for line in src.splitlines() if re.search(r"\bGui[A-Z]\w*|\bgui_\w*", line)]
    self.assertEqual(hits, [], hits)

  def test_only_stdlib_and_pyray_imports(self):
    src = open(SCREEN).read()
    mods = set(re.findall(r"^\s*(?:import|from)\s+([\w.]+)", src, re.M))
    allowed = {"json", "os", "re", "signal", "subprocess", "sys", "threading", "time", "pyray"}
    self.assertTrue(mods <= allowed, mods - allowed)

  def test_no_frog_artwork(self):
    src = open(SCREEN).read().lower()
    self.assertNotIn("frog", src)
    self.assertIn("bogpilot", src)


class TestProgressParsing(unittest.TestCase):
  def setUp(self):
    self.m = load_screen_module()
    self.p = self.m.Progress(MANIFEST, "19.9")

  def test_manifest_partitions_loaded(self):
    self.assertIn("system", self.p.sizes)
    self.assertIn("boot", self.p.sizes)
    self.assertEqual(self.p.overall(), 0)

  def test_installing_lines_weighted_by_size(self):
    self.p.feed("Installing boot: 100")
    boot_only = self.p.overall()
    self.assertEqual(self.p.pct["boot"], 100)
    self.assertLess(boot_only, 10)  # boot is small next to the system image
    self.p.feed("Installing system: 50")
    self.assertGreater(self.p.overall(), 45)
    self.assertIn("system image", self.p.detail)
    self.assertEqual(self.p.stage, "Installing AGNOS 19.9...")

  def test_logging_lines(self):
    self.p.feed("INFO:root:Downloading and writing xbl")
    self.assertIn("bootloader", self.p.detail)
    self.p.feed("INFO:root:Already flashed xbl")
    self.assertEqual(self.p.pct["xbl"], 100)
    self.p.feed("INFO:root:Failed to download system, retrying (2)")
    self.assertIn("Waiting for network", self.p.detail)
    self.p.feed("WARNING:root:Verification succeeded. Swapping to slot 1")
    self.assertEqual(self.p.overall(), 100)
    self.assertTrue(self.p.done)

  def test_progress_never_goes_back_within_partition(self):
    self.p.feed("Installing system: 60")
    self.p.feed("Installing system: 10")
    self.assertEqual(self.p.pct["system"], 60)

  def test_unknown_lines_and_bad_manifest_are_ignored(self):
    before = (self.p.stage, self.p.detail, self.p.overall())
    for line in ("", "   ", "random noise", "Installing : x", "a:b:c"):
      self.p.feed(line)
    self.assertEqual((self.p.stage, self.p.detail, self.p.overall()), before)
    p = self.m.Progress("/nonexistent/manifest.json")
    p.feed("Installing system: 50")
    self.assertEqual(p.overall(), 0)

  def test_failure_lines(self):
    self.p.feed("INFO:root:Failed to flash system, aborting")
    self.assertTrue(self.p.failed)
    self.p.mark_failed()
    self.assertIn("did not finish", self.p.stage)

  def test_target_version_from_launch_env(self):
    self.assertEqual(self.m.read_target_version(), "19.9")


class TestOrientation(unittest.TestCase):
  def setUp(self):
    self.m = load_screen_module()

  def test_landscape_window_drawn_as_is(self):
    for w, h in ((2160, 1080), (536, 240)):
      self.assertEqual(self.m.choose_turn(w, h), 0)
      self.assertEqual(self.m.canvas_size(w, h, 0), (w, h))

  def test_portrait_window_turned_clockwise(self):
    self.assertEqual(self.m.choose_turn(1080, 2160), 90)
    self.assertEqual(self.m.canvas_size(1080, 2160, 90), (2160, 1080))

  def test_override(self):
    self.assertEqual(self.m.choose_turn(1080, 2160, "off"), 0)
    self.assertEqual(self.m.choose_turn(2160, 1080, "cw"), 90)
    self.assertEqual(self.m.choose_turn(2160, 1080, "ccw"), -90)
    self.assertEqual(self.m.choose_turn(1080, 2160, "bogus"), 90)

  def test_turned_destinations(self):
    self.assertEqual(self.m.turned_dest(1080, 2160, 90), ((1080, 0, 2160, 1080), 90))
    self.assertEqual(self.m.turned_dest(1080, 2160, -90), ((0, 2160, 2160, 1080), -90))
    self.assertEqual(self.m.turned_dest(2160, 1080, 0), ((0, 0, 2160, 1080), 0))

  def test_override_file_read(self):
    with tempfile.TemporaryDirectory() as d:
      p = os.path.join(d, "o")
      self.assertEqual(self.m.read_override(p), "")
      with open(p, "w") as f:
        f.write(" CW\n")
      self.assertEqual(self.m.read_override(p), "cw")


def pyray_window_works():
  code = "import pyray as rl; rl.init_window(64, 64, 'x'); rl.close_window()"
  try:
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
    return r.returncode == 0
  except Exception:
    return False


HAVE_WINDOW = importlib.util.find_spec("pyray") is not None and pyray_window_works()


@unittest.skipUnless(HAVE_WINDOW, "needs pyray with a usable window (RAYLIB_BACKEND=headless on AGNOS 20.x)")
class TestScreenRendering(unittest.TestCase):
  def render(self, w, h, turn, out):
    lines = os.path.join(os.path.dirname(out), "lines.txt")
    with open(lines, "w") as f:
      f.write("INFO:root:Downloading and writing system\nInstalling system: 42\n")
    r = subprocess.run([sys.executable, SCREEN, "--snapshot", out, MANIFEST, f"{w}x{h}", str(turn), lines],
                       capture_output=True, text=True, timeout=120)
    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    self.assertNotIn("AttributeError", r.stderr)

  def test_landscape_render(self):
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
      out = os.path.join(d, "l.png")
      self.render(2160, 1080, 0, out)
      im = Image.open(out).convert("RGB")
      colors = im.getcolors(10 ** 7)
      self.assertEqual(im.size, (2160, 1080))
      self.assertGreater(len(colors), 3)
      self.assertTrue(any(c == (46, 204, 113) for _, c in colors), "progress bar missing")

  def test_small_panel_render(self):
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
      out = os.path.join(d, "s.png")
      self.render(536, 240, 0, out)
      im = Image.open(out).convert("RGB")
      self.assertEqual(im.size, (536, 240))
      self.assertGreater(len(im.getcolors(10 ** 7)), 3)

  def test_portrait_render_is_landscape_turned_clockwise(self):
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
      land, port, ccw = (os.path.join(d, n) for n in ("l.png", "p.png", "c.png"))
      self.render(2160, 1080, 0, land)
      self.render(2160, 1080, 90, port)
      self.render(2160, 1080, -90, ccw)
      lim = Image.open(land).convert("RGB")
      pim = Image.open(port).convert("RGB")
      cim = Image.open(ccw).convert("RGB")
      self.assertEqual(pim.size, (1080, 2160))
      cw = lim.transpose(Image.Transpose.ROTATE_270)  # PIL rotates counter-clockwise: ROTATE_270 = clockwise
      ccwr = lim.transpose(Image.Transpose.ROTATE_90)

      def diff(a, b):
        pa, pb = a.load(), b.load()
        n = t = 0
        for y in range(0, a.height, 3):
          for x in range(0, a.width, 3):
            t += 1
            if pa[x, y] != pb[x, y]:
              n += 1
        return n / t
      self.assertLess(diff(pim, cw), 0.04)  # resampling differs slightly at edges
      self.assertGreater(diff(pim, ccwr), 0.05)
      self.assertLess(diff(cim, ccwr), 0.04)


FAKE_AGNOS = r'''#!/usr/bin/env python3
import sys, time
print("INFO:root:Target slot 1", file=sys.stderr, flush=True)
print("INFO:root:Downloading and writing boot", file=sys.stderr, flush=True)
for p in (0, 50, 100):
  print(f"Installing boot: {p}", flush=True)
  time.sleep(0.2)
print("INFO:root:Downloading and writing system", file=sys.stderr, flush=True)
for p in range(0, 101, 25):
  print(f"Installing system: {p}", flush=True)
  time.sleep(0.2)
mode = open(sys.argv[0] + ".mode").read().strip()
if mode == "fail":
  print("INFO:root:Failed to flash system, aborting", file=sys.stderr, flush=True)
  sys.exit(1)
print("WARNING:root:Verification succeeded. Swapping to slot 1", file=sys.stderr, flush=True)
sys.exit(0)
'''


class TestScreenRunsFlash(unittest.TestCase):
  def run_screen(self, mode):
    d = tempfile.mkdtemp(prefix="agnos_screen_")
    self.addCleanup(shutil.rmtree, d, True)
    fake = os.path.join(d, "agnos.py")
    write_exec(fake, FAKE_AGNOS)
    with open(fake + ".mode", "w") as f:
      f.write(mode)
    r = subprocess.run([sys.executable, SCREEN, fake, MANIFEST], capture_output=True, text=True, timeout=120)
    return r

  def test_success_returns_zero_even_without_display(self):
    # with or without a usable display, the flash runs and its result is returned
    r = self.run_screen("ok")
    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

  def test_failure_returns_nonzero(self):
    r = self.run_screen("fail")
    self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)

  def test_bad_arguments(self):
    r = subprocess.run([sys.executable, SCREEN], capture_output=True, text=True, timeout=30)
    self.assertEqual(r.returncode, 2)

  def test_missing_agnos_py_returns_nonzero(self):
    r = subprocess.run([sys.executable, SCREEN, "/nonexistent/agnos.py", MANIFEST], capture_output=True, text=True, timeout=30)
    self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
  unittest.main()
