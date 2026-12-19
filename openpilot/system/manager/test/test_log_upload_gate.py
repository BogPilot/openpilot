"""BogPilot Log Upload next to the restored comma connect: a narrow, separate uploader.

  - the set of runtime modules that import a network library is frozen (comma connect's restored modules, the
    earlier BogPilot ones, and log_upload/client.py); a new one has to be added here on purpose
  - inside the feature, only client.py imports a network library, and its only host is realdata.bogpilot.app
  - one BogPilot process, gated by common.manager_condition (offroad AND its own switch), separate from the comma
    uploader's gate (comma pairing, NoUploads / DisableOnroadUploads), in both directions
  - with no queued request, the uploader process sends nothing; parked + Wi-Fi only, 8 MB chunks, 2 MB/s, 6 GB guard
"""
import ast
import pathlib
import re

OP = pathlib.Path(__file__).resolve().parents[3]  # .../openpilot
PKG = OP / "system/bogpilot/log_upload"
NET_ROOTS = ("requests", "urllib", "socket", "websocket", "jwt", "http", "aiohttp", "httpx", "ssl", "ftplib", "smtplib")
NON_UI_RUNTIME = ["system", "selfdrive/controls", "selfdrive/car", "selfdrive/pandad", "selfdrive/locationd",
                  "selfdrive/modeld", "selfdrive/monitoring", "selfdrive/selfdrived", "common"]
# Frozen on the comma connect restore (athena, registration, uploader, webrtc), the earlier BogPilot modules
# (OSM map data, model installer) and the one BogPilot Log Upload client.
NETWORK_MODULES = {
  "common/api.py",
  "common/bogpilot_models/installer.py",
  "common/bogpilot_models/source.py",
  "common/esim/lpa.py",
  "common/hardware/comma/agnos.py",
  "common/hardware/comma/hardware.py",
  "common/logging_extra.py",
  "system/athena/athenad.py",
  "system/athena/registration.py",
  "system/bogpilot/log_upload/client.py",
  "system/bogpilot/osm/cell_fetch.py",
  "system/bogpilot/osm/installer.py",
  "system/bogpilot/osm/mapbox.py",
  "system/bogpilot/osm/resume.py",
  "system/bogpilot/osm/scheduler.py",
  "system/loggerd/uploader.py",
  "system/ubloxd/pigeond.py",
  "system/ui/mici_setup.py",
  "system/ui/tici_setup.py",
  "system/webrtc/helpers.py",
  "system/webrtc/webrtcd.py",
}


def _imports(p):
  for node in ast.walk(ast.parse(p.read_text(), str(p))):
    if isinstance(node, ast.Import):
      yield from (a.name for a in node.names)
    elif isinstance(node, ast.ImportFrom) and node.module:
      yield node.module


def _net(p):
  try:
    return any(m.split(".")[0] in NET_ROOTS for m in _imports(p))
  except SyntaxError:
    return False


def test_network_module_set_is_frozen():
  found = set()
  for sub in NON_UI_RUNTIME:
    for p in (OP / sub).rglob("*.py"):
      rel = str(p.relative_to(OP))
      if "/test" in rel:
        continue
      if _net(p):
        found.add(rel)
  assert found == NETWORK_MODULES


def test_only_client_talks_to_the_network_inside_the_feature():
  for p in PKG.rglob("*.py"):
    rel = str(p.relative_to(OP))
    if "/tests/" in rel:
      continue
    assert _net(p) == rel.endswith("log_upload/client.py"), rel


