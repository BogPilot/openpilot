"""BogPilot: no comma cloud telemetry / athena / upload / registration / live-stream integrations."""
import ast
import importlib.util
import pathlib

import pytest

OP = pathlib.Path(__file__).resolve().parents[3]  # .../openpilot
REMOVED_PROCS = {"manage_athenad", "uploader", "webrtcd", "stream_encoderd"}
REMOVED_MODULES = ["openpilot.system.athena.athenad", "openpilot.system.athena.manage_athenad",
                   "openpilot.system.athena.rpc", "openpilot.system.loggerd.uploader", "openpilot.system.webrtc.webrtcd"]
FORBIDDEN_IMPORTS = ("openpilot.system.athena.athenad", "openpilot.system.athena.manage_athenad", "openpilot.system.athena.rpc",
                     "openpilot.system.loggerd.uploader", "openpilot.system.webrtc")
NON_UI_RUNTIME = ["system", "selfdrive/controls", "selfdrive/car", "selfdrive/pandad", "selfdrive/locationd",
                  "selfdrive/modeld", "selfdrive/monitoring", "selfdrive/selfdrived", "common"]


def _runtime_py():
  for sub in NON_UI_RUNTIME:
    for p in (OP / sub).rglob("*.py"):
      if "/test" not in str(p.relative_to(OP)):
        yield p


def _imports(p):
  for node in ast.walk(ast.parse(p.read_text(), str(p))):
    if isinstance(node, ast.Import):
      yield from (a.name for a in node.names)
    elif isinstance(node, ast.ImportFrom) and node.module:
      yield node.module


def test_no_cloud_processes():
  src = (OP / "system/manager/process_config.py").read_text()
  for name in REMOVED_PROCS:
    assert f'"{name}"' not in src, name
  assert "IsLiveStreaming" not in src


@pytest.mark.parametrize("mod", REMOVED_MODULES)
def test_executable_modules_removed(mod):
  try:
    spec = importlib.util.find_spec(mod)
  except ModuleNotFoundError:
    spec = None
  assert spec is None


def test_no_runtime_imports_of_cloud_modules():
  bad = [(str(p.relative_to(OP)), m) for p in _runtime_py() for m in _imports(p) if m.startswith(FORBIDDEN_IMPORTS)]
  assert bad == []


def test_manager_has_no_registration_or_network():
  src = (OP / "system/manager/manager.py").read_text()
  assert "register(" not in src and "athena" not in src
  ident = (OP / "system/manager/local_identity.py").read_text()
  for tok in ("requests", "api_get", "jwt", "http", "athena", "unlink", "remove("):
    assert tok not in ident, tok


def test_hardwared_has_no_registration_gate():
  src = (OP / "system/hardware/hardwared.py").read_text()
  assert "registered_device" not in src and "athena" not in src


def test_tombstoned_local_only():
  src = (OP / "system/tombstoned.py").read_text()
  assert "is_registered_device" not in src and "athena" not in src and "commaai" not in src


def test_registration_and_ui_cloud_components_are_removed():
  for relative in ("system/athena/registration.py", "common/api.py", "selfdrive/ui/lib/prime_state.py",
                   "selfdrive/ui/widgets/pairing_dialog.py", "selfdrive/ui/layouts/settings/firehose.py"):
    assert not (OP / relative).exists(), relative


def test_local_dongle_id_reuses_and_never_deletes(tmp_path, monkeypatch):
  import openpilot.system.manager.local_identity as li

  class P:
    def __init__(self, v): self.v = {"DongleId": v} if v else {}
    def get(self, k): return self.v.get(k)
    def put(self, k, v, block=False): self.v[k] = v
  monkeypatch.setattr(li.Paths, "persist_root", staticmethod(lambda: str(tmp_path)))
  assert li.local_dongle_id(P("abc123")) == "abc123"
  assert li.local_dongle_id(P(None)) == li.UNREGISTERED_DONGLE_ID
  (tmp_path / "comma").mkdir()
  (tmp_path / "comma/dongle_id").write_text("persist1\n")
  p = P(None)
  assert li.local_dongle_id(p) == "persist1" and p.v["DongleId"] == "persist1"
  assert (tmp_path / "comma/dongle_id").exists()


