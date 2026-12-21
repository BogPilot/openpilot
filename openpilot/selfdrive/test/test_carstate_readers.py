"""carState readers while driving stay under msgq's reader limit.

Each msgq queue holds NUM_READERS readers. When one more reader subscribes, the queue resets every reader, and the
processes reading carState briefly lose it (a communication issue alert). These checks count the carState readers that
run while driving, with Jetlink off and on, and check Jetlink's in-control check, which reads carState from modeld's
own SubMaster.
"""
import ast
import pathlib
import re
from types import SimpleNamespace

import pytest

from openpilot.common.basedir import BASEDIR

ROOT = pathlib.Path(BASEDIR)

# Processes that run while driving (manager process_config) and read carState, one reader each.
ONROAD_CARSTATE_READERS = {
  "loggerd": "openpilot/system/loggerd/loggerd.cc",
  "ui": "openpilot/selfdrive/ui/ui_state.py",
  "controlsd": "openpilot/selfdrive/controls/controlsd.py",
  "selfdrived": "openpilot/selfdrive/selfdrived/selfdrived.py",
  "paramsd": "openpilot/selfdrive/locationd/paramsd.py",
  "lagd": "openpilot/selfdrive/locationd/lagd.py",
  "locationd": "openpilot/selfdrive/locationd/locationd.py",
  "calibrationd": "openpilot/selfdrive/locationd/calibrationd.py",
  "torqued": "openpilot/selfdrive/locationd/torqued.py",
  "radard": "openpilot/selfdrive/controls/radard.py",
  "plannerd": "openpilot/selfdrive/controls/plannerd.py",
  "dmonitoringd": "openpilot/selfdrive/monitoring/dmonitoringd.py",
  "modeld": "openpilot/selfdrive/modeld/modeld.py",
  "bogpilot_trackd": "openpilot/system/bogpilot/drive_tracking.py",
}


def num_readers() -> int:
  m = re.search(r"^#define\s+NUM_READERS\s+(\d+)", (ROOT / "msgq_repo/msgq/msgq.h").read_text(), re.M)
  assert m is not None
  return int(m.group(1))


def _read(path: str) -> str:
  return (ROOT / path).read_text()


def test_listed_readers_still_read_carstate():
  for name, path in ONROAD_CARSTATE_READERS.items():
    if name == "loggerd":
      # loggerd subscribes to every logged service
      assert re.search(r'"carState": \(True,', _read("openpilot/cereal/services.py")), name
      assert "for (const auto& [_, it] : services)" in _read(path), name
    elif name == "bogpilot_trackd":
      # bogpilot_trackd builds its service list, which names carState, before its SubMaster
      src = _read(path)
      assert '"carState"' in src and 'sm = messaging.SubMaster(services, poll="modelV2")' in src, name
    elif name == "ui":
      # the UI builds its service list, which names carState, before its SubMaster
      src = _read(path)
      assert '"carState",' in src and "self.sm = messaging.SubMaster(_ui_services)" in src, name
    else:
      assert re.search(r"(SubMaster|sub_sock)\([^)]*['\"]carState['\"]", _read(path), re.S), name


def _subscription_calls_with_carstate(path: str) -> list[str]:
  """SubMaster(...) / sub_sock(...) calls in a Python file whose service list names carState."""
  tree = ast.parse(_read(path))
  hits = []
  for node in ast.walk(tree):
    if not isinstance(node, ast.Call):
      continue
    fn = node.func
    fname = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
    if fname not in ("SubMaster", "sub_sock"):
      continue
    consts = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}
    names = {getattr(n, "id", None) or getattr(n, "attr", None) for n in ast.walk(node)
                 if isinstance(n, (ast.Name, ast.Attribute))}
    if "carState" in consts or "IN_CONTROL_SERVICES" in names:
      hits.append(f"{path}:{node.lineno}")
  return hits


def test_updated_does_not_read_carstate_and_runs_only_offroad():
  assert _subscription_calls_with_carstate("openpilot/system/updated/updated.py") == []
  assert "messaging" not in _read("openpilot/system/updated/updated.py")
  pc = _read("openpilot/system/manager/process_config.py")
  assert re.search(r'PythonProcess\("updated", "openpilot\.system\.updated\.updated", only_offroad', pc)


