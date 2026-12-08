"""Modem state machine tests with a fake modem, fake clock and mocked sudo/pppd. No hardware, no real sleeping."""
import fcntl
import os
import subprocess
from collections import deque
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from openpilot.common.hardware.comma import modem as modem_mod
from openpilot.common.hardware.comma.modem import Modem, PPPSession, State

IMEI = "860000000000000"       # made-up identifiers
ICCID = "8901000000000000000"
IMSI = "001010000000000"

KILL = ["sudo", "killall", "-9", "pppd"]
CLEANUP = [
  ["sudo", "ip", "route", "del", "default", "dev", "ppp0"],
  ["sudo", "ip", "route", "flush", "table", "1000"],
  ["sudo", "ip", "rule", "del", "table", "1000"],   # fake returns 1, ending the delete-until-none loop
  ["sudo", "resolvectl", "revert", "ppp0"],
]
CLEAN_ALL = [KILL, *CLEANUP]   # what one kill() + cleanup_routes() runs: 5 sudo calls


class FakeProc:
  def __init__(self, world):
    self.world = world
    self.alive = True
    world.procs.append(self)

  def poll(self):
    return None if self.alive and not self.world.ppp_dies else 1


class World:
  """One fake modem + clock. `at_time` is virtual seconds each AT command takes."""

  def __init__(self, tmp_path, monkeypatch, at_time=0.0):
    self.clock = 0.0
    self.at_time = at_time
    self.sim = True
    self.iccid = ICCID
    self.params: dict[str, str] = {"IsOnroad": "0"}
    self.sudo: list[tuple[float, list[str]]] = []
    self.sleeps: list[float] = []
    self.attempts: list[float] = []      # clock at each identity read (AT+CGSN)
    self.procs: list[FakeProc] = []
    self.pppd_starts: list[float] = []
    self.states: list[str] = []
    self.ppp_dies = False
    self.events: list[tuple[float, object]] = []
    self.stop_at = None
    self.modem: Modem | None = None
    self.pending: deque[str] = deque()
    self.opened = 0

    self.port = str(tmp_path / "modem_at0")
    self.lock = str(tmp_path / "modem.lock")
    self.set_port(True)
    self.rd, self.wr = os.pipe()
    os.set_blocking(self.rd, False)

    world = self

    @contextmanager
    def fake_port(port, baud):
      world.opened += 1
      yield world.wr

    def fake_read_line(fd, timeout):
      if not world.pending:
        cmd = os.read(world.rd, 4096).decode().strip()
        world.clock += world.at_time
        world.pending.extend(world.respond(cmd))
      return (world.pending.popleft() + "\r\n").encode()

    def fake_run(cmd, **kw):
      if cmd and cmd[0] == "sudo":
        world.sudo.append((world.clock, list(cmd)))
        if cmd == KILL:
          for p in world.procs:
            p.alive = False
      rc = 1 if cmd[:4] == ["sudo", "ip", "rule", "del"] else 0
      return subprocess.CompletedProcess(cmd, rc, stdout="", stderr="")

    def fake_popen(cmd, **kw):
      world.pppd_starts.append(world.clock)
      return FakeProc(world)

    def fake_sleep(s):
      world.sleeps.append(s)
      world.clock += s
      while world.events and world.events[0][0] <= world.clock:
        world.events.pop(0)[1]()
      if world.stop_at is not None and world.clock >= world.stop_at:
        world.modem.running = False

    def publish(self, **kw):
      self.S.update(kw)
      if "state" in kw:
        world.states.append(kw["state"])

    monkeypatch.setattr(modem_mod, "AT_PORT", self.port)
    monkeypatch.setattr(modem_mod, "AT_LOCK", self.lock)
    monkeypatch.setattr(modem_mod, "_serial_port", fake_port)
    monkeypatch.setattr(modem_mod, "_read_line", fake_read_line)
    monkeypatch.setattr(modem_mod, "termios", SimpleNamespace(tcflush=lambda *a: None, TCIFLUSH=0))
    monkeypatch.setattr(modem_mod, "subprocess",
                        SimpleNamespace(run=fake_run, Popen=fake_popen, DEVNULL=-3, CompletedProcess=subprocess.CompletedProcess))
    monkeypatch.setattr(modem_mod, "time", SimpleNamespace(sleep=fake_sleep, monotonic=lambda: world.clock))
    monkeypatch.setattr(Modem, "_publish_state", publish)
    monkeypatch.setattr(Modem, "_read_param", staticmethod(lambda key: world.params.get(key, "")))
    monkeypatch.setattr(Modem, "_has_modem_manager", staticmethod(lambda: False))
    monkeypatch.setattr(PPPSession, "reset_data_port", staticmethod(lambda: None))

  def respond(self, cmd: str) -> list[str]:
    """AT response lines for cmd, ending in OK or an error line."""
    if not self.sim and cmd in ("AT+QCCID", "AT+CIMI"):
      return ["+CME ERROR: 10"]
    if cmd == "AT+CGMI":
      return ["Quectel", "OK"]
    if cmd == "AT+CGSN":
      self.attempts.append(self.clock)
      return [IMEI, "OK"]
    if cmd == "AT+QCCID":
      return [f"+QCCID: {self.iccid}F", "OK"]
    if cmd == "AT+CIMI":
      return [IMSI, "OK"]
    if cmd == "AT+GMR":
      return ["EG25GGBR07A08M2G", "OK"]
    if cmd == "AT+CREG?":
      return ["+CREG: 2,1", "OK"]
    if cmd == "AT+CGREG?":
      return ["+CGREG: 2,1", "OK"]
    return ["OK"]

  # --- scenario helpers
  def set_port(self, present: bool):
    if present and not os.path.exists(self.port):
      open(self.port, "w").close()
    elif not present and os.path.exists(self.port):
      os.remove(self.port)

  def reenumerate(self):
    """The modem node is re-created (new inode), like after a modem reset."""
    tmp = self.port + ".new"
    open(tmp, "w").close()
    os.replace(tmp, self.port)

  def at(self, t: float, fn):
    self.events.append((t, fn))
    self.events.sort(key=lambda e: e[0])

  def run(self, seconds: float) -> Modem:
    m = Modem()
    self.modem = m
    self.stop_at = self.clock + seconds
    m.run()
    return m

  def sudo_between(self, t0: float, t1: float) -> list[list[str]]:
    return [c for t, c in self.sudo if t0 <= t < t1]

  def gaps(self) -> list[float]:
    return [b - a for a, b in zip(self.attempts, self.attempts[1:], strict=False)]

  def close(self):
    os.close(self.rd)
    os.close(self.wr)


