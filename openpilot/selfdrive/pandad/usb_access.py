"""comma 3: can pandad open the internal panda's USB device node?

On stock AGNOS every USB device node is created with mode 0664, user root, group root (udev default rule), and the
comma user is a member of group root, so pandad, which runs as comma, can open the panda without any vendor rule.
This module checks that at runtime, without changing anything when it holds:
- it logs the process identity (uid, gid, groups) and each panda node with its mode, user and group,
- it tells a panda node that is present but not writable (permission denied) apart from no panda at all,
- in the permission denied case only, it runs one bounded `sudo -n chmod 0666` on that one node, once per process, and
  logs the command and its result. It never writes udev rules and never touches any other node.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass, field

# panda app and bootstub, current (3801) and older (bbaa) USB vendor ids
PANDA_USB_IDS = frozenset({(0x3801, 0xddcc), (0x3801, 0xddee), (0xbbaa, 0xddcc), (0xbbaa, 0xddee)})
SYSFS_USB = "/sys/bus/usb/devices"
DEV_USB = "/dev/bus/usb"
_NODE_REL = re.compile(r"[0-9]{3}/[0-9]{3}")

CHMOD_MODE = "0666"
CHMOD_TIMEOUT_S = 5.0

OK = "ok"                                # a panda node is readable and writable by this process
NO_PANDA = "no_panda"                    # no panda on the USB bus
NODE_MISSING = "node_missing"            # the panda is on the bus but its /dev node does not exist (yet)
PERMISSION_DENIED = "permission_denied"  # the node exists but this process cannot open it read-write


@dataclass
class PandaNode:
  vid: int
  pid: int
  path: str
  mode: int | None = None
  uid: int | None = None
  gid: int | None = None
  access: bool = False
  error: str = ""

  def as_log(self) -> dict:
    return {"id": f"{self.vid:04x}:{self.pid:04x}", "node": self.path,
            "mode": None if self.mode is None else f"{self.mode:04o}",
            "uid_gid": None if self.uid is None else f"{self.uid}:{self.gid}", "access": self.access, "error": self.error}


@dataclass
class Probe:
  state: str
  nodes: list = field(default_factory=list)
  uid: int = -1
  euid: int = -1
  gid: int = -1
  groups: list = field(default_factory=list)

  def as_log(self) -> dict:
    return {"state": self.state, "uid": self.uid, "euid": self.euid, "gid": self.gid, "groups": self.groups,
            "nodes": [n.as_log() for n in self.nodes]}


def _read(path: str) -> str:
  with open(path) as f:
    return f.read().strip()


def _stat_node(node: PandaNode) -> None:
  try:
    st = os.stat(node.path)
  except OSError as e:
    node.mode, node.uid, node.gid, node.access = None, None, None, False
    node.error = f"{type(e).__name__}: {e.strerror or e}"
    return
  node.mode, node.uid, node.gid = stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid
  node.access = os.access(node.path, os.R_OK | os.W_OK)
  node.error = "" if node.access else "not readable and writable by this process"


def find_panda_nodes(sysfs_root: str = SYSFS_USB, dev_root: str = DEV_USB) -> list:
  """Every USB device on the bus with a panda vendor and product id, with its /dev node path and what stat says."""
  try:
    names = sorted(os.listdir(sysfs_root))
  except OSError:
    return []
  nodes = []
  for name in names:
    if ":" in name:  # interfaces, not devices
      continue
    d = os.path.join(sysfs_root, name)
    try:
      ids = (int(_read(os.path.join(d, "idVendor")), 16), int(_read(os.path.join(d, "idProduct")), 16))
      if ids not in PANDA_USB_IDS:
        continue
      bus, dev = int(_read(os.path.join(d, "busnum"))), int(_read(os.path.join(d, "devnum")))
    except (OSError, ValueError):
      continue
    node = PandaNode(ids[0], ids[1], os.path.join(dev_root, f"{bus:03d}", f"{dev:03d}"))
    _stat_node(node)
    nodes.append(node)
  return nodes


def probe(sysfs_root: str = SYSFS_USB, dev_root: str = DEV_USB) -> Probe:
  nodes = find_panda_nodes(sysfs_root, dev_root)
  if not nodes:
    state = NO_PANDA
  elif any(n.access for n in nodes):
    state = OK
  elif all(n.mode is None for n in nodes):
    state = NODE_MISSING
  else:
    state = PERMISSION_DENIED
  return Probe(state, nodes, os.getuid(), os.geteuid(), os.getgid(), sorted(set(os.getgroups())))


def log_probe(p: Probe, log, event: str = "pandad.usb_access") -> None:
  log.event(event, **p.as_log())
  if p.state == PERMISSION_DENIED:
    bad = [n for n in p.nodes if n.mode is not None and not n.access]
    log.error("pandad: permission denied on the panda USB node, the panda is present (not a missing panda): " +
              "; ".join(f"{n.path} mode {n.mode:04o} uid:gid {n.uid}:{n.gid}" for n in bad) +
              f"; process uid {p.uid} gid {p.gid} groups {p.groups}")


def node_path_ok(path: str, dev_root: str = DEV_USB, require_chardev: bool = True) -> bool:
  """Only a /dev/bus/usb/BBB/DDD path, not a symlink, and (on a device) a character device."""
  rel = os.path.relpath(path, dev_root)
  if not _NODE_REL.fullmatch(rel) or os.path.join(dev_root, rel) != path:
    return False
  try:
    st = os.lstat(path)
  except OSError:
    return False
  if stat.S_ISLNK(st.st_mode):
    return False
  return stat.S_ISCHR(st.st_mode) or not require_chardev


class Fallback:
  """The one sudo chmod this process may run. reset() is for tests."""
  used = False

  @classmethod
  def reset(cls) -> None:
    cls.used = False


def chmod_fallback(node: PandaNode, log, run=subprocess.run, dev_root: str = DEV_USB, require_chardev: bool = True) -> bool:
  """At most once per process: `sudo -n chmod 0666 <node>` on this one node, bounded by CHMOD_TIMEOUT_S, logged.
  Returns whether the node is readable and writable afterwards."""
  if Fallback.used:
    log.warning(f"pandad: panda USB chmod fallback already used once, not running it again for {node.path}")
    return False
  Fallback.used = True
  if not node_path_ok(node.path, dev_root, require_chardev):
    log.error(f"pandad: refusing the chmod fallback, not a USB device node: {node.path}")
    return False
  cmd = ["sudo", "-n", "chmod", CHMOD_MODE, node.path]
  try:
    r = run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=CHMOD_TIMEOUT_S, check=False, text=True)
    rc, out = r.returncode, (r.stdout or "")[-200:]
  except (OSError, subprocess.SubprocessError) as e:
    rc, out = None, f"{type(e).__name__}: {e}"
  _stat_node(node)
  log.event("pandad.usb_chmod_fallback", cmd=" ".join(cmd), returncode=rc, output=out, **node.as_log())
  if not node.access:
    log.error(f"pandad: chmod fallback did not give access to {node.path} (returncode {rc})")
  return node.access


_last_logged = {"state": None}


def check(log, run=subprocess.run, sysfs_root: str = SYSFS_USB, dev_root: str = DEV_USB,
          require_chardev: bool = True, allow_fallback: bool = True) -> Probe:
  """Probe, log when the result changed since the last log, and on permission denied try the fallback once."""
  p = probe(sysfs_root, dev_root)
  if p.state != _last_logged["state"]:
    log_probe(p, log)
    _last_logged["state"] = p.state
  if p.state == PERMISSION_DENIED and allow_fallback and not Fallback.used:
    target = next(n for n in p.nodes if n.mode is not None and not n.access)
    if chmod_fallback(target, log, run, dev_root, require_chardev):
      p = probe(sysfs_root, dev_root)
      log_probe(p, log, event="pandad.usb_access_after_chmod")
      _last_logged["state"] = p.state
  return p


def reset_for_tests() -> None:
  Fallback.reset()
  _last_logged["state"] = None
