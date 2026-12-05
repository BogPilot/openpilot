"""Host tests for the comma 3 AGNOS flash safety rules, with a fake abctl."""
import os
import subprocess
import tempfile
import unittest

try:
  from . import c3_testutil
  from .fake_abctl import FakeAbctl, good, HALF_APPLIED, NO_SUCH_FILE
except ImportError:  # run as a top-level module (host: python3 -m unittest)
  import c3_testutil
  from fake_abctl import FakeAbctl, good, HALF_APPLIED, NO_SUCH_FILE

p = c3_testutil.load("c3_preflight")
m = c3_testutil.load("c3_manifest")


class TestIdentify(unittest.TestCase):
  def model_file(self, content):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "model")
    if content is not None:
      with open(path, "wb") as f:
        f.write(content)
    return path

  def test_only_comma_tici_runs(self):
    for raw in (b"comma tici\x00", b"comma tici", b"comma tici\n", b"\x00comma tici\x00\x00"):
      self.assertTrue(p.is_tici(self.model_file(raw)), raw)
      p.require_tici(self.model_file(raw))

  def test_everything_else_refuses(self):
    for raw in (b"comma tizi\x00", b"comma mici", b"", b"comma", b"comma tici2", b"tici", b"Comma Tici",
                b"comma  tici", b"\xff\xfe", None):
      path = self.model_file(raw)
      self.assertFalse(p.is_tici(path), raw)
      with self.assertRaises(p.C3SafetyError):
        p.require_tici(path)


class TestSlotReads(unittest.TestCase):
  def test_reads_a_and_b(self):
    self.assertEqual(p.read_boot_slot(FakeAbctl("_a")), "_a")
    self.assertEqual(p.read_boot_slot(FakeAbctl("_b")), "_b")

  def test_garbage_empty_or_error_refuses(self):
    for out in [(0, ""), (0, "garbage\n"), (0, "_c\n"), (1, "_a\n"), (0, "_a _b\n")]:
      with self.assertRaises(p.C3SafetyError, msg=str(out)):
        p.read_boot_slot(FakeAbctl(boot_slot_outputs=[out]))

  def test_timeout_and_missing_binary_refuse(self):
    def timeout(argv, **kw):
      raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

    def missing(argv, **kw):
      raise FileNotFoundError(argv[0])

    for runner in (timeout, missing):
      with self.assertRaises(p.C3SafetyError):
        p.read_boot_slot(runner)

  def test_require_inactive_refuses_running_slot(self):
    with self.assertRaises(p.C3SafetyError):
      p.require_inactive(0, FakeAbctl("_a"))
    with self.assertRaises(p.C3SafetyError):
      p.require_inactive(2, FakeAbctl("_a"))
    self.assertEqual(p.require_inactive(1, FakeAbctl("_a")), "_a")
    self.assertEqual(p.inactive_slot_number("_a"), 1)
    self.assertEqual(p.inactive_slot_number("_b"), 0)


class TestSetUnbootable(unittest.TestCase):
  def test_never_on_running_slot(self):
    fake = FakeAbctl("_b")
    with self.assertRaises(p.C3SafetyError):
      p.set_unbootable_checked(1, fake)
    self.assertEqual(fake.count("--set_unbootable"), 0)

  def test_checks_return_code(self):
    with self.assertRaises(p.C3SafetyError):
      p.set_unbootable_checked(1, FakeAbctl("_a", unbootable_rc=1))
    fake = FakeAbctl("_a")
    p.set_unbootable_checked(1, fake)
    self.assertEqual(fake.unbootable, {1})