def test_deleter_uses_local_route_dirs():
  from openpilot.system.loggerd import deleter, route_dirs
  assert deleter.listdir_by_creation is route_dirs.listdir_by_creation


REPO = OP.parent
NETWORK_TOKENS = ("requests", "urllib", "http.client", "socket", "websocket", "jwt", "api_get", "common.api", "Api(")


@pytest.mark.parametrize("rel", ["system/manager/manager.py", "system/manager/local_identity.py",
                                 "system/manager/process_config.py", "system/tombstoned.py", "system/loggerd/deleter.py",
                                 "system/loggerd/route_dirs.py"])
def test_startup_paths_have_no_network_identity_upload_or_crash_reporting(rel):
  mods = set(_imports(OP / rel))
  assert not any(m.split(".")[0] in ("requests", "urllib", "socket", "websocket", "jwt", "http") for m in mods), mods
  assert "openpilot.common.api" not in mods


def test_pigeond_no_comma_agps_proxy_but_keeps_public_ublox_assist():
  src = (OP / "system/ubloxd/pigeond.py").read_text()
  assert "openpilot.common.api" not in set(_imports(OP / "system/ubloxd/pigeond.py"))
  assert "/assist" not in src and "get_token" not in src and "DongleId" not in src
  assert "online-live2.services.u-blox.com" in src and "AssistNowToken" in src  # user-owned public u-blox service
  assert "save_almanac" in src  # local almanac backup preserved


def test_no_teleoprtc_or_websocket_dependency():
  assert not (REPO / "teleoprtc_repo").exists()
  for rel in ["pyproject.toml", "uv.lock", "SConstruct", "launch_chffrplus.sh", "tools/bogpilot/rc_package.py",
              "tools/bogpilot/rc_build_gate.py"]:
    s = (REPO / rel).read_text()
    assert "teleoprtc" not in s and "websocket" not in s, rel


def test_comma_account_dev_tools_removed():
  for rel in ["openpilot/tools/lib/auth.py", "openpilot/tools/lib/bootlog.py", "tools/scripts/ssh.py"]:
    assert not (REPO / rel).exists(), rel
  op = (REPO / "tools/op.sh").read_text()
  assert "lib/auth.py" not in op and "scripts/ssh.py" not in op


def test_camerad_keeps_onroad_and_driverview():
  from openpilot.system.manager import process_config as pc
  assert pc.driverview(True, None, None) is True  # onroad: started => camera runs
  src = (OP / "system/manager/process_config.py").read_text()
  assert '["./camerad"], driverview,' in src


def test_hardwared_only_registration_gate_removed():
  src = (OP / "system/hardware/hardwared.py").read_text()
  for keep in ('onroad_conditions["ignition"]', "device_temp_good", "device_temp_engageable", "not_flashing_chestnut"):
    assert keep in src, keep


def test_retired_athena_namespace_has_no_stub():
  from pathlib import Path
  root = Path(__file__).resolve().parents[4]
  assert not (root / "openpilot/system/athena/__init__.py").exists()


# --- openpilot 1.0 merge: comma server paths that 1.0 added or changed stay out of this branch ---
OP10_REMOVED_FILES = [
  "system/webrtc/bridge.py",                 # 1.0 live-stream bridge (laptop <-> device over webrtcd)
  "system/webrtc/device/messaging.py",       # 1.0 live-stream messaging channel
  "system/webrtc/device/bitrate.py",         # 1.0 live-stream bitrate control
  "selfdrive/ui/lib/notifications.py",       # 1.0 notifications list (filled from comma connect)
  "selfdrive/ui/lib/prime_state.py",         # account status + "uploads ignored" alert
  "selfdrive/ui/lib/api_helpers.py",         # comma API helpers for the UI
  "system/athena/manage_athenad.py",         # 1.0 makes athena always-run
  "system/loggerd/uploader.py",
  "common/api.py",
]
OP10_FORBIDDEN_IMPORT_PREFIXES = (
  "openpilot.common.api", "openpilot.system.athena", "openpilot.system.webrtc", "openpilot.system.loggerd.uploader",
  "openpilot.selfdrive.ui.lib.prime_state", "openpilot.selfdrive.ui.lib.notifications", "openpilot.selfdrive.ui.lib.api_helpers",
  "teleoprtc", "sentry_sdk", "hf_xet",
)
OP10_FORBIDDEN_STRINGS = ("api.commadotai.com", "athena.comma.ai", "API_HOST", "Offroad_UploadsIgnored", "UploadsIgnored")
RUNTIME_DIRS_ALL = ["system", "selfdrive", "common", "cereal"]  # UI included; tools/ (laptop-only dev tools) excluded


