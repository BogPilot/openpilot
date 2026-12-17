"""The launch-time AGNOS updater loop tries again without a limit and never returns to start openpilot."""
import os
import stat
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMA = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(COMMA, "../../../.."))
SCRIPT = os.path.join(COMMA, "c3_agnos_update.sh")


def _env(d, **extra):
  env = dict(os.environ, C3_AGNOS_RETRY_DELAY_S="0", C3_AGNOS_LONG_DELAY_S="0", C3_AGNOS_SCREEN_AFTER="5",
             C3_AGNOS_LOG_DIR=os.path.join(d, "log"), C3_SWAP_MARKER=os.path.join(d, "agnos_c3_swap_attempted"),
             C3_AGNOS_HOLD_SCREEN=os.path.join(d, "no_hold_screen.py"))
  for k in ("C3_AGNOS_TRY", "C3_AGNOS_TEST_MAX_TRIES", "C3_AGNOS_UPDATER_TRIES", "C3_AGNOS_HOLD"):
    env.pop(k, None)
  env.update(extra)
  return env


def _updater(d, body):
  path = os.path.join(d, "updater")
  with open(path, "w") as f:
    f.write("#!/usr/bin/env bash\n" + body)
  os.chmod(path, 0o755)
  return path


class TestUnboundedUpdaterLoop(unittest.TestCase):
  def run_script(self, exit_code, tries="12", marker=False):
    d = tempfile.mkdtemp(prefix="c3upd_")
    if marker:
      with open(os.path.join(d, "agnos_c3_swap_attempted"), "w") as f:
        f.write("2026-01-01T00:00:00+00:00\n")
    calls = os.path.join(d, "calls")
    updater = _updater(d, f'echo "$C3_AGNOS_TRY $@" >> "{calls}"\nexit {exit_code}\n')
    r = subprocess.run(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater],
                       env=_env(d, C3_AGNOS_TEST_MAX_TRIES=tries), capture_output=True, text=True, timeout=60)
    with open(calls) as f:
      lines = f.read().splitlines()
    log_dir = os.path.join(d, "log")
    logs = sorted(os.path.join(log_dir, x) for x in os.listdir(log_dir))
    return r, lines, logs, d

  def test_tries_go_past_the_old_limit_of_five(self):
    r, lines, logs, _ = self.run_script(1, tries="12")
    self.assertEqual(len(lines), 12)
    self.assertEqual([x.split()[0] for x in lines], [str(i) for i in range(1, 13)])
    self.assertEqual(lines[0].split()[1:], ["/x/agnos.py", "/x/agnos.json"])
    self.assertNotIn("stopped after", r.stdout)

  def test_runs_until_killed_without_the_test_hook(self):
    d = tempfile.mkdtemp(prefix="c3upd_")
    calls = os.path.join(d, "calls")
    updater = _updater(d, f'echo x >> "{calls}"\nexit 2\n')
    p = subprocess.Popen(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater], env=_env(d, C3_AGNOS_LONG_DELAY_S="0.05"),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
      deadline = time.monotonic() + 30
      n = 0
      while time.monotonic() < deadline:
        if os.path.exists(calls):
          with open(calls) as f:
            n = len(f.read().splitlines())
        if n >= 25:
          break
        time.sleep(0.1)
      self.assertGreaterEqual(n, 25)
      self.assertIsNone(p.poll(), "the loop never returns by itself")
    finally:
      p.kill()
      p.wait(timeout=10)

  def test_one_failure_log_per_run_with_a_line_per_try(self):
    r, _, logs, _ = self.run_script(1, tries="9")
    self.assertEqual(len(logs), 1, logs)
    with open(logs[0]) as f:
      logged = f.read()
    self.assertEqual(logged.count(" exited with 1 (update)"), 9)
    self.assertIn("/VERSION:", logged)
    self.assertEqual(logged.count("tried again every 0 s until it succeeds"), 1)  # the message once, not per try

  def test_message_without_recorded_swap(self):
    r, _, logs, _ = self.run_script(1, tries="6")
    with open(logs[0]) as f:
      logged = f.read()
    for text in (r.stdout, logged):
      self.assertIn("the device stays on its current slot and BogPilot is not started", text)
      self.assertIn("tried again every 0 s until it succeeds, and a power-cycle also runs it again", text)
      self.assertIn("flash.comma.ai", text)
      self.assertNotIn("already tried", text)
      self.assertNotIn("12.8", text)
    self.assertNotIn("not finished after 4 tries", r.stdout)  # the message starts with the long waits
    self.assertIn("not finished after 5 tries", r.stdout)

  def test_message_after_recorded_swap_names_the_three_ways_out(self):
    r, lines, logs, d = self.run_script(2, tries="6", marker=True)
    self.assertEqual(len(lines), 6)  # refused tries are still repeated, so removing the record needs no reboot
    with open(logs[0]) as f:
      logged = f.read()
    for text in (r.stdout, logged):
      self.assertIn("a swap to the new agnos was already tried", text.lower())
      self.assertIn("A reboot or power-cycle does not clear this", text)
      self.assertIn("the first try after the record is gone runs the update", text)
      self.assertIn("read the run logs", text)
      self.assertIn("remove " + os.path.join(d, "agnos_c3_swap_attempted") + " by hand", text)
      self.assertIn("factory reset, which wipes /data and the record", text)
      self.assertIn("flash.comma.ai back to stock", text)
      self.assertNotIn("power-cycle also runs it again", text)
      self.assertNotIn("12.8", text)

  def test_updater_returning_zero_is_tried_again(self):
    # a finished update reboots inside the updater, so a return is never success
    r, lines, _, _ = self.run_script(0, tries="3")
    self.assertEqual((r.returncode, len(lines)), (1, 3))

  def test_waits_short_then_long(self):
    d = tempfile.mkdtemp(prefix="c3upd_")
    stamps = os.path.join(d, "stamps")
    updater = _updater(d, f'/usr/bin/python3 -c "import time; print(time.time())" >> "{stamps}"\nexit 1\n')
    subprocess.run(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater],
                   env=_env(d, C3_AGNOS_TEST_MAX_TRIES="4", C3_AGNOS_SCREEN_AFTER="2", C3_AGNOS_RETRY_DELAY_S="0",
                            C3_AGNOS_LONG_DELAY_S="1"), capture_output=True, text=True, timeout=60)
    with open(stamps) as f:
      t = [float(x) for x in f.read().split()]
    gaps = [b - a for a, b in zip(t, t[1:])]
    self.assertLess(gaps[0], 0.9)  # before SCREEN_AFTER: the short wait
    self.assertGreaterEqual(gaps[1], 0.95)  # from SCREEN_AFTER on: the long wait
    self.assertGreaterEqual(gaps[2], 0.95)

  def test_defaults(self):
    with open(SCRIPT) as f:
      src = f.read()
    self.assertIn('RETRY_DELAY_S="${C3_AGNOS_RETRY_DELAY_S:-10}"', src)
    self.assertIn('LONG_DELAY_S="${C3_AGNOS_LONG_DELAY_S:-300}"', src)
    self.assertIn('SCREEN_AFTER="${C3_AGNOS_SCREEN_AFTER:-5}"', src)
    self.assertIn('TEST_MAX_TRIES="${C3_AGNOS_TEST_MAX_TRIES:-}"', src)
    self.assertNotIn("UPDATER_TRIES", src)
    self.assertIn("while true; do", src)

  def test_hold_screen_is_stopped_before_the_next_try(self):
    d = tempfile.mkdtemp(prefix="c3upd_")
    bin_dir = os.path.join(d, "bin")
    os.mkdir(bin_dir)
    pid_file, seen = os.path.join(d, "screen_pid"), os.path.join(d, "seen")
    with open(os.path.join(bin_dir, "python3"), "w") as f:
      f.write("#!/usr/bin/env bash\n"
              'if [ "$1" = "-c" ]; then case "$2" in "import pyray") exit 0 ;; esac; exit 1; fi\n'
              f'echo $$ > "{pid_file}"\nexec sleep 30\n')
    os.chmod(os.path.join(bin_dir, "python3"), 0o755)
    screen = os.path.join(d, "screen.py")
    open(screen, "w").close()
    updater = _updater(d, f'if [ -f "{pid_file}" ]; then if kill -0 "$(cat "{pid_file}")" 2> /dev/null; then '
                          f'echo alive >> "{seen}"; else echo gone >> "{seen}"; fi; fi\nexit 1\n')
    env = _env(d, PATH=bin_dir + os.pathsep + os.environ["PATH"], C3_AGNOS_SCREEN_AFTER="1", C3_AGNOS_LONG_DELAY_S="1",
               C3_AGNOS_TEST_MAX_TRIES="3", C3_AGNOS_HOLD_SCREEN=screen)
    r = subprocess.run(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater], env=env, capture_output=True,
                       text=True, timeout=60)
    with open(seen) as f:
      self.assertEqual(f.read().split(), ["gone", "gone"])
    self.assertEqual(r.stdout.count("hold screen: started raylib (update"), 3)
    with open(pid_file) as f:
      last = int(f.read())
    time.sleep(0.2)
    with self.assertRaises(ProcessLookupError):
      os.kill(last, 0)  # the last screen is stopped too

  def test_script_is_executable(self):
    self.assertTrue(os.stat(SCRIPT).st_mode & stat.S_IXUSR)
    subprocess.run(["bash", "-n", SCRIPT], check=True)


class TestLaunchScript(unittest.TestCase):
  def test_launch_runs_the_loop_and_never_starts_openpilot_on_a_mismatch(self):
    with open(os.path.join(REPO, "launch_chffrplus.sh")) as f:
      text = f.read()
    subprocess.run(["bash", "-n", os.path.join(REPO, "launch_chffrplus.sh")], check=True)
    self.assertIn('c3_agnos_update.sh" "$AGNOS_PY" "$MANIFEST"', text)
    # only a --verify exit code of 0 may reboot
    self.assertIn('if "$AGNOS_PY" --verify "$MANIFEST"; then\n      sudo reboot', text)
    # if the loop ever returned, the launcher still waits instead of starting openpilot on a mismatched AGNOS
    i = text.index('c3_agnos_update.sh" "$AGNOS_PY" "$MANIFEST"')
    self.assertIn("while true; do sleep 60; done", text[i:i + 400])


if __name__ == "__main__":
  unittest.main()
