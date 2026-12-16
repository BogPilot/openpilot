"""Test branch only (bp-dual-test): a comma 3X is accepted by the flasher, a comma 3 behaves as before.

Host tests against fake partitions, downloads and abctl. Nothing touches a real device."""
import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

try:
  from . import c3_testutil
  from . import test_c3_agnos_flash as base
  from .fake_abctl import FakeAbctl, good, HALF_APPLIED
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil
  import test_c3_agnos_flash as base
  from fake_abctl import FakeAbctl, good, HALF_APPLIED

p = c3_testutil.load("c3_preflight")
agnos = base.agnos
TIZI = b"comma tizi\x00"
OLD_VERSIONS = ("19.9", "10.1", "12.8", "18.4", "13", "9.1.2")


def model_file(raw):
  d = tempfile.mkdtemp()
  path = os.path.join(d, "model")
  with open(path, "wb") as f:
    f.write(raw)
  return path


class TizDevice(base.FakeDevice):
  """A fake comma 3X: running slot _a holds some earlier AGNOS whose abl and boot are not the 12.8 pair."""

  def __init__(self, version="19.9", running="_a", model=TIZI):
    super().__init__(model=model, version=version, running=running)
    for name in ("abl", "boot"):
      self.write_part(f"{name}{running}", b"\x5a" * (len(self.images[name]) + 4096))
    self.marker = os.path.join(self.root, "marker", "agnos_c3_test_swap_attempted")

  def patches(self):
    return super().patches() + [mock.patch.object(agnos, "TIZI_ATTEMPT_MARKER", self.marker)]


class TestDeviceGate(unittest.TestCase):
  def test_flag_is_on_only_for_the_test_branch_file(self):
    self.assertTrue(p.TIZI_TEST_BRANCH)

  def test_tici_and_tizi_supported_everything_else_not(self):
    for raw in (b"comma tici\x00", b"comma tici", b"comma tizi\x00", b"comma tizi", b"\x00comma tizi\n"):
      path = model_file(raw)
      self.assertTrue(p.is_supported(path), raw)
      p.require_supported(path)
    for raw in (b"comma mici\x00", b"", b"comma", b"comma tizi2", b"comma  tizi", b"Comma Tizi", b"tizi", b"comma tici2",
                b"comma tici\x00comma tizi", b"\xff\xfe"):
      path = model_file(raw)
      self.assertFalse(p.is_supported(path), raw)
      with self.assertRaises(p.C3SafetyError):
        p.require_supported(path)

  def test_missing_model_is_refused(self):
    self.assertFalse(p.is_supported("/nonexistent/model"))
    with self.assertRaises(p.C3SafetyError):
      p.require_supported("/nonexistent/model")

  def test_flag_off_is_the_comma_3_branch_behaviour(self):
    with mock.patch.object(p, "TIZI_TEST_BRANCH", False):
      self.assertFalse(p.is_tizi_test(model_file(TIZI)))
      self.assertFalse(p.is_supported(model_file(TIZI)))
      with self.assertRaises(p.C3SafetyError):
        p.require_supported(model_file(TIZI))
      self.assertTrue(p.is_supported(model_file(b"comma tici\x00")))

  def test_strict_tici_functions_never_accept_tizi(self):
    path = model_file(TIZI)
    self.assertFalse(p.is_tici(path))
    with self.assertRaises(p.C3SafetyError):
      p.require_tici(path)

  def test_is_tizi_test_is_false_on_a_comma_3(self):
    self.assertFalse(p.is_tizi_test(model_file(b"comma tici\x00")))


class TestDecision(unittest.TestCase):
  ABL, BOOT, TARGET = "a" * 64, "b" * 64, "18.4"

  def decide(self, version, abl="x", boot="y"):
    return p.forward_only_decision_tizi(version, abl, boot, self.ABL, self.BOOT, self.TARGET)

  def test_any_booted_agnos_may_flash(self):
    for v in OLD_VERSIONS:
      self.assertEqual(self.decide(v), "flash", v)

  def test_composed_device_is_already_done(self):
    self.assertEqual(self.decide("18.4", self.ABL, self.BOOT), "already")

  def test_target_version_with_other_firmware_still_flashes(self):
    self.assertEqual(self.decide("18.4", "x", self.BOOT), "flash")
    self.assertEqual(self.decide("18.4", self.ABL, "y"), "flash")

  def test_unreadable_version_refuses(self):
    for v in ("", "abc", "18.4\n", "18..4", "1.2.3.4", "../18", None):
      with self.assertRaises(p.C3SafetyError, msg=repr(v)):
        self.decide(v)

  def test_comma_3_decision_is_unchanged(self):
    # the comma 3 still starts only from stock 12.8 whatever the 3X rule says
    args = ("12.8", self.ABL, self.BOOT, "12.8", self.ABL, self.BOOT, "18.4")
    self.assertEqual(p.forward_only_decision(*args), "flash")
    for v in ("19.9", "10.1", "13"):
      with self.assertRaises(p.C3SafetyError):
        p.forward_only_decision(v, self.ABL, self.BOOT, "12.8", self.ABL, self.BOOT, "18.4")
    with self.assertRaises(p.C3SafetyError):
      p.forward_only_decision("12.8", "x", self.BOOT, "12.8", self.ABL, self.BOOT, "18.4")


