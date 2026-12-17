#!/usr/bin/env python3
"""Record (and check) what the AGNOS root filesystem we target says about USB access for the comma user.

pandad opens the comma 3 panda over USB as the comma user, with no vendor-specific udev rule. That works on stock AGNOS
because of four facts in the image; this tool records them from an extracted root filesystem into a JSON evidence file
that the host tests check offline:
  1. the comma user is a member of group root (and of group sudo),
  2. sudoers gives comma passwordless sudo (needed by the launch step that applies the narrow panda USB rule),
  3. udev's default rule creates USB device nodes with mode 0664 (user and group root), and no other rule sets a
     stricter mode or another group for every USB device or for a panda vendor id,
  4. comma.service starts the session as User=comma with no SupplementaryGroups=/DevicePolicy= restriction, and
     comma.sh starts continue.sh (the openpilot launcher, and through it the manager and pandad) without sudo.

Refresh (reads only; never writes into the root filesystem):
  agnos_usb_access_evidence.py refresh --rootfs <extracted rootfs dir> --system-hash-raw <hash from agnos.json> --out <json>
The root filesystem can be a mounted or extracted copy of the AGNOS system image (for example the read-only build
container root). Check an existing file:
  agnos_usb_access_evidence.py check <json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

GROUP_NAMES = ("root", "sudo", "plugdev", "dialout", "video", "gpu", "comma")
RULE_DIRS = ("lib/udev/rules.d", "usr/lib/udev/rules.d", "etc/udev/rules.d")
SERVICE_PATHS = ("lib/systemd/system/comma.service", "usr/lib/systemd/system/comma.service", "etc/systemd/system/comma.service")
SERVICE_KEYS = ("User", "Group", "SupplementaryGroups", "DynamicUser", "DevicePolicy", "DeviceAllow", "PrivateDevices",
                "ExecStart")
PANDA_VENDORS = ("3801", "bbaa")
USB_SUBSYSTEM = re.compile(r'SUBSYSTEMS?=="[^"]*\busb\b[^"]*"')
# any udev assignment KEY="value" or KEY:="value" (not a KEY=="value" match); ENV{..}= style keys are not captured
ASSIGN = re.compile(r'\b([A-Z_]+):?=(?!=)"([^"]*)"')
# assignment keys that do not change who may open the node; any other key on a USB rule (for example the key that sets
# the node's user) is reported
NEUTRAL_KEYS = frozenset({"MODE", "GROUP", "TAG", "RUN", "SYMLINK", "NAME", "IMPORT", "PROGRAM", "LABEL", "GOTO",
                          "OPTIONS", "ATTR", "SYSCTL", "WAIT_FOR"})
DEFAULT_USB_RULE = 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", MODE="0664"'
SUDO_LINE = "comma ALL=(ALL) NOPASSWD: ALL"


def _sha256(path: str) -> str:
  h = hashlib.sha256()
  with open(path, "rb") as f:
    for chunk in iter(lambda: f.read(1 << 16), b""):
      h.update(chunk)
  return h.hexdigest()


def _real(rootfs: str, rel: str) -> str | None:
  """Resolve rel inside rootfs, following symlinks only within rootfs (absolute link targets are rootfs-relative)."""
  parts, cur = rel.split("/"), rootfs
  for i, part in enumerate(parts):
    nxt = os.path.join(cur, part)
    hops = 0
    while os.path.islink(nxt) and hops < 16:
      target = os.readlink(nxt)
      nxt = os.path.normpath(os.path.join(rootfs, target.lstrip("/")) if target.startswith("/") else os.path.join(cur, target))
      hops += 1
    if not os.path.normpath(nxt).startswith(os.path.normpath(rootfs)):
      return None
    cur = nxt
  return cur if os.path.exists(cur) else None


def _lines(path: str) -> list:
  with open(path, errors="replace") as f:
    return f.read().splitlines()


def collect(rootfs: str, system_hash_raw: str, source: str) -> dict:
  files, real_seen, ev = {}, {}, {"schema": 1, "source": source, "system_hash_raw": system_hash_raw}

  def use(rel: str) -> str | None:
    """Path of rel inside rootfs (hashed once per real file), or None. A file seen before under another name is
    returned as None so the same file is not read twice through a lib -> usr/lib symlink."""
    p = _real(rootfs, rel)
    if p is None or not os.path.isfile(p):
      return None
    rp = os.path.realpath(p)
    if rp in real_seen:
      return None
    real_seen[rp] = rel
    files[rel] = _sha256(p)
    return p

  v = use("VERSION")
  ev["agnos_version"] = _lines(v)[0].strip() if v else None

  g = use("etc/group")
  groups = {}
  for line in _lines(g) if g else []:
    f = line.split(":")
    if len(f) >= 4 and f[0] in GROUP_NAMES:
      groups[f[0]] = {"gid": int(f[2]), "members": [m for m in f[3].split(",") if m]}
  ev["groups"] = groups

  pw = use("etc/passwd")
  ev["passwd_comma"] = next((line for line in (_lines(pw) if pw else []) if line.startswith("comma:")), None)

  s = use("etc/sudoers")
  ev["sudoers_comma"] = [line.strip() for line in (_lines(s) if s else []) if re.match(r"\s*comma\s", line)]
  sd = _real(rootfs, "etc/sudoers.d")
  ev["sudoers_d"] = sorted(os.listdir(sd)) if sd and os.path.isdir(sd) else []

  rules = []
  for d in RULE_DIRS:
    rd = _real(rootfs, d)
    if not rd or not os.path.isdir(rd):
      continue
    for name in sorted(os.listdir(rd)):
      if not name.endswith(".rules"):
        continue
      rel = f"{d}/{name}"
      p = use(rel)
      if p is None:
        continue
      for n, line in enumerate(_lines(p), 1):
        t = line.strip()
        if not t or t.startswith("#"):
          continue
        usb = bool(USB_SUBSYSTEM.search(t))
        vendor = any(f'idVendor}}=="{v}"' in t for v in PANDA_VENDORS)
        access_keys = [k for k, _ in ASSIGN.findall(t) if k in ("MODE", "GROUP") or k not in NEUTRAL_KEYS]
        if (usb or vendor) and access_keys:
          rules.append({"file": rel, "line": n, "text": t})
  ev["usb_rules"] = rules

  svc = {}
  for rel in SERVICE_PATHS:
    p = use(rel)
    if p:
      svc["file"] = rel
      for line in _lines(p):
        k, _, val = line.partition("=")
        if k.strip() in SERVICE_KEYS:
          svc.setdefault(k.strip(), []).append(val.strip())
      break
  ev["comma_service"] = svc

  c = use("usr/comma/comma.sh")
  cl = _lines(c) if c else []
  ev["comma_sh"] = {"continue_path": next((x.strip() for x in cl if x.strip().startswith('CONTINUE=')), None),
                    "sudo_lines": [x.strip() for x in cl if re.search(r"\bsudo\b", x) and not x.strip().startswith("#")],
                    "continue_under_sudo": any(re.search(r"\bsudo\b.*(\$CONTINUE|continue\.sh)", x) for x in cl)}
  ev["files_sha256"] = dict(sorted(files.items()))
  return ev


def problems(ev: dict) -> list:
  """Everything in the evidence that would break USB access for pandad as the comma user."""
  out = []
  g = ev.get("groups", {})
  if "comma" not in g.get("root", {}).get("members", []):
    out.append("comma is not in group root")
  if g.get("root", {}).get("gid") != 0:
    out.append("group root is not gid 0")
  if "comma" not in g.get("sudo", {}).get("members", []):
    out.append("comma is not in group sudo")
  if SUDO_LINE not in ev.get("sudoers_comma", []):
    out.append("sudoers has no passwordless line for comma")
  pw = (ev.get("passwd_comma") or "").split(":")
  if len(pw) < 4 or pw[0] != "comma" or pw[2] == "0":
    out.append("passwd has no non-root comma user")
  rules = ev.get("usb_rules", [])
  if not any(r["file"].endswith("/50-udev-default.rules") and r["text"] == DEFAULT_USB_RULE for r in rules):
    out.append("udev default rule does not give USB device nodes mode 0664")
  for r in rules:
    t = r["text"]
    if r["file"].endswith("/50-udev-default.rules") and t == DEFAULT_USB_RULE:
      continue
    assigns = dict(ASSIGN.findall(t))
    panda = any(f'idVendor}}=="{v}"' in t for v in PANDA_VENDORS)
    if (not panda and "ATTRS{idVendor}" in t) or 'ID_USB_INTERFACES}=="*:0701??:*"' in t:
      continue  # another vendor's device, or printer-class interfaces (lp): cannot be the panda
    mode = assigns.get("MODE")
    other = sorted(k for k in assigns if k not in NEUTRAL_KEYS)
    if other or ("GROUP" in assigns and assigns["GROUP"] != "root"):
      out.append(f"{r['file']}:{r['line']} changes the user or group of USB device nodes ({', '.join(other) or 'GROUP'}): {t}")
    if mode is not None and (int(mode, 8) & 0o060) != 0o060 and (int(mode, 8) & 0o006) != 0o006:
      out.append(f"{r['file']}:{r['line']} sets a USB mode without group (or other) read-write: {t}")
  svc = ev.get("comma_service", {})
  if svc.get("User") != ["comma"]:
    out.append("comma.service does not run as User=comma")
  for k in ("SupplementaryGroups", "DynamicUser", "DevicePolicy", "DeviceAllow", "PrivateDevices", "Group"):
    if k in svc:
      out.append(f"comma.service sets {k}=, which can drop group root or block device access")
  csh = ev.get("comma_sh", {})
  if csh.get("continue_path") != 'CONTINUE="/data/continue.sh"':
    out.append("comma.sh does not start /data/continue.sh")
  if csh.get("continue_under_sudo"):
    out.append("comma.sh starts continue.sh under sudo (pandad would run as root)")
  return out


def main(argv=None) -> int:
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  sub = ap.add_subparsers(dest="cmd", required=True)
  r = sub.add_parser("refresh")
  r.add_argument("--rootfs", required=True)
  r.add_argument("--system-hash-raw", required=True)
  r.add_argument("--source", default="AGNOS system image, extracted root filesystem")
  r.add_argument("--out", required=True)
  c = sub.add_parser("check")
  c.add_argument("json")
  a = ap.parse_args(argv)
  if a.cmd == "refresh":
    if not os.path.isdir(a.rootfs):
      print(f"not a directory: {a.rootfs}", file=sys.stderr)
      return 2
    ev = collect(os.path.abspath(a.rootfs), a.system_hash_raw, a.source)
    if os.path.exists(a.out):
      print(f"refusing to overwrite {a.out}; write a new file", file=sys.stderr)
      return 2
    with open(a.out, "w") as f:
      json.dump(ev, f, indent=1, sort_keys=True)
      f.write("\n")
  else:
    with open(a.json) as f:
      ev = json.load(f)
  bad = problems(ev)
  for p in bad:
    print("PROBLEM:", p)
  print("ok" if not bad else f"{len(bad)} problem(s)")
  return 1 if bad else 0


if __name__ == "__main__":
  sys.exit(main())
