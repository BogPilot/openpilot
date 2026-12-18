"""c3_mount_nvme() in launch_env.sh and its call in launch_chffrplus.sh. Nothing real is mounted or formatted: every
privileged command is a recorder on PATH and the block device is a stand-in function or a regular file."""
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("c3_launch_sandbox", HERE / "c3_launch_sandbox.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
ROOT = sb.ROOT
BASHES = [b for b in ("/bin/bash", "/opt/homebrew/bin/bash") if Path(b).exists()]
DEV, MNT = "/dev/nvme0n1p1", "/data/media/0/realdata"
FORMATTERS = ("mkfs", "mke2fs", "wipefs", "parted", "sgdisk", "fdisk", "blkdiscard", "nvme", "dd", "umount")


def _stubs(tmp_path, mount_fails=False, mounted_at_start=False):
  """A box whose sudo/mountpoint model one drive: `sudo mount` marks it mounted unless told to fail."""
  box, calls, model = sb.make_box(tmp_path, b"comma tici\x00")
  state = tmp_path / "state"
  state.mkdir()
  if mounted_at_start:
    (state / "mounted").write_text("")
  fail = "exit 32" if mount_fails else f'touch "{state}/mounted"'
  blkid_dispatch = f'[ "$1" = blkid ] && {{ shift; [ -x "{box}/blkid" ] && exec "{box}/blkid" "$@"; exit 2; }}\n'
  sb.write_stub(box, "sudo", calls, blkid_dispatch + (f'[ "$1" = mount ] && {{ {fail}; }}\nexit 0\n' if mount_fails else f'[ "$1" = mount ] && touch "{state}/mounted"\nexit 0\n'))
  sb.write_stub(box, "mountpoint", calls, f'[ -e "{state}/mounted" ] && exit 0\nexit 1\n')
  return box, calls, state


def _call(bash, box, mnt, script, extra_env=None):
  env = {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box), **(extra_env or {})}
  p = subprocess.run([bash, "-c", f'source "$1"; {script}', "x", str(ROOT / "launch_env.sh")], env=env, capture_output=True, text=True, timeout=30)
  return p


def _lines(calls):
  return calls.read_text().splitlines() if calls.exists() else []


def _present_after(n, state):
  """c3_nvme_present stand-in: the device shows up on the n-th poll (n=0: already there, None: never)."""
  if n is None:
    return "c3_nvme_present() { return 1; }"
  # only partition 1 is modelled: the whole disk never shows up in these cases
  return f'c3_nvme_present() {{ [ "$1" = "{DEV}" ] || return 1; local c; c=$(cat "{state}/polls" 2>/dev/null || echo 0); echo $((c + 1)) > "{state}/polls"; [ "$c" -ge {n} ]; }}'


@pytest.mark.parametrize("bash", BASHES)
def test_present_and_unmounted_is_mounted_with_stock_options_then_owned(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_present_after(0, state)}; c3_mount_nvme {DEV} {mnt}')
  assert p.returncode == 0, p.stderr
  assert mnt.is_dir()
  assert [l for l in _lines(calls) if l.startswith("sudo")] == [
    f"sudo mount -o discard,nosuid,nodev {DEV} {mnt}", f"sudo chown comma:comma {mnt}", f"sudo chmod 755 {mnt}"]


@pytest.mark.parametrize("bash", BASHES)
def test_already_mounted_is_not_mounted_again(tmp_path, bash):
  box, calls, state = _stubs(tmp_path, mounted_at_start=True)
  mnt = tmp_path / "realdata"
  assert _call(bash, box, mnt, f'{_present_after(0, state)}; c3_mount_nvme {DEV} {mnt}').returncode == 0
  sudo = [l for l in _lines(calls) if l.startswith("sudo")]
  assert not any(" mount " in l for l in sudo)
  assert sudo == [f"sudo chown comma:comma {mnt}", f"sudo chmod 755 {mnt}"]