def test_one_allowed_host_and_https_only():
  src = (PKG / "client.py").read_text()
  hosts = set(re.findall(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:app|com|net|org|io|ai|dev)\b", src))
  assert hosts == {"realdata.bogpilot.app"}, hosts
  from openpilot.system.bogpilot.log_upload import client
  assert client.BASE_URL == "https://realdata.bogpilot.app/v1" and client.LOOPBACK == {"127.0.0.1", "localhost", "::1"}
  assert "allow_redirects=False" in src and "verify=True" in src and "trust_env = False" in src
  for p in PKG.rglob("*.py"):
    if p.name != "client.py" and "/tests/" not in str(p):
      assert "realdata.bogpilot.app" not in p.read_text() or p.name == "__init__.py", p


def test_no_comma_or_athena_endpoints():
  for p in PKG.rglob("*.py"):
    if "/tests/" in str(p):
      continue
    s = p.read_text().lower()
    for tok in ("athena", "commadotai", "api.comma.ai", "comma.ai/", "connect.comma", "useradmin"):
      assert tok not in s, (p, tok)


def test_one_bogpilot_process_with_its_own_gate():
  src = (OP / "system/manager/process_config.py").read_text()
  assert src.count('"bogpilot_log_uploadd"') == 1
  assert 'PythonProcess("bogpilot_log_uploadd", "openpilot.system.bogpilot.log_upload.uploaderd", bogpilot_log_upload_wanted)' in src
  assert 'PythonProcess("uploader", "openpilot.system.loggerd.uploader", uploads_allowed)' in src
  from openpilot.system.manager import process_config as pc
  from openpilot.system.bogpilot.log_upload import common
  (p,) = [x for x in pc.procs if x.name == "bogpilot_log_uploadd"]
  assert p.should_run is common.manager_condition
  (u,) = [x for x in pc.procs if x.name == "uploader"]
  assert u.should_run is pc.uploads_allowed


class _Params:
  def __init__(self, **kv):
    self.kv = {k: (v if isinstance(v, str) else ("1" if v else "0")) for k, v in kv.items()}

  def get(self, key):
    return self.kv.get(key)

  def get_bool(self, key):
    return self.kv.get(key) == "1"


def test_independent_of_comma_upload_settings(tmp_path, monkeypatch):
  """Neither gate moves the other: comma pairing and the comma upload defaults can change without touching BogPilot
  Log Upload, and an unpaired device can still use it."""
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  monkeypatch.setenv("BOGPILOT_COMMA_ACCOUNT_PATH", str(tmp_path / "comma_account"))
  from openpilot.system.bogpilot.log_upload import common
  from openpilot.system.manager import comma_consent
  from openpilot.system.manager import process_config as pc
  combos = [_Params(PrimeType="0"), _Params(PrimeType="0", DeviceManagement=True, NoUploads=True),
            _Params(PrimeType="0", DeviceManagement=True, NoUploads=True, DisableOnroadUploads=True),
            _Params(), _Params(PrimeType="-1"), _Params(PrimeType="-1", DeviceManagement=True, NoUploads=True)]
  assert pc.uploads_allowed(False, combos[0], None) is False  # paired, but the driver has not allowed the account yet
  account = comma_consent.account_id("google_synthetic000a", None)
  comma_consent.note_account(account)
  comma_consent.save_choice(True, account)
  assert pc.uploads_allowed(False, combos[0], None) is True and pc.uploads_allowed(False, combos[1], None) is False
  assert pc.uploads_allowed(False, combos[3], None) is False and pc.uploads_allowed(False, combos[4], None) is False
  for on in (False, True):
    common.set_enabled(on)
    for prm in combos:
      assert common.manager_condition(False, prm, None) is on
      assert common.manager_condition(True, prm, None) is False
  for prm in combos:
    common.set_enabled(False)
    off = [pc.uploads_allowed(s, prm, None) for s in (False, True)]
    common.set_enabled(True)
    assert [pc.uploads_allowed(s, prm, None) for s in (False, True)] == off


def test_uploader_rules_kept():
  from openpilot.system.bogpilot.log_upload import uploaderd as U
  assert U.CHUNK_SIZE == 2 * 1024 * 1024 and U.MAX_CHUNK_SIZE == 8 * 1024 * 1024 and U.RATE_CAP_BPS == 2 * 1024 * 1024 and U.MIN_FREE_BYTES == 6 * 1024 ** 3
  ok = U.network_ok_from_device_state

  class DS:
    def __init__(self, t, metered=False):
      self.networkType, self.networkMetered = t, metered
  assert ok(DS("wifi"))[0] and ok(DS("ethernet"))[0]
  assert not ok(DS("wifi", metered=True))[0] and not ok(DS("cell4G"))[0] and not ok(DS("none"))[0] and not ok(None)[0]


def test_gate_off_by_default_and_never_onroad(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_PARAMS_DIR", str(tmp_path))
  from openpilot.system.bogpilot.log_upload import common
  assert common.manager_condition(False, None, None) is False
  assert common.manager_condition(True, None, None) is False
  common.set_enabled(True)
  assert common.manager_condition(False, None, None) is True
  assert common.manager_condition(True, None, None) is False


def test_no_request_no_traffic(tmp_path, monkeypatch):
  monkeypatch.setenv("BOGPILOT_UPLOAD_ROOT", str(tmp_path / "up"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_STATUS", str(tmp_path / "st.json"))
  monkeypatch.setenv("BOGPILOT_UPLOAD_LOG_ROOT", str(tmp_path))
  from openpilot.system.bogpilot.log_upload import uploaderd
  calls = []

  class Spy:
    def __getattr__(self, name):
      calls.append(name)
      raise AssertionError(name)
  up = uploaderd.Uploader(client_factory=lambda tok: Spy(), network=lambda: (True, ""))
  for _ in range(5):
    assert up.step() == "idle"
  assert calls == []


def test_token_and_upload_state_never_in_settings_backups():
  from openpilot.system.bogpilot import settings_backup
  from openpilot.system.bogpilot.log_upload import common
  assert "device_token" not in settings_backup.SETTING_KEYS
  assert common.ENABLE_KEY not in settings_backup.SETTING_KEYS
  assert str(common.upload_root()).startswith("/data/bogpilot_upload")