@pytest.fixture
def world(tmp_path, monkeypatch):
  w = World(tmp_path, monkeypatch)
  yield w
  w.close()


# ---------------------------------------------------------------- A: skip redundant cleanup on retries

def test_ppp_session_cleanliness_tracking(world):
  ppp = PPPSession()
  assert not ppp.is_clean          # unknown at boot: the first pass cleans
  ppp.clean()
  assert ppp.is_clean and world.sudo_between(0, 1) == CLEAN_ALL
  ppp.kill()
  assert ppp.is_clean              # a lone kill() neither starts pppd nor installs anything
  ppp.start()
  assert not ppp.is_clean
  ppp.clean()
  ppp.maybe_install_routes("203.0.113.2", "203.0.113.1")
  assert not ppp.is_clean
  ppp.clean()
  ppp.maybe_install_dns(["1.1.1.1"])
  assert not ppp.is_clean
  ppp.clean()
  ppp.mark_dirty()
  assert not ppp.is_clean


def test_no_sim_cleans_once_then_no_sudo(world):
  world.sim = False
  world.run(120)
  assert len(world.attempts) >= 110                      # retries keep going every second
  assert world.sudo[:6] == [(0.0, c) for c in [KILL, *CLEAN_ALL]]   # run() start kill + the first pass
  assert len(world.sudo) == 6                            # and nothing after: 0 sudo per minute
  assert world.sudo_between(60, 120) == []
  assert set(world.states) == {"INITIALIZING"}


def test_no_sim_retry_rate_unchanged_by_cleanup_skip(world):
  world.sim = False
  world.run(100)
  assert world.sleeps == [1.0] * len(world.sleeps)       # same 1 s wait as before


def test_hot_insert_is_picked_up_next_pass(world):
  world.sim = False
  world.at(30.5, lambda: setattr(world, "sim", True))
  world.run(40)
  assert world.states == ["INITIALIZING", "SEARCHING", "CONNECTING", "CONNECTED"]
  assert world.attempts[-1] - 30.5 <= 1.0 + 1e-9         # connected within one 1 s pass
  assert world.pppd_starts and world.pppd_starts[0] <= 34
  assert len(world.sudo) == 6                            # still only the first-pass cleanup


