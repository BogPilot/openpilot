from types import SimpleNamespace
"""Jetlink (vendored in jetlink/) over BogPilot: the adapter, the modeld seam, the fallback, and the link-off guarantees.

Jetlink's own published checks (jetlink.openpilot.testing) hold the adapter module, the modeld hook lines and the no-jetlink
fallback to its contract. The rest pins what BogPilot promises: with the setting off nothing runs, binds or is polled; a dead
daemon never blocks engaging; the manager restarts the daemon; every new event has an alert.
"""
import os
import pathlib

import pytest

from openpilot import jetlink_adapter
from openpilot.common.basedir import BASEDIR

testing = pytest.importorskip("jetlink.openpilot.testing")

OP = pathlib.Path(BASEDIR) / "openpilot"
HEAVY = ("openpilot.common.params", "openpilot.common.swaglog", "openpilot.cereal")
HOOKS = ("should_run", "status", "reason", "prepare", "handed_over", "state", "shutdown_step", "runtime", "swap_events")

GUARD = testing.install_guard()


@pytest.fixture(autouse=True)
def params_root(tmp_path, monkeypatch):
  """Every test gets a params store of its own: link_on() reads the setting as a file."""
  monkeypatch.setenv("PARAMS_ROOT", str(tmp_path))
  monkeypatch.setenv("OPENPILOT_PREFIX", "jetlink_test")
  (tmp_path / "jetlink_test").mkdir()
  jetlink_adapter._link_seen = (-1e9, False)
  jetlink_adapter.hooks.cache_clear()
  yield tmp_path


@pytest.fixture
def guarded():
  """Jetlink's guard around a link-off test: nothing may touch the gadget, the network or the camera."""
  GUARD.start()
  yield
  assert GUARD.stop() == []


def set_link(root, value):
  (root / "jetlink_test" / "JetlinkLink").write_text(str(value))
  jetlink_adapter._link_seen = (-1e9, False)


def test_the_adapter():
  assert testing.check_adapter(jetlink_adapter, heavy=HEAVY) == []


def test_the_modeld_seam():
  assert testing.check_seam(OP / "selfdrive/modeld/modeld.py") == []


def test_the_fallback():
  assert testing.check_fallback(jetlink_adapter._NoJetlink("jetlink is missing"), HOOKS, link_on=jetlink_adapter.link_on) == []


def test_link_on_reads_the_setting(params_root, guarded):
  assert jetlink_adapter.link_on() is False   # no file
  for text, expected in (("0", False), ("", False), ("1", True), ("2", True), ("3", True)):
    set_link(params_root, text)
    assert jetlink_adapter.link_on() is expected, text


def test_link_off_runs_and_binds_nothing(params_root, guarded):
  set_link(params_root, 0)
  hooks = jetlink_adapter.hooks()
  assert jetlink_adapter.should_run(True, None, None) is False
  assert hooks.prepare(False) is False
  sentinel = object()
  assert hooks.attach(sentinel, None, 1928, 1208) is sentinel
  assert hooks.handed_over(sentinel) is False
  assert hooks.state(sentinel) == "none"
  assert hooks.runtime() is None
  assert hooks.reason() is None
  assert getattr(hooks, "_bound", None) is None, "a link-off drive must not bind the Jetlink adapter"


def test_turning_jetlink_on_while_driving_is_seen_live_but_modeld_joins_at_its_next_start(params_root):
  """What the menu can and cannot do with the car on. The setting is read as a file, at most once a second, by the manager (for the
  gadget daemon) and the other loops, so it is seen live. modeld asks prepare() once, when it starts: a modeld that started with the
  link off gets False and attach() then keeps its own model for the whole drive, so the big model joins from the next start."""
  set_link(params_root, 0)
  hooks = jetlink_adapter.hooks()
  assert hooks.prepare(False) is False                     # modeld starts with the link off
  set_link(params_root, 1)                                 # the driver turns Jetlink on from the menu
  assert jetlink_adapter.link_on_cached() is True          # the manager and the loops see it at once
  sentinel = object()
  assert hooks.attach(sentinel, None, 1928, 1208) is sentinel   # this modeld never joins
  assert getattr(hooks, "_bound", None) is None