class TestAttemptMarker(unittest.TestCase):
  def test_second_attempt_refuses(self):
    marker = os.path.join(tempfile.mkdtemp(), "log", "m")
    p.require_no_prior_tizi_attempt(marker)
    p.record_tizi_attempt(marker)
    self.assertTrue(os.path.exists(marker))
    with self.assertRaises(p.C3SafetyError):
      p.require_no_prior_tizi_attempt(marker)
    with self.assertRaises(p.C3SafetyError):
      p.record_tizi_attempt(marker)

  def test_unwritable_location_refuses_the_swap(self):
    blocker = os.path.join(tempfile.mkdtemp(), "file")
    open(blocker, "w").close()
    with self.assertRaises(p.C3SafetyError):
      p.record_tizi_attempt(os.path.join(blocker, "m"))

  def test_dangling_symlink_counts_as_recorded(self):
    d = tempfile.mkdtemp()
    marker = os.path.join(d, "m")
    os.symlink(os.path.join(d, "nowhere"), marker)
    with self.assertRaises(p.C3SafetyError):
      p.require_no_prior_tizi_attempt(marker)


class TestFlashOnTizi(unittest.TestCase):
  def test_swap_flashes_inactive_slot_once_and_records_the_attempt(self):
    for version in OLD_VERSIONS:
      with TizDevice(version=version) as b:
        before_a = b.slot_bytes("_a")
        self.assertEqual(b.run("--swap"), 0, version)
        for name in base.NAMES:
          self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name], name)
        self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
        self.assertEqual(b.abctl.active_next, 1)
        self.assertEqual(b.abctl.count("--set_active"), 1)
        self.assertTrue(os.path.exists(b.marker))
        self.assertIn("preflight decision: flash", b.log_text())
        self.assertIn("swap attempt recorded", b.log_text())

  def test_the_abl_and_boot_written_are_the_manifest_ones(self):
    with TizDevice() as b:
      self.assertEqual(b.run("--swap"), 0)
      for name in ("abl", "boot"):
        self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name])

  def test_after_a_fallback_the_old_slot_does_not_flash_or_swap_again(self):
    with TizDevice() as b:
      self.assertEqual(b.run("--swap"), 0)
      # the new slot did not boot: the device is back on _a, with the marker left on /data
      b.downloads.clear()
      before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
      calls = len(b.abctl.calls)
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual(b.run(), 2)
      self.assertNotEqual(b.run("--verify"), 0, "never a reboot-worthy result after a recorded attempt")
      with self.assertRaises(agnos.c3.C3SafetyError):
        agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
      self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual([c[0] for c in b.abctl.calls[calls:] if c[0] in ("--set_active", "--set_unbootable")], [])

  def test_marker_present_before_flash_writes_nothing(self):
    with TizDevice() as b:
      os.makedirs(os.path.dirname(b.marker))
      open(b.marker, "w").close()
      before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)
      self.assertEqual(b.abctl.count("--set_active"), 0)

  def test_unreadable_running_version_writes_nothing(self):
    for version in ("", "garbage"):
      with TizDevice(version=version) as b:
        before = b.slot_bytes("_b")
        self.assertEqual(b.run("--swap"), 2)
        self.assertEqual(b.slot_bytes("_b"), before)
        self.assertEqual(b.downloads, [])
        self.assertFalse(os.path.exists(b.marker))

  def test_already_composed_3x_writes_nothing(self):
    with TizDevice(version="18.4") as b:
      for name in ("abl", "boot"):
        b.write_part(f"{name}_a", b.images[name] + b"\x00" * 4096)
      before = b.slot_bytes("_b")
      agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
      self.assertEqual(b.slot_bytes("_b"), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual(b.abctl.count("--set_unbootable"), 0)

  def test_running_slot_b_flashes_slot_a(self):
    with TizDevice(running="_b") as b:
      before_b = b.slot_bytes("_b")
      self.assertEqual(b.run("--swap"), 0)
      self.assertEqual(b.slot_bytes("_b"), before_b)
      self.assertEqual(b.abctl.active_next, 0)

  def test_comma_3_is_unchanged_and_leaves_no_marker(self):
    with base.FakeDevice() as b:
      marker = os.path.join(b.root, "marker", "m")
      with mock.patch.object(agnos, "TIZI_ATTEMPT_MARKER", marker):
        self.assertEqual(b.run("--swap"), 0)
        self.assertFalse(os.path.exists(marker), "a comma 3 never writes the comma 3X marker")
        self.assertIn("preflight decision: flash", b.log_text())

  def test_comma_3_still_refuses_a_non_stock_start(self):
    for version in ("19.9", "10.1"):
      with base.FakeDevice(version=version) as b:
        before = b.slot_bytes("_b")
        self.assertEqual(b.run("--swap"), 2)
        self.assertEqual(b.slot_bytes("_b"), before)

  def test_comma_3_may_swap_again_a_marker_is_not_consulted(self):
    with base.FakeDevice() as b:
      marker = os.path.join(b.root, "marker", "m")
      os.makedirs(os.path.dirname(marker))
      open(marker, "w").close()
      with mock.patch.object(agnos, "TIZI_ATTEMPT_MARKER", marker):
        self.assertEqual(b.run("--swap"), 0)


class TestUntrustedAbctlOnTizi(unittest.TestCase):
  """The comma 3X printed 'failed to set boot partition' with exit code 0 and was then rebooted into a dead state."""

  def test_half_applied_output_with_rc_0_does_not_count(self):
    with TizDevice() as b:
      b.abctl.set_active_outputs = [HALF_APPLIED]
      self.assertEqual(b.run("--swap"), 2, "main() returns 2: the caller must not reboot")
      self.assertIsNone(b.abctl.active_next)
      self.assertEqual(b.abctl.count("--set_active"), agnos.c3.SET_ACTIVE_MAX_TRIES)
      self.assertIn("swap refused", b.log_text())
      # and the attempt stays recorded, so the old slot cannot repeat it on the next boot
      self.assertTrue(os.path.exists(b.marker))
      self.assertEqual(b.run("--swap"), 2)
      self.assertEqual(b.abctl.count("--set_active"), agnos.c3.SET_ACTIVE_MAX_TRIES)

  def test_success_line_mixed_with_failure_text_does_not_count(self):
    mixed = (0, "setting /dev/disk/by-partlabel/xbl_b lun as boot lun\nlibabctl_setActive: failed to set boot partition\n")
    with TizDevice() as b:
      b.abctl.set_active_outputs = [mixed]
      self.assertEqual(b.run("--swap"), 2)

  def test_unreadable_slot_after_set_active_is_not_a_confirmation(self):
    with TizDevice() as b:
      b.abctl.boot_slot_outputs = [(0, "_a\n"), (0, "_a\n"), (0, "")]
      self.assertEqual(b.run("--swap"), 2)

  def test_slot_changed_without_reboot_is_not_a_confirmation(self):
    with TizDevice() as b:
      b.abctl.boot_slot_outputs = [(0, "_a\n"), (0, "_a\n"), (0, "_b\n")]
      self.assertEqual(b.run("--swap"), 2)

  def _script_abctl(self, set_active_body):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "abctl")
    with open(path, "w") as f:
      f.write("#!/bin/sh\ncase \"$1\" in\n"
              "  --boot_slot) echo _a;;\n"
              "  --set_unbootable) exit 0;;\n"
              f"  --set_active) {set_active_body};;\n"
              "esac\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path

  def _run_with_script(self, body):
    path = self._script_abctl(body)
    with TizDevice() as b, mock.patch.object(agnos, "ABCTL_RUNNER", subprocess.run), mock.patch.object(agnos.c3, "ABCTL", path):
      return b.run("--swap")

  def test_failure_text_on_stderr_only_with_rc_0_is_caught(self):
    # real subprocess: stdout empty, stderr carries the failure, exit code 0
    self.assertEqual(self._run_with_script("echo 'libabctl_setActive: failed to set boot partition' >&2; exit 0"), 2)

  def test_success_on_stdout_and_failure_on_stderr_is_caught(self):
    self.assertEqual(self._run_with_script(
      "echo 'setting /dev/disk/by-partlabel/xbl_b lun as boot lun'; echo 'gpt_utils_set_xbl_boot_partition: Failed to locate primary xbl' >&2; exit 0"), 2)

  def test_success_on_stderr_only_is_accepted(self):
    # the success line is looked for in stdout and stderr alike
    self.assertEqual(self._run_with_script("echo 'setting /dev/disk/by-partlabel/xbl_b lun as boot lun' >&2; exit 0"), 0)

  def test_real_success_on_stdout_is_accepted(self):
    self.assertEqual(self._run_with_script("echo 'setting /dev/disk/by-partlabel/xbl_b lun as boot lun'; exit 0"), 0)

  def test_no_output_at_all_with_rc_0_is_not_a_success(self):
    self.assertEqual(self._run_with_script("exit 0"), 2)


TICI = b"comma tici\x00"
ANY_START_VERSIONS = ("12.6", "9.1", "10.1", "13", "19.9", "12.8")


class TiciAnyStartDevice(TizDevice):
  """A fake comma 3 tester device on some earlier AGNOS (abl and boot are not the stock 12.8 pair), test branch rule."""

  def __init__(self, version="12.6", running="_a"):
    super().__init__(version=version, running=running, model=TICI)

  def patches(self):
    return super().patches() + [mock.patch.object(agnos.c3, "ANY_START_TEST_BRANCH", True)]


class TestAnyStartComma3(unittest.TestCase):
  """Test branch only: a comma 3 starts from the AGNOS it is on, like the other BogPilot branches."""

  def test_flag_is_on_in_the_test_branch_files(self):
    self.assertTrue(p.ANY_START_TEST_BRANCH)
    self.assertTrue(agnos.c3.ANY_START_TEST_BRANCH)

  def test_marker_paths_are_in_step(self):
    self.assertEqual(agnos.c3.TIZI_ATTEMPT_MARKER, "/data/log/agnos_c3_test_swap_attempted")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
    with open(os.path.join(root, "launch_env.sh")) as f:
      env = f.read()
    self.assertIn('C3_SWAP_MARKER="$' + '{C3_SWAP_MARKER:-/data/log/agnos_c3_test_swap_attempted}"', env)

  def test_any_start_applies_matrix(self):
    cases = {b"comma tici\x00": (True, False), b"comma tizi\x00": (True, True), b"comma mici\x00": (False, False),
             b"": (False, False), b"comma tici2": (False, False)}
    for raw, (flag_on, flag_off) in cases.items():
      path = model_file(raw)
      with mock.patch.object(p, "ANY_START_TEST_BRANCH", True):
        self.assertEqual(p.any_start_applies(path), flag_on, raw)
      with mock.patch.object(p, "ANY_START_TEST_BRANCH", False):
        self.assertEqual(p.any_start_applies(path), flag_off, raw)

  def test_tester_start_points_flash_the_pinned_set_to_the_inactive_slot(self):
    for version in ANY_START_VERSIONS:
      with TiciAnyStartDevice(version=version) as b:
        before_a = b.slot_bytes("_a")
        self.assertEqual(b.run("--swap"), 0, version)
        for name in base.NAMES:
          self.assertEqual(b.read_part(name + "_b")[:len(b.images[name])], b.images[name], name)
        self.assertEqual(b.slot_bytes("_a"), before_a, "running slot must never be written")
        self.assertEqual(b.abctl.active_next, 1)
        self.assertEqual(b.abctl.count("--set_active"), 1)
        self.assertTrue(os.path.exists(b.marker))
        self.assertIn("preflight decision: flash", b.log_text())

  def test_stock_12_8_comma_3_still_flashes(self):
    with base.FakeDevice() as b:
      marker = os.path.join(b.root, "marker", "m")
      with mock.patch.object(agnos.c3, "ANY_START_TEST_BRANCH", True), mock.patch.object(agnos, "TIZI_ATTEMPT_MARKER", marker):
        self.assertEqual(b.run("--swap"), 0)
        self.assertTrue(os.path.exists(marker))

  def test_after_a_fallback_a_comma_3_does_not_flash_or_swap_again(self):
    with TiciAnyStartDevice() as b:
      self.assertEqual(b.run("--swap"), 0)
      b.downloads.clear()
      before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
      calls = len(b.abctl.calls)
      self.assertEqual(b.run("--swap"), 2)
      self.assertNotEqual(b.run("--verify"), 0)
      self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
      self.assertEqual(b.downloads, [])
      self.assertEqual([c[0] for c in b.abctl.calls[calls:] if c[0] in ("--set_active", "--set_unbootable")], [])

  def test_already_composed_comma_3_writes_nothing(self):
    with TiciAnyStartDevice(version="18.4") as b:
      for name in ("abl", "boot"):
        b.write_part(f"{name}_a", b.images[name] + b"\x00" * 4096)
      before = b.slot_bytes("_b")
      agnos.flash_agnos_update(b.manifest, 1, base.agnos_logging())
      self.assertEqual(b.slot_bytes("_b"), before)
      self.assertEqual(b.downloads, [])

  def test_unsupported_model_is_still_refused_with_the_flag_on(self):
    for raw in (b"comma mici\x00", b"", b"comma tici2"):
      with TizDevice(model=raw) as b, mock.patch.object(agnos.c3, "ANY_START_TEST_BRANCH", True):
        before = (b.slot_bytes("_a"), b.slot_bytes("_b"))
        self.assertEqual(b.run("--swap"), 2, raw)
        self.assertEqual((b.slot_bytes("_a"), b.slot_bytes("_b")), before)
        self.assertEqual(b.downloads, [])
        self.assertFalse(os.path.exists(b.marker))


if __name__ == "__main__":
  unittest.main()