@pytest.mark.parametrize("bash", BASHES)
def test_missing_drive_waits_ten_seconds_then_boots_on(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  p = _call(bash, box, tmp_path / "realdata", f'{_present_after(None, state)}; c3_mount_nvme {DEV} {tmp_path / "realdata"}')
  assert p.returncode == 0 and "not present after 10s" in p.stderr
  lines = _lines(calls)
  assert lines.count("sleep 1") == 10
  assert not any(l.startswith("sudo") for l in lines)


@pytest.mark.parametrize("bash", BASHES)
def test_drive_that_appears_while_waiting_is_mounted(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  mnt = tmp_path / "realdata"
  assert _call(bash, box, mnt, f'{_present_after(3, state)}; c3_mount_nvme {DEV} {mnt}').returncode == 0
  lines = _lines(calls)
  assert lines.count("sleep 1") == 3
  assert f"sudo mount -o discard,nosuid,nodev {DEV} {mnt}" in lines


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("wait_arg, sleeps", [("3", 3), ("0", 0), ("abc", 10), ("-1", 10), ("", 10)])
def test_wait_argument(tmp_path, bash, wait_arg, sleeps):
  box, calls, state = _stubs(tmp_path)
  assert _call(bash, box, tmp_path / "r", f'{_present_after(None, state)}; c3_mount_nvme {DEV} {tmp_path / "r"} "{wait_arg}"').returncode == 0
  assert _lines(calls).count("sleep 1") == sleeps


@pytest.mark.parametrize("bash", BASHES)
def test_failed_mount_is_not_formatted_and_boot_continues(tmp_path, bash):
  # a partition with no recognised filesystem makes mount fail: it is reported and left alone, never formatted
  box, calls, state = _stubs(tmp_path, mount_fails=True)
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_present_after(0, state)}; c3_mount_nvme {DEV} {mnt}; echo after=$?')
  assert "after=0" in p.stdout and "was not formatted" in p.stderr
  sudo = [l for l in _lines(calls) if l.startswith("sudo")]
  assert sudo == [f"sudo mount -o discard,nosuid,nodev {DEV} {mnt}"]  # no chown/chmod on the internal directory


@pytest.mark.parametrize("bash", BASHES)
def test_mount_that_does_not_stick_is_not_chowned(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  sb.write_stub(box, "sudo", calls, "exit 0\n")  # mount "succeeds" but nothing is mounted afterwards
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_present_after(0, state)}; c3_mount_nvme {DEV} {mnt}')
  assert p.returncode == 0 and "is not mounted" in p.stderr
  assert not any("chown" in l or "chmod" in l for l in _lines(calls))


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("case", ["ok", "absent", "mount_fails", "already_mounted"])
def test_only_mount_chown_chmod_are_ever_run_and_nothing_formats(tmp_path, bash, case):
  box, calls, state = _stubs(tmp_path, mount_fails=case == "mount_fails", mounted_at_start=case == "already_mounted")
  mnt = tmp_path / "realdata"
  _call(bash, box, mnt, f'{_present_after(None if case == "absent" else 0, state)}; c3_mount_nvme {DEV} {mnt}')
  for line in _lines(calls):
    name, _, rest = line.partition(" ")
    assert name not in FORMATTERS, line
    if name == "sudo":
      verb = rest.split()[0]
      assert verb in ("mount", "chown", "chmod"), line
      assert mnt.as_posix() in rest  # only ever touches the mount point
    else:
      assert name in ("mountpoint", "sleep"), line


def test_defaults_are_partition_one_on_the_realdata_directory():
  src = (ROOT / "launch_env.sh").read_text()
  assert f'local part="{DEV}"' in src
  assert f'local mnt="${{2:-{MNT}}}"' in src
  assert "mount -o discard,nosuid,nodev" in src
  # the same directory loggerd writes to
  assert f"{MNT}" in (ROOT / "openpilot/common/hardware/hw.h").read_text()
  assert f"{MNT}" in (ROOT / "openpilot/common/hardware/hw.py").read_text()


def test_divergence_doc_states_what_the_script_does():
  doc = (ROOT / "docs/tesla/DIVERGENCES_C3_launch_tici.md").read_text()
  for text in (DEV, MNT, "mount -o discard,nosuid,nodev", "comma:comma", "chmod 755", "10 s", "after `agnos_init`"):
    assert text in doc, text


def _code_lines(path):
  return [l for l in path.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]


@pytest.mark.parametrize("script", ["launch_env.sh", "launch_chffrplus.sh"])
def test_launch_scripts_have_no_format_partition_or_persist_path(script):
  code = "\n".join(_code_lines(ROOT / script))
  for word in ("mkfs", "mke2fs", "wipefs", "parted", "sgdisk", "fdisk", "blkdiscard", "nvme format", "/persist"):
    assert word not in code, word
  assert not re.search(r"\bdd\b|\bumount\b|\bmount\b[^\n]*(-t |--bind|remount)", code)


def test_launcher_calls_the_mount_after_agnos_init_and_before_the_manager():
  code = _code_lines(ROOT / "launch_chffrplus.sh")
  i_gate = code.index("c3_require_tici || exit 1")
  i_init = next(i for i, l in enumerate(code) if l.strip() == "agnos_init")
  i_mount = next(i for i, l in enumerate(code) if l.strip() == "c3_mount_nvme")
  i_mgr = next(i for i, l in enumerate(code) if l.strip() == "./manager.py")
  assert i_gate < i_init < i_mount < i_mgr
  # still the first statement after the environment
  assert code[code.index('source "$DIR/launch_env.sh"') + 1] == "c3_require_tici || exit 1"


# --- whole launcher on a fake AGNOS device ---

def _agnos_box(tmp_path, model_bytes, present=True, mount_fails=False):
  box, calls, state = _stubs(tmp_path, mount_fails=mount_fails)
  (box / "model_placeholder").write_text("")
  model = tmp_path / "model"
  model.write_bytes(model_bytes)
  fake_dev, fake_mnt = tmp_path / "nvme0n1p1", tmp_path / "realdata"
  if present:
    fake_dev.write_text("")
  (tmp_path / "AGNOS").write_text("")
  (tmp_path / "VERSION").write_text("18.4")  # the AGNOS version launch_env.sh pins
  subs = [(DEV, str(fake_dev)), (MNT, str(fake_mnt)), ("/AGNOS", str(tmp_path / "AGNOS")), ("/VERSION", str(tmp_path / "VERSION")),
          ('[ -b "$1" ]', '[ -e "$1" ]')]
  sb.make_launch_files(box, model, tmp_path / "log", tmp_path / "staging", extra_subs=subs)
  return box, calls, fake_dev, fake_mnt


def test_launcher_mounts_the_drive_after_the_agnos_step_and_before_the_manager(tmp_path):
  box, calls, dev, mnt = _agnos_box(tmp_path, b"comma tici\x00")
  rc, out, err = sb.run_launcher(box, timeout=4)
  lines = _lines(calls)
  assert rc is None and "manager_started" in lines
  sudo = [l for l in lines if l.startswith("sudo")]
  assert f"sudo mount -o discard,nosuid,nodev {dev} {mnt}" in sudo
  # abctl --set_success placement is unchanged: it comes first, the NVMe mount after it
  assert sudo.index("sudo abctl --set_success") < sudo.index(f"sudo mount -o discard,nosuid,nodev {dev} {mnt}")
  assert lines.index(f"sudo mount -o discard,nosuid,nodev {dev} {mnt}") < lines.index("manager_started")
  assert not any(l.split()[0] in FORMATTERS for l in lines)


def test_launcher_without_the_drive_still_reaches_the_manager(tmp_path):
  box, calls, dev, mnt = _agnos_box(tmp_path, b"comma tici\x00", present=False)
  rc, out, err = sb.run_launcher(box, timeout=20)
  lines = _lines(calls)
  assert rc is None and "manager_started" in lines
  assert not any(" mount " in l for l in lines)


def test_launcher_with_an_unmountable_drive_still_reaches_the_manager(tmp_path):
  box, calls, dev, mnt = _agnos_box(tmp_path, b"comma tici\x00", mount_fails=True)
  rc, out, err = sb.run_launcher(box, timeout=4)
  lines = _lines(calls)
  assert rc is None and "manager_started" in lines
  assert not any("chown" in l for l in lines) and not any(l.split()[0] in FORMATTERS for l in lines)


@pytest.mark.parametrize("model", [b"comma tizi\x00", b"comma mici\x00", b""], ids=["tizi", "mici", "empty"])
def test_refused_device_never_reaches_the_mount(tmp_path, model):
  box, calls, dev, mnt = _agnos_box(tmp_path, model)
  rc, out, err = sb.run_launcher(box, timeout=10)
  assert rc == 1 and not calls.exists(), _lines(calls)


# --- whole-disk ext4 fallback (stock AGNOS 12.6/12.8 formatted the comma 3 NVMe drive without a partition table) ---

WHOLE = "/dev/nvme0n1"


def _devices(state, part=False, whole=False, part_after=None):
  """c3_nvme_present stand-in per device. part_after: partition 1 shows up on that poll."""
  rules = []
  if part:
    rules.append(f'[ "$1" = "{DEV}" ] && return 0')
  if part_after is not None:
    rules.append(f'if [ "$1" = "{DEV}" ]; then c=$(cat "{state}/polls" 2>/dev/null || echo 0); echo $((c + 1)) > "{state}/polls"; '
                 f'[ "$c" -ge {part_after} ] && return 0; fi')
  if whole:
    rules.append(f'[ "$1" = "{WHOLE}" ] && return 0')
  return "c3_nvme_present() { " + "; ".join(rules + ["return 1"]) + "; }"


def _blkid(box, calls, types):
  """blkid stand-in invoked via sudo; unprivileged direct calls would bypass sudo and fail sudo-blkid assertions."""
  body = '#!/bin/sh\ndev=""; tag=""; while [ $# -gt 0 ]; do case "$1" in -o|-s) shift; [ "$1" = TYPE ] && tag=TYPE; [ "$1" = PTTYPE ] && tag=PTTYPE ;; -*) ;; *) dev="$1" ;; esac; shift; done\n'
  for dev, (t, pt) in types.items():
    body += f'[ "$dev" = "{dev}" ] && [ "$tag" = TYPE ] && [ -n "{t}" ] && echo "{t}"\n'
    body += f'[ "$dev" = "{dev}" ] && [ "$tag" = PTTYPE ] && [ -n "{pt}" ] && echo "{pt}"\n'
  body += "exit 2\n"
  p = box / "blkid"
  p.write_text(body)
  p.chmod(0o755)


def _mounts(calls):
  return [l for l in _lines(calls) if l.startswith("sudo mount ")]


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("args", ["", DEV], ids=["no_device_arg", "explicit_partition_arg"])
def test_partitioned_drive_mounts_partition_one(tmp_path, bash, args):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {DEV: ("ext4", ""), WHOLE: ("", "gpt")})
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_devices(state, part=True, whole=True)}; c3_mount_nvme "{args}" {mnt}')
  assert p.returncode == 0, p.stderr
  assert _mounts(calls) == [f"sudo mount -o discard,nosuid,nodev {DEV} {mnt}"]
  assert "sleep 1" not in _lines(calls)


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("args", ["", DEV], ids=["no_device_arg", "explicit_partition_arg"])
def test_whole_disk_ext4_is_mounted_without_waiting(tmp_path, bash, args):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {WHOLE: ("ext4", "")})
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_devices(state, whole=True)}; c3_mount_nvme "{args}" {mnt}')
  assert p.returncode == 0, p.stderr
  assert _mounts(calls) == [f"sudo mount -o discard,nosuid,nodev {WHOLE} {mnt}"]
  assert "sleep 1" not in _lines(calls)  # no 10 s wait for a partition that cannot exist
  assert [l for l in _lines(calls) if l.startswith("sudo")][-2:] == [f"sudo chown comma:comma {mnt}", f"sudo chmod 755 {mnt}"]


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("fs", [("", ""), ("vfat", ""), ("ext4", "gpt"), ("LVM2_member", "")],
                         ids=["raw", "vfat", "ext4_with_partition_table", "lvm"])
