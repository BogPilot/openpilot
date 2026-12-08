"""comma Connect is back (registration, athena, uploader, live stream, pairing UI), behind BogPilot's own gates."""
import ast
import pathlib

import pytest

OP = pathlib.Path(__file__).resolve().parents[3]  # .../openpilot
REPO = OP.parent
CLOUD_PROCS = ("manage_athenad", "uploader", "webrtcd", "stream_encoderd")
RESTORED = ["system/athena/athenad.py", "system/athena/manage_athenad.py", "system/athena/rpc.py",
            "system/athena/registration.py", "common/api.py", "system/loggerd/uploader.py", "system/webrtc/webrtcd.py",
            "selfdrive/ui/lib/prime_state.py", "selfdrive/ui/lib/api_helpers.py", "selfdrive/ui/widgets/pairing_dialog.py",
            "selfdrive/ui/widgets/setup.py", "selfdrive/ui/mici/layouts/settings/device/prime.py"]
STAYS_OUT = ["selfdrive/ui/layouts/settings/firehose.py", "selfdrive/ui/mici/layouts/settings/firehose.py",
             "selfdrive/ui/widgets/prime.py", "system/manager/local_identity.py"]
NETWORK_MODULES = ("requests", "urllib", "socket", "websocket", "jwt", "http")


def _imports(p):
  for node in ast.walk(ast.parse(p.read_text(), str(p))):
    if isinstance(node, ast.Import):
      yield from (a.name for a in node.names)
    elif isinstance(node, ast.ImportFrom) and node.module:
      yield node.module


class FakeParams:
  """Just enough of Params for the manager gates (get / get_bool over a dict of strings)."""

  def __init__(self, **values):
    self.store = {k: str(v) for k, v in values.items()}

  def get(self, key):
    return self.store.get(key)

  def get_bool(self, key):
    return self.store.get(key) in ("1", "true")


def test_restored_files_exist_and_firehose_stays_out():
  for rel in RESTORED:
    assert (OP / rel).is_file(), rel
  for rel in STAYS_OUT:
    assert not (OP / rel).exists(), rel
  assert (REPO / "teleoprtc_repo/teleoprtc/stream.py").is_file()


def test_cloud_processes_are_started_by_the_manager():
  src = (OP / "system/manager/process_config.py").read_text()
  for name in CLOUD_PROCS:
    assert f'"{name}"' in src, name
  assert 'DaemonProcess("manage_athenad", "openpilot.system.athena.manage_athenad", "AthenadPid", condition=comma_link_allowed)' in src
  assert 'PythonProcess("uploader", "openpilot.system.loggerd.uploader", uploads_allowed)' in src
  assert "IsLiveStreaming" in src
  assert '["./camerad"], or_(driverview, livestream),' in src


# ---- paired gating (nothing goes to comma until the device is paired) -------------------------------------------------

@pytest.mark.parametrize("value,expected", [(None, False), (-2, False), (-1, False), ("-1", False), ("junk", False),
                                            (0, True), ("0", True), (2, True), (5, True)])
def test_is_paired_reads_the_prime_type_the_ui_keeps(value, expected):
  from openpilot.system.manager.pairing import is_paired
  assert is_paired(FakeParams(PrimeType=value) if value is not None else FakeParams()) is expected


def test_pairing_ui_needs_neither_athenad_nor_the_uploader():
  """The QR is made on the device (own key, comma's API), so unpaired devices can pair with athenad and the uploader off."""
  for rel in ["selfdrive/ui/widgets/pairing_dialog.py", "selfdrive/ui/lib/prime_state.py", "selfdrive/ui/lib/api_helpers.py",
              "selfdrive/ui/mici/layouts/settings/device/prime.py", "selfdrive/ui/widgets/setup.py"]:
    mods = set(_imports(OP / rel))
    assert not {m for m in mods if m.startswith("openpilot.system.athena.athenad") or m.startswith("openpilot.system.loggerd")
                or m.startswith("openpilot.system.athena.manage_athenad")}, (rel, mods)


def test_pairing_token_is_made_on_the_device(monkeypatch):
  jwt = pytest.importorskip("jwt")
  rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
  from cryptography.hazmat.primitives import serialization
  key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
  from openpilot.common import api
  monkeypatch.setattr(api, "get_key_pair", lambda: ("RS256", key, "unused"))   # throwaway key, never a device key
  token = api.Api("synthetic-id").get_token({"pair": True})
  claims = jwt.decode(token, options={"verify_signature": False})
  assert claims["pair"] is True and claims["identity"] == "synthetic-id"


def test_manager_registers_and_skips_cloud_processes_without_an_id():
  src = (OP / "system/manager/manager.py").read_text()
  assert "from openpilot.system.athena.registration import register, UNREGISTERED_DONGLE_ID" in src
  assert "reg_res = register(show_spinner=True)" in src
  assert 'ignore += ["manage_athenad", "uploader"]' in src
  assert "local_identity" not in src


def test_hardwared_holds_an_unregistered_device_and_keeps_other_gates():
  src = (OP / "system/hardware/hardwared.py").read_text()
  assert 'startup_conditions["registered_device"]' in src and "UNREGISTERED_DONGLE_ID" in src
  for keep in ('onroad_conditions["ignition"]', "device_temp_good", "device_temp_engageable", "not_flashing_chestnut"):
    assert keep in src, keep