def test_turning_jetlink_off_while_driving_is_seen_live(params_root):
  set_link(params_root, 1)
  assert jetlink_adapter.link_on_cached() is True
  set_link(params_root, 0)
  assert jetlink_adapter.link_on_cached() is False
  hooks = jetlink_adapter.hooks()
  assert hooks.runtime() is None and hooks.should_run(True, None, None) is False and hooks.reason() is None


def test_modeld_decides_the_join_once_before_the_frame_loop():
  """The seam the menu note is written from: prepare() and attach() are called once, before config_realtime_process and the loop, and
  nothing in the loop asks again (handed_over only reads the model)."""
  src = (OP / "selfdrive/modeld/modeld.py").read_text()
  assert src.count("HOOKS.prepare(") == 1 and src.count("HOOKS.attach(") == 1
  assert src.index("HOOKS.prepare(") < src.index("config_realtime_process(7, 54)") < src.index("HOOKS.handed_over(")


def test_link_off_swap_events_say_nothing(params_root, guarded):
  set_link(params_root, 0)
  swaps = jetlink_adapter.hooks().swap_events(0.01)
  flags = swaps.update(True, False, False)
  assert not any(flags) and swaps.settling is False


def test_the_owner_is_restarted_and_never_essential():
  from openpilot.selfdrive.selfdrived.selfdrived import NON_ESSENTIAL_PROCESSES
  from openpilot.system.manager.process import PythonProcess, RestartingPythonProcess
  from openpilot.system.manager.process_config import managed_processes
  assert jetlink_adapter.DAEMON in NON_ESSENTIAL_PROCESSES
  assert issubclass(RestartingPythonProcess, PythonProcess)
  assert isinstance(managed_processes[jetlink_adapter.DAEMON], RestartingPythonProcess)


def test_the_restarting_process_starts_a_dead_one_again():
  from openpilot.system.manager.process import RestartingPythonProcess

  class Dead:
    exitcode = 1

  calls = []
  p = RestartingPythonProcess("jetlinkd", "openpilot.jetlink_adapter", lambda *a: True)
  p.proc = Dead()
  p.stop = lambda *a, **k: (calls.append("stop"), setattr(p, "proc", None))
  started = []
  from openpilot.system.manager import process as proc_mod
  orig = proc_mod.PythonProcess.start
  proc_mod.PythonProcess.start = lambda self: started.append(self.proc)
  try:
    p.start()
  finally:
    proc_mod.PythonProcess.start = orig
  assert calls == ["stop"] and started == [None]


def test_the_owner_only_runs_with_the_setting_on(params_root, guarded):
  from openpilot.system.manager.process_config import managed_processes
  daemon = managed_processes[jetlink_adapter.DAEMON]
  set_link(params_root, 0)
  assert daemon.should_run(False, None, None) is False
  assert daemon.should_run(True, None, None) is False


def test_every_jetlink_event_has_an_alert():
  from openpilot.cereal import log
  from openpilot.selfdrive.selfdrived.events import EVENTS, ET
  names = log.OnroadEvent.EventName
  for name in ("jetlinkOffer", "jetlinkLost", "jetlinkReady"):
    assert name in names.schema.enumerants
    ev = EVENTS[getattr(names, name)]
    assert ET.NO_ENTRY not in ev and ET.SOFT_DISABLE not in ev and ET.IMMEDIATE_DISABLE not in ev, f"{name} must never block or disengage"
  assert ET.WARNING in EVENTS[names.jetlinkLost]


def test_the_offroad_alert_is_a_param():
  import json
  alerts = json.loads((OP / "selfdrive/selfdrived/alerts_offroad.json").read_text())
  assert alerts["Offroad_JetlinkUnavailable"]["severity"] == 0
  header = (OP / "common/params_keys.h").read_text()
  for key in ("JetlinkLink", "JetlinkProgress", "JetlinkSpec", "JetlinkChargePhone", "Offroad_JetlinkUnavailable"):
    assert f'"{key}"' in header


