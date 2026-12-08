"""BogPilot: nothing goes to a comma connect account until the driver allows it on the device, for that account.

Covers the gate (system/manager/comma_consent.py), the manager launch set it drives (uploader and the athena link,
loaded through the same light stand-ins as test_nologging_gate) and the athena daemon being stopped when the gate
closes. Test accounts are made-up ids; nothing here is a real account.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from openpilot.system.manager import comma_consent as C
from openpilot.system.manager.test import test_nologging_gate as G

ACCOUNT_A = C.account_id("google_synthetic000a", "driver-a@example.invalid")
ACCOUNT_B = C.account_id("github_synthetic000b", None)
COMMA = {"uploader", "manage_athenad"}


@pytest.fixture
def files(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path / "params_bogpilot"))
  monkeypatch.setenv("BOGPILOT_COMMA_ACCOUNT_PATH", str(tmp_path / "shm" / "bogpilot_comma_account"))
  return tmp_path


@pytest.fixture
def mgr_env(files, monkeypatch, tmp_path):
  """process_config loaded with test_nologging_gate's stand-ins, and the consent files in a temp dir."""
  return G.make_env(monkeypatch, tmp_path)


def _running(pc, started):
  return G._running(pc, started)


def _paired(account=ACCOUNT_A, prime=0):
  G._set(PrimeType=prime)
  C.note_account(account)


# ---- the gate itself -------------------------------------------------------------------------------------------------

def test_account_id_is_one_way_and_stable():
  assert ACCOUNT_A == C.account_id("google_synthetic000a", "other@example.invalid")   # the user id wins over the email
  assert ACCOUNT_A != ACCOUNT_B and C.account_id(None, "x@example.invalid") != C.account_id(None, "y@example.invalid")
  assert C.account_id(None, "Driver@Example.invalid") == C.account_id("", "driver@example.invalid")
  assert C.account_id(None, None) is None and C.account_id("", " ") is None
  assert "synthetic" not in ACCOUNT_A and "example" not in ACCOUNT_A and len(ACCOUNT_A) == 24


@pytest.mark.parametrize("paired,account,choice,expected", [
  (False, None, None, C.UNPAIRED),
  (False, "a1", (C.ALLOW, "a1"), C.UNPAIRED),          # unpaired: nothing to send to, whatever was stored
  (True, None, (C.ALLOW, "a1"), C.WAITING),            # paired, account not named yet this boot: held
  (True, "a1", None, C.ASK),                            # paired, never answered: held, prompt
  (True, "a1", (C.ALLOW, "a1"), C.ALLOWED),
  (True, "a1", (C.DENY, "a1"), C.DECLINED),
  (True, "b2", (C.ALLOW, "a1"), C.ASK),                 # paired to another account now: ask again
  (True, "b2", (C.DENY, "a1"), C.ASK),
])
def test_decide(paired, account, choice, expected):
  assert C.decide(paired, account, choice) == expected


def test_choice_file_round_trip_and_junk(files):
  assert C.read_choice() is None
  assert C.save_choice(True, ACCOUNT_A) and C.read_choice() == (C.ALLOW, ACCOUNT_A)
  assert C.save_choice(False, ACCOUNT_A) and C.read_choice() == (C.DENY, ACCOUNT_A)
  assert not C.save_choice(True, "")
  for junk in ("", "allow", "maybe abc", "allow a b", "1"):
    (files / "params_bogpilot" / C.CONSENT_KEY).write_text(junk)
    assert C.read_choice() is None, junk
  C.forget_choice()
  assert C.read_choice() is None


def test_account_file_is_only_written_on_change(files):
  C.note_account(ACCOUNT_A)
  path = C.account_path()
  assert path.read_text() == ACCOUNT_A
  mtime = path.stat().st_mtime_ns
  time.sleep(0.01)
  C.note_account(ACCOUNT_A)
  assert path.stat().st_mtime_ns == mtime
  C.note_account(None)
  assert not path.exists() and C.current_account() is None


# ---- the manager launch set --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("started", [True, False])
def test_unpaired_sends_nothing(mgr_env, started):
  assert not COMMA & _running(mgr_env.pc, started)
  C.save_choice(True, ACCOUNT_A)        # an answer left from an earlier pairing does not matter while unpaired
  C.note_account(ACCOUNT_A)
  assert not COMMA & _running(mgr_env.pc, started)
  assert {"pandad", "ui"} <= _running(mgr_env.pc, True)


