"""c3_panda_usb_rule() in launch_env.sh and its call in launch_chffrplus.sh: the narrow USB permission rule for the comma 3
panda. Nothing real is written or reloaded: every privileged command is a recorder on PATH that acts only inside a temp
rules directory."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("c3_launch_sandbox", HERE / "c3_launch_sandbox.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
ROOT = sb.ROOT
BASHES = [b for b in ("/bin/bash", "/opt/homebrew/bin/bash") if Path(b).exists()]
IDS = (("3801", "ddcc"), ("3801", "ddee"), ("bbaa", "ddcc"), ("bbaa", "ddee"), ("0483", "df11"))
WANT = "".join(f'SUBSYSTEM=="usb", ATTRS{{idVendor}}=="{v}", ATTRS{{idProduct}}=="{p}", MODE="0666"\n' for v, p in IDS)
TRIGGERS = [f"sudo -n udevadm trigger --subsystem-match=usb --attr-match=idVendor={v} --attr-match=idProduct={p}"
            for v, p in IDS]

# sudo acts like the two file commands it is allowed to run, inside the temp rules directory, and can be told to fail
SUDO = r'''
[ -e "$FAIL/sudo_all" ] && exit 1
case "$2" in
  mkdir) [ -e "$FAIL/mkdir" ] && exit 1; mkdir -p "$4" ;;
  install) [ -e "$FAIL/install" ] && exit 1; cp "$5" "$6" ;;
  udevadm) [ -e "$FAIL/udevadm_$3" ] && exit 1 ;;
esac
exit 0
'''


def _box(tmp_path, udevadm=True, fail=()):
  box, calls, model = sb.make_box(tmp_path, b"comma tici\x00", extra_stubs=("udevadm",) if udevadm else ())
  if not udevadm:
    (box / "bin" / "udevadm").unlink(missing_ok=True)
  state = tmp_path / "fail"
  state.mkdir()
  for name in fail:
    (state / name).write_text("")
  sb.write_stub(box, "sudo", calls, f'FAIL="{state}"\n' + SUDO)
  return box, calls


def _call(bash, box, rules, script=None, extra_env=None):
  env = {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box), **(extra_env or {})}
  script = script or f'c3_panda_usb_rule "{rules}"; echo rc=$?'
  return subprocess.run([bash, "-c", f'source "$1"; {script}', "x", str(ROOT / "launch_env.sh")], env=env,
                        capture_output=True, text=True, timeout=30)


def _sudo(calls):
  return [l for l in (calls.read_text().splitlines() if calls.exists() else []) if l.startswith("sudo ")]


@pytest.mark.parametrize("bash", BASHES)
def test_fresh_boot_writes_one_rule_for_the_five_panda_ids_and_reapplies_only_those(tmp_path, bash):
  box, calls = _box(tmp_path)
  rules = tmp_path / "rules.d"
  p = _call(bash, box, rules)
  assert p.returncode == 0 and "rc=0" in p.stdout, p.stderr
  assert (rules / "99-panda-usb.rules").read_text() == WANT
  sudo = _sudo(calls)
  assert len(sudo) == 8
  assert sudo[0] == f"sudo -n mkdir -p {rules}"
  assert sudo[1].startswith("sudo -n install -m 0644 ") and sudo[1].endswith(f" {rules}/99-panda-usb.rules")
  assert sudo[2:] == ["sudo -n udevadm control --reload-rules", *TRIGGERS]


@pytest.mark.parametrize("bash", BASHES)
def test_the_rule_names_nothing_but_the_five_ids(tmp_path, bash):
  box, calls = _box(tmp_path)
  _call(bash, box, tmp_path / "r")
  text = (tmp_path / "r" / "99-panda-usb.rules").read_text()
  lines = text.splitlines()
  assert len(lines) == 5 and all('SUBSYSTEM=="usb"' in l and l.endswith('MODE="0666"') for l in lines)
  assert "*" not in text and "spidev" not in text
  assert [(l.split('idVendor}=="')[1][:4], l.split('idProduct}=="')[1][:4]) for l in lines] == list(IDS)


@pytest.mark.parametrize("bash", BASHES)
def test_a_rule_already_in_place_is_not_rewritten_or_reloaded(tmp_path, bash):
  box, calls = _box(tmp_path)
  rules = tmp_path / "rules.d"
  rules.mkdir()
  (rules / "99-panda-usb.rules").write_text(WANT)
  p = _call(bash, box, rules)
  assert "rc=0" in p.stdout and "already in place" in p.stderr
  assert _sudo(calls) == []


@pytest.mark.parametrize("bash", BASHES)
def test_a_different_rule_file_is_replaced(tmp_path, bash):
  box, calls = _box(tmp_path)
  rules = tmp_path / "rules.d"
  rules.mkdir()
  (rules / "99-panda-usb.rules").write_text("old\n")
  _call(bash, box, rules)
  assert (rules / "99-panda-usb.rules").read_text() == WANT and len(_sudo(calls)) == 8


@pytest.mark.parametrize("bash", BASHES)
def test_an_image_without_udev_is_left_alone(tmp_path, bash):
  box, calls = _box(tmp_path, udevadm=False)
  p = _call(bash, box, tmp_path / "rules.d")
  assert "rc=0" in p.stdout and "no udevadm" in p.stderr
  assert _sudo(calls) == [] and not (tmp_path / "rules.d").exists()


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("fail,expected_sudo,message", [("sudo_all", 1, "could not write"), ("mkdir", 1, "could not write"),
                                                        ("install", 2, "could not write"), ("udevadm_control", 3, "did not reload"),
                                                        ("udevadm_trigger", 8, "not re-applied")])
def test_every_failing_step_is_logged_and_boot_continues(tmp_path, bash, fail, expected_sudo, message):
  box, calls = _box(tmp_path, fail=(fail,))
  p = _call(bash, box, tmp_path / "rules.d", script=f'c3_panda_usb_rule "{tmp_path / "rules.d"}"; echo rc=$?')
  assert "rc=0" in p.stdout and message in p.stderr and "startup continues" in p.stderr
  assert len(_sudo(calls)) == expected_sudo


@pytest.mark.parametrize("bash", BASHES)
def test_each_privileged_step_is_time_bounded_when_timeout_exists(tmp_path, bash):
  box, calls = _box(tmp_path)
  sb.write_stub(box, "timeout", calls, 'shift 3; exec "$@"\n')
  _call(bash, box, tmp_path / "rules.d")
  lines = calls.read_text().splitlines()
  assert len([l for l in lines if l.startswith("timeout -k 1 5 sudo -n ")]) == 8


@pytest.mark.parametrize("bash", BASHES)
def test_only_four_kinds_of_root_command_and_no_shell_or_chmod(tmp_path, bash):
  box, calls = _box(tmp_path)
  _call(bash, box, tmp_path / "rules.d")
  verbs = {l.split()[2] for l in _sudo(calls)}
  assert verbs == {"mkdir", "install", "udevadm"}
  assert not any(w in l for l in _sudo(calls) for w in ("chmod", "chown", "sh ", "bash", "tee", "mount", "umount", "rm "))


def test_the_launcher_calls_it_after_the_nvme_mount_and_before_the_manager():
  src = (ROOT / "launch_chffrplus.sh").read_text()
  assert src.index("    c3_mount_nvme\n") < src.index("    c3_panda_usb_rule\n") < src.index("agnos_init") + 10000
  assert src.count("c3_panda_usb_rule") == 1
  block = src[src.index("if [ -f /AGNOS ]; then\n    agnos_init"):]
  assert block.index("c3_panda_usb_rule") < block.index("fi\n")


def test_ids_are_the_comma_3_panda_ids_legacy_ids_and_the_st_bootloader():
  assert 'C3_PANDA_USB_IDS="3801:ddcc 3801:ddee bbaa:ddcc bbaa:ddee 0483:df11"' in (ROOT / "launch_env.sh").read_text()