class TestSetActive(unittest.TestCase):
  def run_set_active(self, fake, target=1, tries=5):
    sleeps = []
    logs = []
    ok = p.set_active_checked(target, fake, log=logs.append, max_tries=tries, delay_s=0.5, sleep=sleeps.append)
    return ok, sleeps, logs

  def test_clean_output_succeeds_first_try(self):
    fake = FakeAbctl("_a", [good(1)])
    ok, sleeps, logs = self.run_set_active(fake)
    self.assertTrue(ok)
    self.assertEqual(fake.count("--set_active"), 1)
    self.assertEqual(sleeps, [])
    self.assertEqual(fake.active_next, 1)
    # running slot read before and after
    self.assertEqual(fake.count("--boot_slot"), 2)

  def test_half_applied_exit_zero_is_failure_and_bounded(self):
    fake = FakeAbctl("_b", [HALF_APPLIED])
    ok, sleeps, logs = self.run_set_active(fake, target=0, tries=5)
    self.assertFalse(ok)
    self.assertEqual(fake.count("--set_active"), 5)
    self.assertEqual(len(sleeps), 4)
    self.assertIsNone(fake.active_next)
    self.assertTrue(any("Failed to locate primary xbl" in s for s in logs))

  def test_no_such_file_is_failure_even_with_success_line(self):
    ok, _, _ = self.run_set_active(FakeAbctl("_a", [NO_SUCH_FILE]), tries=2)
    self.assertFalse(ok)

  def test_nonzero_exit_is_failure_even_with_success_line(self):
    ok, _, _ = self.run_set_active(FakeAbctl("_a", [(1, good(1)[1])]), tries=2)
    self.assertFalse(ok)

  def test_missing_success_line_is_failure(self):
    ok, _, _ = self.run_set_active(FakeAbctl("_a", [(0, "")]), tries=2)
    self.assertFalse(ok)

  def test_recovers_after_transient_failure(self):
    fake = FakeAbctl("_a", [HALF_APPLIED, HALF_APPLIED, good(1)])
    ok, sleeps, _ = self.run_set_active(fake)
    self.assertTrue(ok)
    self.assertEqual(fake.count("--set_active"), 3)
    self.assertEqual(sleeps, [0.5, 0.5])

  def test_refuses_target_equal_to_running(self):
    fake = FakeAbctl("_a", [good(0)])
    with self.assertRaises(p.C3SafetyError):
      self.run_set_active(fake, target=0)
    self.assertEqual(fake.count("--set_active"), 0)

  def test_running_slot_change_without_reboot_is_an_error(self):
    fake = FakeAbctl("_a", [good(1)], boot_slot_outputs=[(0, "_a\n"), (0, "_b\n")])
    with self.assertRaises(p.C3SafetyError):
      self.run_set_active(fake)

  def test_unreadable_slot_after_set_active_is_an_error(self):
    fake = FakeAbctl("_a", [good(1)], boot_slot_outputs=[(0, "_a\n"), (0, "")])
    with self.assertRaises(p.C3SafetyError):
      self.run_set_active(fake)

  def test_output_checker(self):
    self.assertTrue(p.set_active_output_ok("setting /dev/disk/by-partlabel/xbl_a lun as boot lun"))
    for bad in (HALF_APPLIED[1], NO_SUCH_FILE[1], "lun as boot lun\nERROR: x", "", "set boot lun"):
      self.assertFalse(p.set_active_output_ok(bad), bad)


class TestForwardOnly(unittest.TestCase):
  ABL, BOOT = m.STOCK_TICI_ABL_HASH, m.STOCK_TICI_BOOT_HASH

  def decide(self, version, abl, boot):
    return p.forward_only_decision(version, abl, boot, m.STOCK_TICI_AGNOS_VERSION, self.ABL, self.BOOT, m.AGNOS_VERSION)

  def test_stock_12_8_flashes(self):
    self.assertEqual(self.decide("12.8", self.ABL, self.BOOT), "flash")

  def test_already_composed_is_idempotent(self):
    self.assertEqual(self.decide("18.4", self.ABL, self.BOOT), "already")

  def test_refusals(self):
    abl_184 = "b6fba807b9bcd66a31f2afb0eba5163ec239693ad32e2e4200f6c356adfe098c"
    boot_184 = "8806802b195a5b1396a3ae8dd92a8b7711dc522f6aceafd820e871bae5c8a6d8"
    for case in [("19.9", self.ABL, self.BOOT), ("18.4", abl_184, boot_184), ("18.4", self.ABL, boot_184),
                 ("12.8", abl_184, self.BOOT), ("12.7", self.ABL, self.BOOT), ("", self.ABL, self.BOOT),
                 ("12.8", "", "")]:
      with self.assertRaises(p.C3SafetyError, msg=str(case)):
        self.decide(*case)


class TestRunLog(unittest.TestCase):
  def test_new_file_per_run_never_overwrites(self):
    import datetime
    d = tempfile.mkdtemp()
    t = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
    a = p.RunLog(d, now=t)
    a("first")
    b = p.RunLog(d, now=t)
    b("second")
    self.assertNotEqual(a.path, b.path)
    a.close()
    b.close()
    with open(a.path) as f:
      self.assertIn("first", f.read())
    with open(b.path) as f:
      self.assertIn("second", f.read())

  def test_unwritable_dir_does_not_raise(self):
    log = p.RunLog("/dev/null/nope")
    log("still fine")
    self.assertIsNone(log.path)


if __name__ == "__main__":
  unittest.main()