def test_jetlink_row_helpers(params_root):
  from openpilot.selfdrive.ui import jetlink_ui

  class P:
    def __init__(self): self.v = {}
    def get(self, k): return self.v.get(k, 0)
    def put(self, k, v, block=False): self.v[k] = v

  p = P()
  assert jetlink_ui.is_on(p) is False and jetlink_ui.status_line(p) == ""
  assert jetlink_ui.description(p) == jetlink_ui.HELP
  row = jetlink_ui.ModeRow(p, lambda: True)
  assert row.step(1) is True and p.v["JetlinkLink"] == 1 and jetlink_ui.is_on(p) is True and row.on is True
  p.v["JetlinkLink"] = 2   # iPhone cable mode, reads as on
  assert jetlink_ui.is_on(p) is True
  p.v["JetlinkLink"] = 3   # Wi-Fi test mode, set over SSH, reads as on
  assert jetlink_ui.is_on(p) is True
  row.set(jetlink_ui.MODE_OFF)
  assert p.v["JetlinkLink"] == 0 and jetlink_ui.is_on(p) is False


def test_no_xnor_or_frog_art_in_the_vendored_package():
  root = pathlib.Path(BASEDIR) / "jetlink"
  for path in root.rglob("*"):
    if path.is_file() and path.suffix in (".py", ".sh", ".md"):
      text = path.read_text(errors="replace").lower()
      assert "xnor" not in text and "frogpilot" not in text, path
  assert (root / "LICENSE").read_text().startswith("MIT License")
  assert "Zeph Leggett" in (root / "LICENSE").read_text()


def _first_hand_back(held_frames, frames=40):
  """Jetlink's own hold rule (JetlinkModelState._note_hold) over one swap: the frame it hands back on and why, or None."""
  import collections
  from jetlink.openpilot import model_state
  st = object.__new__(model_state.JetlinkModelState)
  st.trips, st._holds, st._holds_in_a_row = model_state.Trips(), collections.deque(), 0
  for frame in range(1, frames + 1):
    st._frame_id = frame
    why = st._note_hold(frame in held_frames)
    if why:
      return frame, why
  return None


# the held frames of every swap that handed back on one afternoon drive (frames 2 and 3 are always held; the hand-back was on 4, 5 or 6)
FAILED_REJOINS = ({2, 3, 4}, {3, 4}, {2, 3, 4}, {2, 6}, {2, 3, 6}, {2, 3, 6}, {2, 3, 6}, {2, 3, 5}, {2, 3, 4}, {2, 3, 6}, {2, 3, 6}, {2, 3, 6})


@pytest.fixture
def jetlink_settling(monkeypatch):
  from jetlink.openpilot import model_state
  monkeypatch.setattr(model_state, "SETTLING_FRAMES", model_state.SETTLING_FRAMES)   # put back after the test
  return model_state


def test_jetlink_own_settling_hands_back_every_failed_rejoin(jetlink_settling):
  """Why the big model never came back: with Jetlink's 3 settling frames each of these swaps hands back on frame 4 to 6."""
  assert jetlink_settling.SETTLING_FRAMES == 3
  assert all(_first_hand_back(h) and _first_hand_back(h)[0] in (4, 5, 6) for h in FAILED_REJOINS)


def test_the_catch_up_after_a_swap_is_forgiven(jetlink_settling):
  assert jetlink_adapter.settle_swap_catch_up() is True
  assert jetlink_settling.SETTLING_FRAMES == jetlink_adapter.SWAP_CATCH_UP_FRAMES == 10
  assert jetlink_adapter.settle_swap_catch_up() is True and jetlink_settling.SETTLING_FRAMES == 10   # once or twice, the same
  assert [_first_hand_back(h) for h in FAILED_REJOINS] == [None] * len(FAILED_REJOINS)


def test_a_phone_that_is_still_behind_after_the_catch_up_hands_back_before_anyone_can_engage(jetlink_settling):
  """The proving rule still runs on frames 11 to 20, which are inside the 1 s after a swap in which engaging is refused."""
  jetlink_adapter.settle_swap_catch_up()
  assert _first_hand_back({12}) == (12, "held frame 12 of the first 20")
  assert _first_hand_back(set(range(1, 41)))[0] == 11          # a phone that holds every frame
  assert _first_hand_back({25, 26, 27, 28, 29}) == (29, "held 5 frames in a row")   # the driving rule is unchanged
  assert jetlink_settling.SETTLING_FRAMES < jetlink_settling.PROVING_FRAMES
  from jetlink.openpilot import events
  assert jetlink_settling.PROVING_FRAMES * 0.05 <= events.SWITCHING_S