def test_whole_disk_that_is_not_plain_ext4_is_never_mounted(tmp_path, bash, fs):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {WHOLE: fs})
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_devices(state, whole=True)}; c3_mount_nvme "" {mnt}; echo after=$?')
  assert "after=0" in p.stdout and "not present after 10s" in p.stderr, p.stderr
  lines = _lines(calls)
  assert lines.count("sleep 1") == 10
  assert any(l.startswith("sudo blkid ") for l in lines)
  assert not any(l.startswith(("sudo mount", "sudo chown", "sudo chmod")) for l in lines)
  assert not any(l.split()[0] in FORMATTERS for l in lines)


@pytest.mark.parametrize("bash", BASHES)
def test_no_nvme_device_fails_open_without_blkid_or_mount(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {})
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_devices(state)}; c3_mount_nvme "" {mnt}; echo after=$?')
  assert "after=0" in p.stdout and "drive logs stay on internal storage" in p.stderr
  lines = _lines(calls)
  assert lines.count("sleep 1") == 10
  assert not any(l.startswith("sudo") or l.startswith("blkid") for l in lines)


@pytest.mark.parametrize("bash", BASHES)
def test_partition_one_appearing_late_wins_over_the_whole_disk(tmp_path, bash):
  # a partitioned drive whose whole disk carries an ext4 signature is still mounted by its partition
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {WHOLE: ("ext4", "gpt")})
  mnt = tmp_path / "realdata"
  p = _call(bash, box, mnt, f'{_devices(state, whole=True, part_after=3)}; c3_mount_nvme "" {mnt}')
  assert p.returncode == 0, p.stderr
  assert _mounts(calls) == [f"sudo mount -o discard,nosuid,nodev {DEV} {mnt}"]
  assert _lines(calls).count("sleep 1") == 3


