"""comma 3: the AGNOS 18.4 root filesystem still lets pandad, running as comma, open the panda over USB.

Offline: checks the recorded evidence in tools/bogpilot/evidence/agnos_18.4_usb_access.json (written by
tools/bogpilot/agnos_usb_access_evidence.py refresh from the extracted 18.4 system image), and that this tree starts
pandad the same way. Set C3_AGNOS_ROOTFS to an extracted 18.4 root filesystem to also re-collect the evidence from it
and compare with the committed file.
"""
import copy
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools/bogpilot/agnos_usb_access_evidence.py"
EVIDENCE = ROOT / "tools/bogpilot/evidence/agnos_18.4_usb_access.json"
AGNOS_JSON = ROOT / "openpilot/common/hardware/comma/agnos.json"

spec = importlib.util.spec_from_file_location("c3_agnos_usb_evidence", TOOL)
ev_tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ev_tool
spec.loader.exec_module(ev_tool)

EV = json.loads(EVIDENCE.read_text())


def test_evidence_is_for_the_system_image_we_flash():
  system = next(p for p in json.loads(AGNOS_JSON.read_text()) if p["name"] == "system")
  assert EV["agnos_version"] == "18.4"
  assert EV["system_hash_raw"] == system["hash_raw"]
  assert re.fullmatch(r"[0-9a-f]{64}", EV["system_hash_raw"])
  for rel in ("VERSION", "etc/group", "etc/passwd", "etc/sudoers", "lib/systemd/system/comma.service",
              "lib/udev/rules.d/50-udev-default.rules", "usr/comma/comma.sh"):
    assert re.fullmatch(r"[0-9a-f]{64}", EV["files_sha256"].get(rel, "")), rel


def test_no_problems_in_the_recorded_image():
  assert ev_tool.problems(EV) == []


def test_comma_is_in_group_root_and_has_passwordless_sudo():
  assert EV["groups"]["root"] == {"gid": 0, "members": ["comma"]}
  assert "comma" in EV["groups"]["sudo"]["members"]
  assert EV["sudoers_comma"] == ["comma ALL=(ALL) NOPASSWD: ALL"]
  assert EV["passwd_comma"].split(":")[2] == "1000"


def test_usb_nodes_default_to_0664_group_root_and_no_rule_tightens_them():
  default = [r for r in EV["usb_rules"] if r["file"].endswith("/50-udev-default.rules") and r["text"] == ev_tool.DEFAULT_USB_RULE]
  assert len(default) == 1  # no GROUP= or user key there: user root, group root
  panda_3801 = [r for r in EV["usb_rules"] if '"3801"' in r["text"]]
  assert panda_3801 == []  # the image has no rule for the 3801 vendor id: the default rule applies to the panda
  assert all('idVendor}=="bbaa"' in r["text"] or 'idVendor}=="0483"' in r["text"]
             for r in EV["usb_rules"] if r["file"].endswith("98-panda.rules"))


def test_session_runs_as_comma_and_continue_sh_is_not_under_sudo():
  svc = EV["comma_service"]
  assert svc["User"] == ["comma"]
  for k in ("SupplementaryGroups", "DynamicUser", "DevicePolicy", "DeviceAllow", "PrivateDevices", "Group"):
    assert k not in svc
  assert EV["comma_sh"]["continue_path"] == 'CONTINUE="/data/continue.sh"'
  assert EV["comma_sh"]["continue_under_sudo"] is False


def test_this_tree_starts_manager_and_pandad_without_sudo():
  launch = (ROOT / "launch_chffrplus.sh").read_text()
  assert re.search(r"^\s*\./manager\.py\s*$", launch, re.M)
  assert not re.search(r"sudo[^\n]*manager", launch)
  pc = (ROOT / "openpilot/system/manager/process_config.py").read_text()
  assert 'PythonProcess("pandad", "openpilot.selfdrive.pandad.pandad", always_run)' in pc
  assert "sudo" not in pc
  pandad = (ROOT / "openpilot/selfdrive/pandad/pandad.py").read_text()
  assert not re.search(r"Popen\(\[\s*\"sudo", pandad)