def test_pyproject_has_the_stock_connect_pins():
  pyproject = (REPO / "pyproject.toml").read_text()
  for pin in ("PyJWT[crypto]", "websocket_client", "teleoprtc"):
    assert pin in pyproject, pin
  assert 'teleoprtc = { path = "teleoprtc_repo", editable = true }' in pyproject
  assert "teleoprtc" in (REPO / "launch_chffrplus.sh").read_text()


# ---- BogPilot's Disable Uploads gate (NoUploads / DisableOnroadUploads, default off = stock) ----------------------------

@pytest.fixture
def no_uploads():
  from openpilot.system.manager.nouploads import no_uploads as gate
  return gate


@pytest.mark.parametrize("onroad", [False, True])
def test_uploads_run_by_default(no_uploads, onroad):
  assert no_uploads(FakeParams(), onroad) is False
  assert no_uploads(FakeParams(DeviceManagement=1), onroad) is False


@pytest.mark.parametrize("onroad", [False, True])
def test_disable_uploads_stops_the_uploader(no_uploads, onroad):
  assert no_uploads(FakeParams(DeviceManagement=1, NoUploads=1), onroad) is True


def test_disable_onroad_only_stops_it_only_while_driving(no_uploads):
  params = FakeParams(DeviceManagement=1, NoUploads=1, DisableOnroadUploads=1)
  assert no_uploads(params, True) is True
  assert no_uploads(params, False) is False


def test_disable_uploads_needs_its_parent_and_tuning_level(no_uploads):
  assert no_uploads(FakeParams(DeviceManagement=0, NoUploads=1), False) is False  # parent off: ignored, as NoLogging
  assert no_uploads(FakeParams(DeviceManagement=1, NoUploads=1, TuningLevelConfirmed=1, TuningLevel=1), False) is False  # level 2 row
  assert no_uploads(FakeParams(DeviceManagement=1, NoUploads=1, TuningLevelConfirmed=1, TuningLevel=2), False) is True


def test_uploader_never_sends_local_crash_files_and_shares_route_helpers(tmp_path):
  from openpilot.system.loggerd import route_dirs, uploader
  assert uploader.Uploader("x", str(tmp_path)).immediate_folders == ["boot/"]
  assert uploader.listdir_by_creation is route_dirs.listdir_by_creation
  assert uploader.UPLOAD_ATTR_NAME == route_dirs.UPLOAD_ATTR_NAME


def test_deleter_uses_local_route_dirs():
  from openpilot.system.loggerd import deleter, route_dirs
  assert deleter.listdir_by_creation is route_dirs.listdir_by_creation


# ---- what stays local ------------------------------------------------------------------------------------------------

def test_tombstoned_keeps_crash_files_on_the_device():
  src = (OP / "system/tombstoned.py").read_text()
  assert "is_registered_device" not in src and "athena" not in src and "commaai" not in src


@pytest.mark.parametrize("rel", ["system/manager/manager.py", "system/manager/process_config.py", "system/tombstoned.py",
                                 "system/loggerd/deleter.py", "system/loggerd/route_dirs.py"])
def test_startup_modules_have_no_network_imports(rel):
  mods = set(_imports(OP / rel))
  assert not any(m.split(".")[0] in NETWORK_MODULES for m in mods), mods
  assert "openpilot.common.api" not in mods


def test_pigeond_keeps_public_ublox_assist_without_the_comma_proxy():
  src = (OP / "system/ubloxd/pigeond.py").read_text()
  assert "openpilot.common.api" not in set(_imports(OP / "system/ubloxd/pigeond.py"))
  assert "/assist" not in src and "get_token" not in src and "DongleId" not in src
  assert "online-live2.services.u-blox.com" in src and "AssistNowToken" in src
  assert "save_almanac" in src


def test_comma_account_dev_tools_stay_removed():
  for rel in ["openpilot/tools/lib/auth.py", "openpilot/tools/lib/bootlog.py", "tools/scripts/ssh.py"]:
    assert not (REPO / rel).exists(), rel
  op = (REPO / "tools/op.sh").read_text()
  assert "lib/auth.py" not in op and "scripts/ssh.py" not in op


# ---- pairing UI: comma 3X and comma 4 -------------------------------------------------------------------------------

def test_pairing_ui_is_on_both_devices_and_has_no_firehose():
  tici = (OP / "selfdrive/ui/layouts/settings/device.py").read_text()
  mici = (OP / "selfdrive/ui/mici/layouts/settings/device/device_layout.py").read_text()
  assert "PairingDialog" in tici and "Pair Device" in tici and '"comma connect"' in tici
  assert "PairBigButton" in mici and "PrimeScroller" in mici
  home = (OP / "selfdrive/ui/layouts/home.py").read_text()
  assert "SetupWidget" in home and "needs_pairing" in home
  setup = (OP / "selfdrive/ui/widgets/setup.py").read_text()
  assert "layouts.settings.firehose" not in setup and "fire.png" not in setup
  assert "Offroad_Pairing" in (OP / "selfdrive/selfdrived/alerts_offroad.json").read_text()


def test_pairing_state_polls_slowly_once_paired():
  src = (OP / "selfdrive/ui/lib/prime_state.py").read_text()
  assert "FETCH_INTERVAL = 5.0" in src and "PAIRED_FETCH_INTERVAL = 60.0" in src


def test_camerad_keeps_onroad_and_driverview():
  from openpilot.system.manager import process_config as pc
  assert pc.driverview(True, None, None) is True  # onroad: started => camera runs