def test_jetlink_does_not_open_its_own_carstate_reader():
  assert _subscription_calls_with_carstate("jetlink/openpilot/stock.py") == ["jetlink/openpilot/stock.py:215"]
  adapter = _read("openpilot/jetlink_adapter.py")
  # the BogPilot adapter overrides in_control() and subscribes to selfdriveState only
  assert "def in_control(self) -> bool:" in adapter
  calls = _subscription_calls_with_carstate("openpilot/jetlink_adapter.py")
  assert calls == [], calls
  assert "messaging.SubMaster(['selfdriveState'])" in adapter
  assert "jetlink_adapter.set_modeld_sm(sm)" in _read("openpilot/selfdrive/modeld/modeld.py")


def test_onroad_carstate_readers_stay_under_the_limit():
  limit = num_readers()
  jetlink_off = len(ONROAD_CARSTATE_READERS)
  jetlink_on = jetlink_off  # Jetlink reads carState from modeld's SubMaster
  assert jetlink_off == 14
  assert jetlink_on <= limit - 1, (jetlink_on, limit)
  assert jetlink_off <= limit - 1, (jetlink_off, limit)


class FakeSM:
  def __init__(self, services, alive=True, valid=True, **fields):
    self.services = list(services)
    self.alive = dict.fromkeys(self.services, alive)
    self.valid = dict.fromkeys(self.services, valid)
    # every message carries the engaged() fields, False unless the test sets them (as a blank cereal message)
    self.data = {s: SimpleNamespace(**{"enabled": False, "latActive": False, "longActive": False, "active": False,
                                       **fields.get(s, {})}) for s in self.services}
    self.updates = []

  def update(self, timeout=100):
    self.updates.append(timeout)

  def all_alive(self, services=None):
    return all(self.alive[s] for s in services or self.services)

  def all_valid(self, services=None):
    return all(self.valid[s] for s in services or self.services)

  def __getitem__(self, s):
    return self.data[s]


MODELD_SERVICES = ["deviceState", "carState", "narrowRoadCameraState", "extrinsicsCalibration", "driverMonitoringState",
                   "carControl", "controlsState", "lateralDelay"]


@pytest.fixture
def adapter(monkeypatch):
  jetlink_adapter = pytest.importorskip("openpilot.jetlink_adapter")
  pytest.importorskip("jetlink.openpilot.stock")
  from openpilot.cereal import messaging
  made = []

  def fake_submaster(services):
    sm = FakeSM(services)
    made.append(sm)
    return sm

  monkeypatch.setattr(messaging, "SubMaster", fake_submaster)
  monkeypatch.setattr(jetlink_adapter, "_modeld_sm", None)
  op = jetlink_adapter.adapter()
  op.made = made
  return op


def _modeld_sm(**kw):
  return FakeSM(MODELD_SERVICES, **kw)


def test_jetlink_reads_carstate_from_modeld(adapter):
  from openpilot import jetlink_adapter
  modeld_sm = _modeld_sm()
  jetlink_adapter.set_modeld_sm(modeld_sm)
  assert adapter.in_control() is False
  assert [sm.services for sm in adapter.made] == [["selfdriveState"]]
  assert modeld_sm.updates == []  # modeld's own SubMaster is never drained by Jetlink


@pytest.mark.parametrize("service,field", [
  ("carControl", "enabled"), ("carControl", "latActive"), ("carControl", "longActive"),
  ("selfdriveState", "enabled"), ("selfdriveState", "active"),
])
def test_jetlink_in_control_when_engaged(adapter, service, field):
  from openpilot import jetlink_adapter
  modeld_sm = _modeld_sm()
  jetlink_adapter.set_modeld_sm(modeld_sm)
  assert adapter.in_control() is False
  target = modeld_sm if service == "carControl" else adapter.made[0]
  setattr(target[service], field, True)
  assert adapter.in_control() is True




@pytest.mark.parametrize("which,service,flag", [
  ("modeld", "carState", "alive"), ("modeld", "carState", "valid"),
  ("modeld", "carControl", "alive"), ("modeld", "carControl", "valid"),
  ("own", "selfdriveState", "alive"), ("own", "selfdriveState", "valid"),
])
def test_jetlink_in_control_when_a_service_is_late_or_invalid(adapter, which, service, flag):
  from openpilot import jetlink_adapter
  # engaged, so only the late or invalid service makes the answer True
  modeld_sm = _modeld_sm(carControl={"enabled": True})
  jetlink_adapter.set_modeld_sm(modeld_sm)
  assert adapter.in_control() is True
  modeld_sm.data["carControl"].enabled = False
  assert adapter.in_control() is False
  target = modeld_sm if which == "modeld" else adapter.made[0]
  getattr(target, flag)[service] = False
  assert adapter.in_control() is True


def test_jetlink_in_control_without_modeld_submaster_opens_nothing(adapter):
  assert adapter.in_control() is True
  assert adapter.made == []