def test_sim_present_runs_exactly_the_stock_sequence(world):
  world.run(8)
  assert world.states == ["INITIALIZING", "SEARCHING", "CONNECTING", "CONNECTED"]
  assert [c for _, c in world.sudo] == [KILL, *CLEAN_ALL]   # run() start kill, then one cleanup, nothing else
  assert world.sleeps == [1.0] * len(world.sleeps)
  assert len(world.pppd_starts) == 1
  assert world.attempts == [0.0]                            # identity read once, first try


def test_sim_swap_reconnect_cleans_like_stock(world):
  def swap():
    world.iccid = "8901999999999999999"
  world.at(10, swap)
  world.run(30)
  # run() start, INITIALIZING, DISCONNECTING (sim change), INITIALIZING again: 4 kills and 4 cleanups as before
  assert [c for _, c in world.sudo].count(KILL) == 4
  assert [c for _, c in world.sudo] == [KILL, *CLEAN_ALL, *CLEAN_ALL, *CLEAN_ALL]
  assert world.states.count("SEARCHING") == 2 and world.states[-1] == "CONNECTED"
  assert len(world.pppd_starts) == 2


def test_modem_crash_and_recovery(world):
  def crash():
    world.set_port(False)
    world.ppp_dies = True

  def recover():
    world.ppp_dies = False
    world.set_port(True)
  world.at(20, crash)
  world.at(32, recover)
  world.run(50)
  assert world.states[-1] == "CONNECTED" and len(world.pppd_starts) == 2
  assert "DISCONNECTING" in world.states or world.states.count("INITIALIZING") >= 2
  # nothing runs while the port is gone, except the clean-up when the crash is noticed
  assert len(world.sudo_between(21.5, 32)) == 0
  assert world.pppd_starts[1] > 32


def test_pppd_cleaned_again_after_sim_loss_while_connected(world):
  """After pppd ran, the first no-SIM pass must clean (pppd/routes may exist); later passes must not."""
  def sim_lost():
    world.sim = False
    world.ppp_dies = True
  world.at(10, sim_lost)
  world.run(120)
  assert len(world.pppd_starts) >= 2                       # pppd redials, as in stock
  assert world.states[-1] == "INITIALIZING"
  assert len(world.sudo_between(40, 120)) == 0             # settled: no more sudo
  kills_after_last_start = [t for t, c in world.sudo if c == KILL and t >= world.pppd_starts[-1]]
  assert kills_after_last_start                            # the last pppd was cleaned up


def test_esim_lock_held_by_lpa_is_respected(world):
  """The LPA takes the AT lock for profile work; the modem's AT calls must stand aside, with or without A."""
  world.sim = False
  fd = os.open(world.lock, os.O_CREAT | os.O_RDWR, 0o666)
  fcntl.flock(fd, fcntl.LOCK_EX)
  try:
    m = Modem()
    world.modem = m
    assert m._at("AT+CGMI") == [] and world.opened == 0       # no serial access while the LPA holds the lock
    assert m._do_initializing() == State.INITIALIZING         # "AT echo still on" path, nothing started
    assert len(world.sudo) == 5                               # the single first-pass cleanup
    assert world.opened == 0 and not world.attempts
    assert m._do_initializing() == State.INITIALIZING
    assert len(world.sudo) == 5                               # retries stay quiet
  finally:
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)
  # LPA done, a profile is now enabled: the next pass reads it and moves on
  world.sim = True
  assert m._do_initializing() == State.SEARCHING
  assert m.S["iccid"] == ICCID and m.S["imei"] == IMEI


# ---------------------------------------------------------------- B: back off after 5 minutes with no SIM

def _no_sim_world(world, **kw):
  world.sim = False
  return world


def test_no_backoff_in_first_five_minutes(world):
  _no_sim_world(world)
  world.run(299.5)
  assert world.gaps() == [1.0] * (len(world.attempts) - 1)
  assert len(world.attempts) == 300


def test_backoff_timing_doubles_to_cap(world):
  _no_sim_world(world)
  world.run(1200)
  gaps = world.gaps()
  assert gaps[:300] == [1.0] * 300                         # 5 minutes at the normal rate
  assert gaps[300:307] == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
  assert all(g == 60.0 for g in gaps[305:])                # capped at 60 s per attempt, never stops
  assert world.attempts[-1] > 1100                         # still retrying at the end
  assert len(world.sudo) == 6                              # and still no sudo churn


def test_sudo_per_minute_with_no_sim_over_an_hour(world):
  _no_sim_world(world)
  world.run(3600)
  assert len(world.sudo) == 6                              # whole hour: the first-pass cleanup only
  assert len(world.attempts) < 300 + 70                    # about 370 reads instead of 3600