@pytest.mark.parametrize("started", [True, False])
def test_paired_without_consent_is_held(mgr_env, started):
  _paired()
  assert C.state(G.FakeParams()) == C.ASK
  assert not COMMA & _running(mgr_env.pc, started)


@pytest.mark.parametrize("started", [True, False])
def test_paired_before_the_account_is_known_is_held(mgr_env, started):
  C.save_choice(True, ACCOUNT_A)
  G._set(PrimeType=0)                   # paired, but this boot's account lookup has not named the account yet
  assert C.state(G.FakeParams()) == C.WAITING
  assert not COMMA & _running(mgr_env.pc, started)


@pytest.mark.parametrize("started", [True, False])
@pytest.mark.parametrize("prime", [0, 1, 3, 5])
def test_consent_starts_both_without_a_restart(mgr_env, started, prime):
  _paired(prime=prime)
  before = _running(mgr_env.pc, started)
  assert not COMMA & before
  C.save_choice(True, ACCOUNT_A)        # what the UI writes when the driver taps Allow uploads to this account
  after = _running(mgr_env.pc, started)
  assert after - before == COMMA


@pytest.mark.parametrize("started", [True, False])
def test_pairing_changed_asks_again(mgr_env, started):
  _paired(ACCOUNT_A)
  C.save_choice(True, ACCOUNT_A)
  assert COMMA <= _running(mgr_env.pc, started)
  C.note_account(None)                  # the previous user unpaired it (the UI clears the account)
  G._set(PrimeType=-1)
  assert not COMMA & _running(mgr_env.pc, started)
  _paired(ACCOUNT_B)                    # paired to a new account: the old OK does not carry over
  assert C.state(G.FakeParams()) == C.ASK
  assert not COMMA & _running(mgr_env.pc, started)
  C.save_choice(True, ACCOUNT_B)
  assert COMMA <= _running(mgr_env.pc, started)


@pytest.mark.parametrize("started", [True, False])
def test_dont_upload_keeps_everything_held_and_can_be_changed(mgr_env, started):
  _paired()
  C.save_choice(False, ACCOUNT_A)
  assert C.state(G.FakeParams()) == C.DECLINED
  assert not COMMA & _running(mgr_env.pc, started)
  C.save_choice(True, ACCOUNT_A)        # changed later from the Device page
  assert COMMA <= _running(mgr_env.pc, started)
  C.save_choice(False, ACCOUNT_A)
  assert not COMMA & _running(mgr_env.pc, started)


@pytest.mark.parametrize("started", [True, False])
def test_disable_uploads_holds_both_even_with_consent(mgr_env, started):
  _paired()
  C.save_choice(True, ACCOUNT_A)
  G._set(DeviceManagement=1, NoUploads=1)
  assert not COMMA & _running(mgr_env.pc, started)
  G._set(NoUploads=0)
  assert COMMA <= _running(mgr_env.pc, started)


def test_disable_onroad_only_holds_both_while_driving(mgr_env):
  _paired()
  C.save_choice(True, ACCOUNT_A)
  G._set(DeviceManagement=1, NoUploads=1, DisableOnroadUploads=1)
  assert not COMMA & _running(mgr_env.pc, True)
  assert COMMA <= _running(mgr_env.pc, False)


@pytest.mark.parametrize("started", [True, False])
def test_paired_to_an_unconfirmed_account_counts_as_unpaired(mgr_env, started):
  params, cp = G.FakeParams(), G.CP_CAR
  _paired()
  assert not mgr_env.pc.paired(started, params, cp)
  C.save_choice(False, ACCOUNT_A)
  assert not mgr_env.pc.paired(started, params, cp)
  C.save_choice(True, ACCOUNT_A)
  assert mgr_env.pc.paired(started, params, cp)
  C.note_account(ACCOUNT_B)
  assert not mgr_env.pc.paired(started, params, cp)