@pytest.mark.parametrize("bash", BASHES)
def test_explicit_other_device_is_used_as_given(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {WHOLE: ("ext4", "")})
  mnt = tmp_path / "realdata"
  other = "/dev/nvme1n1p1"
  p = _call(bash, box, mnt, f'c3_nvme_present() {{ [ "$1" = "{other}" ] || [ "$1" = "{WHOLE}" ]; }}; c3_mount_nvme {other} {mnt}')
  assert p.returncode == 0, p.stderr
  assert _mounts(calls) == [f"sudo mount -o discard,nosuid,nodev {other} {mnt}"]


@pytest.mark.parametrize("bash", BASHES)
def test_whole_disk_check_only_reads_with_blkid(tmp_path, bash):
  box, calls, state = _stubs(tmp_path)
  _blkid(box, calls, {WHOLE: ("ext4", "")})
  mnt = tmp_path / "realdata"
  _call(bash, box, mnt, f'{_devices(state, whole=True)}; c3_mount_nvme "" {mnt}')
  lines = _lines(calls)
  assert any(l.startswith("sudo blkid ") for l in lines)
  for line in lines:
    name, _, rest = line.partition(" ")
    assert name not in FORMATTERS, line
    if name == "sudo":
      verb = rest.split()[0]
      if verb == "blkid":
        assert rest.endswith(WHOLE) and ("-s TYPE" in rest or "-s PTTYPE" in rest), line
      else:
        assert verb in ("mount", "chown", "chmod") and mnt.as_posix() in rest, line
    else:
      assert name in ("mountpoint", "sleep"), line
