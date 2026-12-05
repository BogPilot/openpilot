"""launch_env.sh pins the same AGNOS version as the composed manifest."""
import os
import subprocess
import unittest

try:
  from . import c3_testutil
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil

m = c3_testutil.load("c3_manifest")
REPO = os.path.abspath(os.path.join(c3_testutil.COMMA_DIR, "../../../.."))


class TestAgnosPin(unittest.TestCase):
  def sourced_version(self, env_value=None):
    env = {k: v for k, v in os.environ.items() if k != "AGNOS_VERSION"}
    if env_value is not None:
      env["AGNOS_VERSION"] = env_value
    # same command updated.py uses to read the version of a new overlay
    cmd = "unset AGNOS_VERSION && source launch_env.sh && echo -n $AGNOS_VERSION" if env_value is None else \
          "source launch_env.sh && echo -n $AGNOS_VERSION"
    return subprocess.check_output(["bash", "-c", cmd], cwd=REPO, env=env, encoding="utf-8")

  def test_launch_env_pins_18_4(self):
    self.assertEqual(m.AGNOS_VERSION, "18.4")
    self.assertEqual(self.sourced_version(), m.AGNOS_VERSION)

  def test_exported_value_still_wins(self):
    # launch_chffrplus.sh unsets AGNOS_VERSION before re-exec; an exported value is kept as before
    self.assertEqual(self.sourced_version("12.8"), "12.8")

  def test_launch_env_has_one_pin(self):
    with open(os.path.join(REPO, "launch_env.sh")) as f:
      lines = [ln.strip() for ln in f if "AGNOS_VERSION=" in ln]
    self.assertEqual(lines, ['export AGNOS_VERSION="18.4"'])


if __name__ == "__main__":
  unittest.main()