def test_the_catch_up_only_ever_raises_jetlinks_value(jetlink_settling, monkeypatch):
  monkeypatch.setattr(jetlink_settling, "SETTLING_FRAMES", 12)
  jetlink_adapter.settle_swap_catch_up()
  assert jetlink_settling.SETTLING_FRAMES == 12


def test_the_catch_up_is_set_where_only_modeld_asks():
  src = (OP / "jetlink_adapter.py").read_text()
  face = src.index("def model_face(self):")
  assert src.index("settle_swap_catch_up()", face) < src.index("return super().model_face()", face)
  assert not any(line.strip().startswith(("import jetlink", "from jetlink")) for line in src.splitlines() if not line.startswith(" "))


def test_share_submaster_reuses_modeld_carstate_and_carcontrol(monkeypatch):
  """in_control() reuses modeld's SubMaster for carState and carControl so Jetlink never opens a duplicate carState
  msgq reader slot, while still checking selfdriveState and holding swaps off on any dead, invalid, or engaged service."""
  from jetlink.openpilot.testing import FakeSubMaster
  from openpilot.cereal import messaging

  opened = []
  own_holder = {}
  def make_sm(services):
    opened.append(list(services))
    sm = FakeSubMaster(services, selfdriveState=SimpleNamespace(enabled=False, active=False))
    own_holder['sm'] = sm
    return sm

  monkeypatch.setattr(messaging, 'SubMaster', make_sm)
  monkeypatch.setattr(jetlink_adapter, '_shared_sm', None)
  monkeypatch.setattr(jetlink_adapter, '_last_adapter', None)

  modeld_sm = FakeSubMaster(
    ['deviceState', 'carState', 'carControl'],
    carState=SimpleNamespace(vEgo=0.0),
    carControl=SimpleNamespace(enabled=False, latActive=False, longActive=False),
  )
  shared_updates = []
  modeld_sm.update = lambda t=None: shared_updates.append(t)
  op = jetlink_adapter.adapter()
  jetlink_adapter.share_submaster(modeld_sm)

  assert op.in_control() is False
  assert opened == [['selfdriveState']]
  assert shared_updates == []   # caller (modeld) owns shared sm.update()

  # engaged on shared carControl -> in_control() is True
  modeld_sm.data['carControl'].latActive = True
  assert op.in_control() is True
  modeld_sm.data['carControl'].latActive = False
  assert op.in_control() is False

  # dead or invalid carState on shared sm -> in_control() is True
  modeld_sm.alive['carState'] = False
  assert op.in_control() is True
  modeld_sm.alive['carState'] = True
  modeld_sm.valid['carState'] = False
  assert op.in_control() is True
  modeld_sm.valid['carState'] = True
  assert op.in_control() is False

  # engaged on own selfdriveState -> in_control() is True
  own_holder['sm'].data['selfdriveState'].active = True
  assert op.in_control() is True
  own_holder['sm'].data['selfdriveState'].active = False
  assert op.in_control() is False


def test_in_control_standalone_without_shared_submaster(monkeypatch):
  """Without share_submaster(), Stock.in_control() still opens all IN_CONTROL_SERVICES as before."""
  from jetlink.openpilot.testing import FakeSubMaster
  from openpilot.cereal import messaging

  opened = []
  def make_sm(services):
    opened.append(list(services))
    return FakeSubMaster(
      services,
      carState=SimpleNamespace(vEgo=0.0),
      carControl=SimpleNamespace(enabled=False, latActive=False, longActive=False),
      selfdriveState=SimpleNamespace(enabled=False, active=False),
    )

  monkeypatch.setattr(messaging, 'SubMaster', make_sm)
  monkeypatch.setattr(jetlink_adapter, '_shared_sm', None)
  monkeypatch.setattr(jetlink_adapter, '_last_adapter', None)

  op = jetlink_adapter.adapter()
  assert op.in_control() is False
  assert opened == [['carState', 'carControl', 'selfdriveState']]