def test_hot_insert_during_backoff_connects_within_cap(world):
  _no_sim_world(world)
  insert_t = 670.0                                         # attempts at 602, 662, 722: lands mid-wait
  world.at(insert_t, lambda: setattr(world, "sim", True))
  world.run(900)
  assert world.states[-1] == "CONNECTED" and len(world.pppd_starts) == 1
  assert world.pppd_starts[0] - insert_t <= modem_mod.NO_SIM_MAX_WAIT + 3 * modem_mod.STATE_WAIT
  # normal rate and no leftover backoff once the SIM is read
  m = world.modem
  assert m._backoff_steps == 0 and m._no_sim_since is None
  assert world.sleeps[-1] == 1.0


def test_hot_insert_at_worst_moment_still_within_cap(world):
  _no_sim_world(world)
  world.at(662.5, lambda: setattr(world, "sim", True))     # just after an attempt, before a 60 s wait
  world.run(900)
  assert world.states[-1] == "CONNECTED"
  assert world.pppd_starts[0] - 662.5 <= modem_mod.NO_SIM_MAX_WAIT + 3 * modem_mod.STATE_WAIT


def test_reenumeration_ends_backoff(world):
  _no_sim_world(world)
  world.at(670.0, world.reenumerate)
  world.run(1100)
  at = [t for t in world.attempts if 662 < t < 730]
  assert at[0] <= 672                                      # next attempt right after the port changed
  nxt = [t for t in world.attempts if t > at[0]][:5]
  assert [b - a for a, b in zip([at[0]] + nxt, nxt, strict=False)] == [1.0] * 5   # back to the normal rate
  # and a fresh 5 minutes at the normal rate before backing off again
  later = [t for t in world.attempts if at[0] <= t <= at[0] + 300]
  assert len(later) == 301


def test_modem_disappearing_ends_backoff(world):
  _no_sim_world(world)
  world.at(670.0, lambda: world.set_port(False))
  world.at(700.0, lambda: world.set_port(True))
  world.run(1100)
  back = [t for t in world.attempts if t >= 700]
  assert back[0] <= 701
  assert len([t for t in world.attempts if 700 <= t <= 1000]) == 301    # normal rate for another 5 minutes
  assert len(world.sudo_between(660, 700)) == 0                          # nothing runs while it is gone


def test_onroad_change_ends_backoff(world):
  _no_sim_world(world)
  world.at(670.0, lambda: world.params.update(IsOnroad="1"))
  world.run(1100)
  at = [t for t in world.attempts if 662 < t < 730]
  assert at[0] <= 672
  assert len([t for t in world.attempts if at[0] <= t <= at[0] + 300]) == 301


def test_onroad_unchanged_keeps_backing_off(world):
  _no_sim_world(world)
  world.run(1000)
  assert world.gaps()[305:] and all(g == 60.0 for g in world.gaps()[305:])


def test_lpa_lock_during_backoff_then_esim_profile_enabled(world):
  """eSIM setup with a blank eSIM: the LPA holds the AT lock, resets the modem, and a profile appears."""
  _no_sim_world(world)
  holder = {}

  def lpa_start():
    fd = os.open(world.lock, os.O_CREAT | os.O_RDWR, 0o666)
    fcntl.flock(fd, fcntl.LOCK_EX)
    holder["fd"] = fd

  def lpa_done():
    world.sim = True            # profile enabled
    world.reenumerate()         # the LPA resets the modem
    fcntl.flock(holder["fd"], fcntl.LOCK_UN)
    os.close(holder["fd"])
  world.at(660, lpa_start)
  world.at(680, lpa_done)
  world.run(800)
  assert world.states[-1] == "CONNECTED"
  assert world.pppd_starts[0] - 680 <= 6                   # picked up right away: the re-created port ends the backoff


def test_shutdown_stays_prompt_in_backoff(world):
  _no_sim_world(world)
  world.at(670.0, lambda: setattr(world.modem, "running", False))
  world.run(2000)
  assert world.clock <= 672                                # does not sit out a 60 s wait


def test_port_signature(world):
  m = Modem()
  a = m._port_signature()
  assert a is not None
  world.reenumerate()
  assert m._port_signature() != a
  world.set_port(False)
  assert m._port_signature() is None


def test_backoff_never_applies_to_sim_present(world):
  world.run(1000)
  assert world.sleeps == [1.0] * len(world.sleeps)
  assert world.modem._backoff_steps == 0 and world.modem._no_sim_since is None
