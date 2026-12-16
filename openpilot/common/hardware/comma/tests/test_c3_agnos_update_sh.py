"""The launch-time AGNOS updater loop is bounded and holds instead of looping."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMA = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(COMMA, "../../../.."))
SCRIPT = os.path.join(COMMA, "c3_agnos_update.sh")


class TestBoundedUpdaterLoop(unittest.TestCase):
  def run_script(self, exit_code, tries="5", marker=False):
    d = tempfile.mkdtemp(prefix="c3upd_")
    swap_marker = os.path.join(d, "agnos_c3_swap_attempted")
    if marker:
      with open(swap_marker, "w") as f:
        f.write("2026-01-01T00:00:00+00:00\n")
    calls = os.path.join(d, "calls")
    updater = os.path.join(d, "updater")
    with open(updater, "w") as f:
      f.write(f'#!/usr/bin/env bash\necho "$@" >> "{calls}"\nexit {exit_code}\n')
    os.chmod(updater, 0o755)
    env = dict(os.environ, C3_AGNOS_UPDATER_TRIES=tries, C3_AGNOS_RETRY_DELAY_S="0",
               C3_AGNOS_LOG_DIR=os.path.join(d, "log"), C3_AGNOS_HOLD="0", C3_SWAP_MARKER=swap_marker,
               C3_AGNOS_HOLD_SCREEN=os.path.join(d, "no_hold_screen.py"))
    r = subprocess.run(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater], env=env,
                       capture_output=True, text=True, timeout=60)
    with open(calls) as f:
      n = len(f.read().splitlines())
    logs = [os.path.join(d, "log", x) for x in os.listdir(os.path.join(d, "log"))]
    return r, n, logs

  def test_failing_updater_runs_exactly_max_tries(self):
    r, n, logs = self.run_script(1)
    self.assertEqual(r.returncode, 1)
    self.assertEqual(n, 5)
    self.assertEqual(len(logs), 1)
    self.assertIn("did not finish after 5 tries", r.stdout)

  def test_hold_after_recorded_swap_names_the_three_ways_out(self):
    r, n, logs = self.run_script(2, marker=True)
    self.assertEqual((r.returncode, n, len(logs)), (1, 5, 1))
    with open(logs[0]) as f:
      logged = f.read()
    for text in (r.stdout, logged):
      self.assertIn("a swap to the new agnos was already tried", text.lower())
      self.assertIn("A reboot or power-cycle does not clear this", text)
      self.assertIn("read the run logs", text)
      self.assertIn("remove " + os.path.dirname(logs[0])[:-len("/log")] + "/agnos_c3_swap_attempted by hand", text)
      self.assertIn("factory reset, which wipes /data and the record", text)
      self.assertIn("flash.comma.ai back to stock", text)
      # a power-cycle is not a way out of a recorded swap, and testers are not told to pre-flash stock 12.8
      self.assertNotIn("Power-cycle to try again", text)
      self.assertNotIn("power-cycle runs the update again", text)
      self.assertNotIn("12.8", text)

  def test_hold_without_recorded_swap_allows_power_cycle(self):
    r, _, logs = self.run_script(1)
    with open(logs[0]) as f:
      logged = f.read()
    for text in (r.stdout, logged):
      self.assertIn("No swap attempt was recorded, so a power-cycle runs the update again", text)
      self.assertIn("flash.comma.ai", text)
      self.assertNotIn("already tried", text)
      self.assertNotIn("12.8", text)

  def test_updater_returning_zero_is_still_bounded(self):
    # a finished update reboots inside the updater, so a return is never success
    r, n, _ = self.run_script(0, tries="3")
    self.assertEqual((r.returncode, n), (1, 3))

  def test_try_number_is_passed_to_the_updater(self):
    d = tempfile.mkdtemp(prefix="c3upd_")
    calls = os.path.join(d, "calls")
    updater = os.path.join(d, "updater")
    with open(updater, "w") as f:
      f.write('#!/usr/bin/env bash\necho "$C3_AGNOS_TRY" >> "' + calls + '"\nexit 1\n')
    os.chmod(updater, 0o755)
    env = dict(os.environ, C3_AGNOS_UPDATER_TRIES="5", C3_AGNOS_RETRY_DELAY_S="0",
               C3_AGNOS_LOG_DIR=os.path.join(d, "log"), C3_AGNOS_HOLD="0",
               C3_SWAP_MARKER=os.path.join(d, "agnos_c3_swap_attempted"),
               C3_AGNOS_HOLD_SCREEN=os.path.join(d, "no_hold_screen.py"))
    env.pop("C3_AGNOS_TRY", None)
    subprocess.run(["bash", SCRIPT, "/x/agnos.py", "/x/agnos.json", updater], env=env, capture_output=True, text=True,
                   timeout=60)
    with open(calls) as f:
      self.assertEqual(f.read().split(), ["1", "2", "3", "4", "5"])

  def test_script_is_executable(self):
    self.assertTrue(os.stat(SCRIPT).st_mode & stat.S_IXUSR)
    subprocess.run(["bash", "-n", SCRIPT], check=True)


class TestLaunchScript(unittest.TestCase):
  def test_launch_uses_bounded_loop_and_holds(self):
    with open(os.path.join(REPO, "launch_chffrplus.sh")) as f:
      text = f.read()
    subprocess.run(["bash", "-n", os.path.join(REPO, "launch_chffrplus.sh")], check=True)
    self.assertIn('c3_agnos_update.sh" "$AGNOS_PY" "$MANIFEST"', text)
    self.assertNotIn('while true; do\n      "$DIR/openpilot/common/hardware/comma/updater"', text)
    # only a --verify exit code of 0 may reboot
    self.assertIn('if "$AGNOS_PY" --verify "$MANIFEST"; then\n      sudo reboot', text)


if __name__ == "__main__":
  unittest.main()