def test_live_stream_needs_the_ok_too(mgr_env):
  stream = {"webrtcd", "stream_encoderd"}
  _paired()
  G._set(IsLiveStreaming=1)
  assert not stream & _running(mgr_env.pc, False)
  C.save_choice(True, ACCOUNT_A)
  assert stream <= _running(mgr_env.pc, False)
  G._set(DeviceManagement=1, NoUploads=1)
  assert not stream & _running(mgr_env.pc, False)


def test_athena_and_uploader_share_one_gate():
  src = (G.OP / "system/manager/process_config.py").read_text()
  assert 'DaemonProcess("manage_athenad", "openpilot.system.athena.manage_athenad", "AthenadPid", condition=comma_link_allowed)' in src
  assert 'PythonProcess("uploader", "openpilot.system.loggerd.uploader", uploads_allowed)' in src
  body = src.split("def uploads_allowed", 1)[1].split("\ndef ", 1)[0]
  assert "comma_link_allowed(" in body


def test_manager_reads_no_files_while_unpaired(files, monkeypatch):
  reads = []
  monkeypatch.setattr(C, "current_account", lambda: reads.append("account") or None)
  monkeypatch.setattr(C, "read_choice", lambda: reads.append("choice") or None)
  G.FakeParams.store = {}
  assert C.state(G.FakeParams()) == C.UNPAIRED and reads == []
  G.FakeParams.store = {"PrimeType": "0"}
  assert C.state(G.FakeParams()) == C.WAITING and reads == ["account"]   # no account named: the answer is not read


# ---- athena held: a running athena daemon is stopped when the gate closes ---------------------------------------------

class _DaemonParams:
  def __init__(self, store):
    self.store = store

  def get(self, key, *a, **k):
    return self.store.get(key)

  def put(self, key, value, *a, **k):
    self.store[key] = value

  def remove(self, key):
    self.store.pop(key, None)


def _fake_daemon(module):
  """A sleeping process whose command line names `module`, started like DaemonProcess.start (own process group)."""
  return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", module], preexec_fn=os.setpgrp)


@pytest.mark.skipif(not Path("/proc/self/cmdline").exists(), reason="needs /proc (device / Linux)")
def test_athena_daemon_is_stopped_once_when_held():
  from openpilot.system.manager.process import DaemonProcess
  module = "openpilot.system.athena.manage_athenad"
  gate = {"open": True}
  d = DaemonProcess("manage_athenad", module, "AthenadPid", condition=lambda *a: gate["open"])
  proc = _fake_daemon(module)
  try:
    d.params = _DaemonParams({"AthenadPid": proc.pid})
    assert d.should_run(False, None, None)
    d.stop(block=False)                 # gate open: stock behaviour, a daemon is never stopped
    time.sleep(0.2)
    assert proc.poll() is None
    gate["open"] = False                # the driver chose Don't upload / the account changed / Disable Uploads
    assert not d.should_run(False, None, None)
    d.stop(block=False)
    assert proc.wait(timeout=5) is not None
    assert "AthenadPid" not in d.params.store
    d.params.store["AthenadPid"] = 1    # stopped once per close: a later loop does not touch anything
    d.stop(block=False)
    assert d.params.store["AthenadPid"] == 1
  finally:
    if proc.poll() is None:
      proc.kill()


@pytest.mark.skipif(not Path("/proc/self/cmdline").exists(), reason="needs /proc (device / Linux)")
def test_held_stop_never_signals_an_unrelated_process():
  from openpilot.system.manager.process import DaemonProcess
  d = DaemonProcess("manage_athenad", "openpilot.system.athena.manage_athenad", "AthenadPid", condition=lambda *a: False)
  other = _fake_daemon("some.other.module")    # a stale pid param now pointing at another program
  try:
    d.params = _DaemonParams({"AthenadPid": other.pid})
    assert not d.should_run(True, None, None)
    d.stop(block=False)
    time.sleep(0.2)
    assert other.poll() is None
  finally:
    other.kill()


def test_stock_daemon_without_a_gate_is_unchanged():
  from openpilot.system.manager.process import DaemonProcess
  d = DaemonProcess("x", "some.module", "XPid")
  d.params = _DaemonParams({"XPid": 1})
  assert d.should_run(True, None, None) and d.should_run(False, None, None)
  d.stop()
  assert d.params.store == {"XPid": 1}