def _all_runtime_py():
  for sub in RUNTIME_DIRS_ALL:
    for p in (OP / sub).rglob("*.py"):
      rel = str(p.relative_to(OP))
      if "/test" not in rel and "/tests/" not in rel:
        yield p


@pytest.mark.parametrize("rel", OP10_REMOVED_FILES)
def test_op10_server_files_absent(rel):
  assert not (OP / rel).exists(), rel


def test_op10_no_runtime_imports_of_server_modules():
  bad = [(str(p.relative_to(OP)), m) for p in _all_runtime_py() for m in _imports(p) if m.startswith(OP10_FORBIDDEN_IMPORT_PREFIXES)]
  assert bad == []


def test_op10_no_comma_server_strings_in_runtime():
  bad = []
  for p in _all_runtime_py():
    s = p.read_text()
    bad += [(str(p.relative_to(OP)), tok) for tok in OP10_FORBIDDEN_STRINGS if tok in s]
  for rel in ("selfdrive/selfdrived/alerts_offroad.json", "common/params_keys.h"):
    s = (OP / rel).read_text()
    bad += [(rel, tok) for tok in OP10_FORBIDDEN_STRINGS if tok in s]
  assert bad == []


def test_op10_no_notifications_or_uploads_ignored_params():
  keys = (OP / "common/params_keys.h").read_text()
  # (the stock Athenad* keys stay: loggerd writes AthenadRecentlyViewedRoutes locally, nothing reads it on this branch)
  for k in ('"Notifications"', '"Offroad_UploadsIgnored"'):
    assert k not in keys, k


def test_op10_no_lfs_upload_client_or_live_stream_processes():
  assert not (REPO / "lfs.py").exists() and not (REPO / "tools/lfs.sh").exists()  # 1.0 LFS client with pre-push uploads
  py = (REPO / "pyproject.toml").read_text()
  assert "hf-xet" not in py and "teleoprtc" not in py
  src = (OP / "system/manager/process_config.py").read_text()
  for name in ("manage_athenad", "uploader", "webrtcd", "livestream", "IsLiveStreaming"):
    assert name not in src, name
  # 1.0 removed the messaging bridge (zmq, network) and the modem process; neither comes back here
  for name in ('"bridge"', '"modem"', "cereal/messaging", "hardware.comma.modem"):
    assert name not in src, name


def test_op10_no_navigation():
  # 1.0 navigation (navd routes and mapsd tiles from comma's servers) is stripped on non -connect branches,
  # in one separate commit so -connect can keep it by reverting that commit
  assert not (OP / "selfdrive/navigation").exists()
  assert not (OP / "selfdrive/ui/mici/onroad/navigation.py").exists()
  src = (OP / "system/manager/process_config.py").read_text()
  for name in ('"navd"', '"mapsd"', "selfdrive.navigation", "NavigationEnabled"):
    assert name not in src, name
  keys = (OP / "common/params_keys.h").read_text()
  assert '"NavigationEnabled"' not in keys
  # the UI hooks for it: the navigation toggle, the destination check and the 1.0 navInstruction subscription
  for rel in ("selfdrive/ui/ui_state.py", "selfdrive/ui/mici/layouts/settings/developer.py"):
    ui = (OP / rel).read_text()
    for name in ("NavigationEnabled", "navigation_enabled", "nav_destination_set", '"navInstruction"'):
      assert name not in ui, (rel, name)