@pytest.mark.parametrize("mutate,expect", [
  (lambda e: e["groups"]["root"].update(members=[]), "comma is not in group root"),
  (lambda e: e["groups"]["sudo"].update(members=[]), "comma is not in group sudo"),
  (lambda e: e.update(sudoers_comma=["comma ALL=(ALL) ALL"]), "sudoers has no passwordless line"),
  (lambda e: e.update(passwd_comma="comma:x:0:0::/root:/bin/bash"), "passwd has no non-root comma user"),
  (lambda e: e.update(usb_rules=[r for r in e["usb_rules"] if not r["file"].endswith("50-udev-default.rules")]),
   "mode 0664"),
  (lambda e: e["usb_rules"].append({"file": "etc/udev/rules.d/99-x.rules", "line": 1,
                                    "text": 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", GROUP="plugdev"'}), "user or group"),
  (lambda e: e["usb_rules"].append({"file": "etc/udev/rules.d/99-x.rules", "line": 1,
                                    "text": 'SUBSYSTEM=="usb", ATTRS{idVendor}=="3801", MODE="0600"'}), "without group"),
  (lambda e: e["usb_rules"].append({"file": "etc/udev/rules.d/99-x.rules", "line": 1,
                                    "text": 'SUBSYSTEM=="usb", ATTRS{idVendor}=="3801", SECLABEL{selinux}="x", USR="nobody"'}), "of USB device nodes (USR)"),  # any key outside the neutral set, like the node user key
  (lambda e: e["comma_service"].update(User=["root"]), "User=comma"),
  (lambda e: e["comma_service"].update(SupplementaryGroups=["video"]), "SupplementaryGroups"),
  (lambda e: e["comma_service"].update(DevicePolicy=["closed"]), "DevicePolicy"),
  (lambda e: e["comma_sh"].update(continue_under_sudo=True), "under sudo"),
])
def test_each_broken_fact_is_reported(mutate, expect):
  e = copy.deepcopy(EV)
  mutate(e)
  assert any(expect in p for p in ev_tool.problems(e)), ev_tool.problems(e)


def test_other_vendor_and_printer_rules_are_ignored():
  e = copy.deepcopy(EV)
  e["usb_rules"].append({"file": "lib/udev/rules.d/60-x.rules", "line": 1,
                         "text": 'SUBSYSTEM=="usb", ATTRS{idVendor}=="1050", MODE="0660", GROUP="plugdev"'})
  assert ev_tool.problems(e) == []


def _fake_rootfs(tmp_path, group_root="root:x:0:comma", user="User=comma"):
  r = tmp_path / "rootfs"
  files = {
    "VERSION": "18.4\n",
    "etc/group": f"{group_root}\nsudo:x:27:comma\nplugdev:x:46:\ncomma:x:1000:\n",
    "etc/passwd": "root:x:0:0::/root:/bin/bash\ncomma:x:1000:1000::/home/comma:/bin/bash\n",
    "etc/sudoers": "# x\ncomma ALL=(ALL) NOPASSWD: ALL\n",
    "usr/lib/udev/rules.d/50-udev-default.rules": "# x\n" + ev_tool.DEFAULT_USB_RULE + "\n",
    "etc/udev/rules.d/98-panda.rules": 'SUBSYSTEM=="usb", ATTRS{idVendor}=="bbaa", ATTRS{idProduct}=="ddcc", MODE="0666"\n',
    "usr/lib/systemd/system/comma.service": f"[Service]\n{user}\nExecStart=/bin/true\n",
    "usr/comma/comma.sh": 'CONTINUE="/data/continue.sh"\nexec $CONTINUE\n',
  }
  for rel, text in files.items():
    (r / rel).parent.mkdir(parents=True, exist_ok=True)
    (r / rel).write_text(text)
  (r / "lib").symlink_to("usr/lib")
  return r


def test_refresh_round_trip_and_never_overwrites(tmp_path, capsys):
  r = _fake_rootfs(tmp_path)
  out = tmp_path / "ev.json"
  assert ev_tool.main(["refresh", "--rootfs", str(r), "--system-hash-raw", "0" * 64, "--out", str(out)]) == 0
  e = json.loads(out.read_text())
  assert e["groups"]["root"]["members"] == ["comma"] and e["comma_service"]["User"] == ["comma"]
  # lib -> usr/lib: each rule read once
  assert [x["file"] for x in e["usb_rules"]].count("lib/udev/rules.d/50-udev-default.rules") == 1
  assert not any(x["file"].startswith("usr/lib/udev") for x in e["usb_rules"])
  before = out.read_text()
  assert ev_tool.main(["refresh", "--rootfs", str(r), "--system-hash-raw", "0" * 64, "--out", str(out)]) == 2
  assert out.read_text() == before
  assert ev_tool.main(["check", str(out)]) == 0


def test_refresh_flags_a_broken_image(tmp_path):
  r = _fake_rootfs(tmp_path, group_root="root:x:0:", user="User=root")
  out = tmp_path / "ev.json"
  assert ev_tool.main(["refresh", "--rootfs", str(r), "--system-hash-raw", "0" * 64, "--out", str(out)]) == 1


@pytest.mark.skipif(not os.environ.get("C3_AGNOS_ROOTFS"), reason="set C3_AGNOS_ROOTFS to an extracted 18.4 rootfs")
def test_committed_evidence_matches_the_rootfs(tmp_path):
  e = ev_tool.collect(os.path.abspath(os.environ["C3_AGNOS_ROOTFS"]), EV["system_hash_raw"], EV["source"])
  assert json.loads(json.dumps(e, sort_keys=True)) == EV
