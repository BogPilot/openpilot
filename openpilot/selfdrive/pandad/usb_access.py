"""comma 3: can pandad open the internal panda's USB device node?

On stock AGNOS every USB device node is created with mode 0664, user root, group root (udev default rule), and the
comma user is a member of group root, so pandad, which runs as comma, can open the panda without any vendor rule.
This module checks that at runtime, without changing anything when it holds:
- it logs the process identity (uid, gid, groups) and each panda node with its mode, user and group,
- it tells a panda node that is present but not writable (permission denied) apart from no panda at all,
- it changes nothing. Access on a device whose image does not already grant it comes from the narrow udev rule the
  launch script applies before pandad starts (c3_panda_usb_rule in launch_env.sh), not from this module.
- wait_for_access() polls, read only, while a panda is on the bus but its node is not usable yet. Newer AGNOS images
  have no udevadm, so the launch rule is skipped there and the node can be unusable for a while after the panda
  enumerates; the wait gives it a bounded time to appear or open up, then lets pandad carry on as before.
"""
from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass, field

# panda app and bootstub, current (3801) and older (bbaa) USB vendor ids
PANDA_USB_IDS = frozenset({(0x3801, 0xddcc), (0x3801, 0xddee), (0xbbaa, 0xddcc), (0xbbaa, 0xddee)})
SYSFS_USB = "/sys/bus/usb/devices"
DEV_USB = "/dev/bus/usb"

OK = "ok"                                # a panda node is readable and writable by this process
NO_PANDA = "no_panda"                    # no panda on the USB bus
NODE_MISSING = "node_missing"            # the panda is on the bus but its /dev node does not exist (yet)
PERMISSION_DENIED = "permission_denied"  # the node exists but this process cannot open it read-write

# states in which a panda is on the bus and its node may still become usable: worth waiting for
WAITING_STATES = (NODE_MISSING, PERMISSION_DENIED)
ACCESS_WAIT_S = 15.0       # the longest one wait lasts; it never blocks longer, whatever the state
ACCESS_POLL_S = 0.1
ACCESS_NOTE_EVERY_S = 5.0  # a log line this often while still waiting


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


def wait_for_access(log, timeout_s: float = ACCESS_WAIT_S, poll_s: float = ACCESS_POLL_S, sysfs_root: str = SYSFS_USB,
                    dev_root: str = DEV_USB, clock=time.monotonic, sleep=time.sleep) -> Probe:
  """Poll, read only, while a panda is on the bus but this process cannot open its node yet (WAITING_STATES).
  Returns the last probe as soon as the node is usable (OK), the panda is gone (NO_PANDA), or timeout_s has passed.
  It never waits when the node is already usable or no panda is on the bus, so a working panda is not delayed and a
  missing one is left to the caller's own wait. On timeout it only logs: the caller carries on as if it never waited."""
  p = probe(sysfs_root, dev_root)
  if p.state not in WAITING_STATES:
    return p
  start = clock()
  deadline = start + timeout_s
  note_at = start + ACCESS_NOTE_EVERY_S
  polls = 0
  log.warning(f"pandad: panda on USB but its device node is not usable yet ({p.state}), waiting up to {timeout_s:g} s")
  while p.state in WAITING_STATES:
    now = clock()
    if now >= deadline:
      break
    sleep(max(0.0, min(poll_s, deadline - now)))
    polls += 1
    p = probe(sysfs_root, dev_root)
    now = clock()
    if p.state in WAITING_STATES and now < deadline and now >= note_at:
      log.warning(f"pandad: still waiting for panda USB access ({p.state}), {now - start:.0f} s so far")
      note_at = now + ACCESS_NOTE_EVERY_S
  waited = clock() - start
  log.event("pandad.usb_access_wait", result=p.state, waited_ms=round(waited * 1000), polls=polls, timeout_s=timeout_s)
  if p.state == OK:
    log.warning(f"pandad: panda USB node usable after {waited:.1f} s")
  elif p.state in WAITING_STATES:
    log.error(f"pandad: panda USB node still not usable ({p.state}) after {waited:.1f} s, carrying on without it")
  else:
    log.warning(f"pandad: panda left the USB bus while waiting for its node ({waited:.1f} s)")
  return p


_last_logged = {"state": None}


def check(log, sysfs_root: str = SYSFS_USB, dev_root: str = DEV_USB) -> Probe:
  """Probe, and log when the result changed since the last log. Read only: it never changes a permission."""
  p = probe(sysfs_root, dev_root)
  if p.state != _last_logged["state"]:
    log_probe(p, log)
    _last_logged["state"] = p.state
  return p


def reset_for_tests() -> None:
  _last_logged["state"] = None
