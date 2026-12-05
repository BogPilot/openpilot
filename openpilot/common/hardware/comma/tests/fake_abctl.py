"""A scripted stand-in for abctl, used as the subprocess runner in host tests."""
import subprocess


class FakeAbctl:
  def __init__(self, running="_a", set_active_outputs=None, boot_slot_outputs=None, unbootable_rc=0):
    self.running = running
    self.set_active_outputs = list(set_active_outputs or [])  # (rc, text) per call; last one repeats
    self.boot_slot_outputs = list(boot_slot_outputs or [])    # optional (rc, text) overrides, consumed in order
    self.unbootable_rc = unbootable_rc
    self.calls = []
    self.active_next = None
    self.unbootable = set()

  def __call__(self, argv, **kwargs):
    assert argv[0] == "abctl", argv
    self.calls.append(argv[1:])
    if argv[1] == "--boot_slot":
      rc, out = self.boot_slot_outputs.pop(0) if self.boot_slot_outputs else (0, self.running + "\n")
    elif argv[1] == "--set_active":
      rc, out = self.set_active_outputs.pop(0) if len(self.set_active_outputs) > 1 else self.set_active_outputs[0]
      if rc == 0 and "lun as boot lun" in out and "ailed" not in out:
        self.active_next = int(argv[2])
    elif argv[1] == "--set_unbootable":
      rc, out = self.unbootable_rc, ""
      if rc == 0:
        self.unbootable.add(int(argv[2]))
    else:
      rc, out = 0, ""
    return subprocess.CompletedProcess(argv, rc, stdout=out)

  def count(self, flag):
    return sum(1 for c in self.calls if c[0] == flag)


def good(slot):
  return (0, f"setting /dev/disk/by-partlabel/xbl_{'ab'[slot]} lun as boot lun\n")


# seen on a comma 3X with AGNOS 19.9: exit code 0, but the switch did not apply
HALF_APPLIED = (0, "gpt_utils_set_xbl_boot_partition: Failed to locate primary xbl\n"
                   "libabctl_setActive: failed to set boot partition\n")
NO_SUCH_FILE = (0, "setting /dev/disk/by-partlabel/xbl_b lun as boot lun\n"
                   "open /dev/sg0: No such file or directory\n")
