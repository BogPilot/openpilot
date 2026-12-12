"""Manual Clear saved comma account: what is cleared, what is kept, when the row shows."""
from pathlib import Path

import pytest

from openpilot.system.bogpilot import clear_account as ca

STOCK = {"PairingEmail", "PairingProvider", "PrimeType", "AccessToken", "ApiCache_Device", "ApiCache_FirehoseStats", "ApiCache_DriveStats",
         "ApiCache_NavDestinations", "DongleId", "HardwareSerial", "KonikDongleId", "StockDongleId", "BogPilotDongleId", "GithubSshKeys",
         "GithubUsername", "NoUploads", "TuningLevel"}


class DirParams:
  """Params-like object backed by a directory (one file per key, as on the device)."""
  def __init__(self, root: Path, known=None):
    self.root = root
    root.mkdir(parents=True, exist_ok=True)
    self.known = set(STOCK) if known is None else set(known)
    self.removed = []
    self.reads = []

  def check_key(self, key):
    if key not in self.known:
      raise KeyError(key)

  def get(self, key, *a, **k):
    self.check_key(key)
    self.reads.append(key)
    p = self.root / key
    if not p.exists():
      return None
    text = p.read_text()
    return int(text) if key == "PrimeType" else text

  def remove(self, key):
    self.check_key(key)
    self.removed.append(key)
    (self.root / key).unlink(missing_ok=True)


FAKE = {"PairingEmail": "person@example.invalid", "PairingProvider": "example.invalid", "PrimeType": "1", "AccessToken": "1",
        "ApiCache_Device": "{}", "ApiCache_FirehoseStats": "{}", "ApiCache_DriveStats": "{}", "ApiCache_NavDestinations": "[]"}
KEPT = {"DongleId": "0000000000000000", "HardwareSerial": "test-only-serial", "KonikDongleId": "test-only-konik", "StockDongleId": "test-only-stock",
        "BogPilotDongleId": "test-only-bp", "GithubSshKeys": "test-only-key", "GithubUsername": "test-only-user", "NoUploads": "0", "TuningLevel": "2"}


@pytest.fixture
def params(tmp_path):
  p = DirParams(tmp_path / "d")
  for k, v in {**FAKE, **KEPT}.items():
    (p.root / k).write_text(v)
  return p


def test_clears_the_account_keys_and_keeps_everything_else(params):
  res = ca.clear_saved_account(params, cloud_free=True)
  assert res["status"] == "cleared" and res["errors"] == []
  assert sorted(res["cleared"]) == sorted(FAKE)
  for key in FAKE:
    assert not (params.root / key).exists(), key
  for key, value in KEPT.items():
    assert (params.root / key).read_text() == value, key
  assert sorted(params.removed) == sorted(FAKE)


def test_the_list_never_includes_device_identity_or_keys():
  assert not set(ca.ACCOUNT_KEYS) & ca.NEVER_CLEARED
  assert {"DongleId", "HardwareSerial", "GithubSshKeys"} <= ca.NEVER_CLEARED
  assert {"PairingEmail", "PairingProvider", "PrimeType", "AccessToken"} <= set(ca.ACCOUNT_KEYS)
  assert all(k.startswith("ApiCache_") for k in ca.ACCOUNT_KEYS if k.startswith("Api"))


def test_a_second_clear_removes_nothing(params):
  ca.clear_saved_account(params, cloud_free=True)
  params.removed.clear()
  res = ca.clear_saved_account(params, cloud_free=True)
  assert res["cleared"] == [] and params.removed == []


def test_cloud_build_is_a_no_op(params):
  res = ca.clear_saved_account(params, cloud_free=False)
  assert res["status"] == "cloud-build" and res["cleared"] == [] and params.removed == []
  assert (params.root / "PairingEmail").exists()


def test_this_tree_is_a_cloud_build():
  # bogpilot-tesla-connect carries athena and the comma uploader: the Clear saved comma account row stays hidden and
  # clearing is a no-op here, so the paired account comma connect uses is never removed from this menu
  assert not ca.is_cloud_free()


def test_unknown_key_is_skipped(params):
  params.known.discard("ApiCache_Device")
  res = ca.clear_saved_account(params, cloud_free=True)
  assert "ApiCache_Device" not in res["cleared"] and res["status"] == "cleared"


def test_a_failing_key_is_reported_and_the_rest_still_clear(params, monkeypatch):
  real = params.remove

  def failing(key):
    if key == "PrimeType":
      raise OSError("disk")
    real(key)
  monkeypatch.setattr(params, "remove", failing)
  res = ca.clear_saved_account(params, cloud_free=True)
  assert res["status"] == "error" and res["errors"] == ["PrimeType: OSError"]
  assert (params.root / "PrimeType").exists() and not (params.root / "PairingEmail").exists()


def test_values_are_never_returned(params):
  res = ca.clear_saved_account(params, cloud_free=True)
  assert "example.invalid" not in repr(res) and "example.invalid" not in repr(res)


@pytest.mark.parametrize("key,value", [("PairingEmail", "person@example.invalid"), ("PairingProvider", "example.invalid"), ("PrimeType", "0"),
                                       ("PrimeType", "2")])
def test_row_shows_when_any_account_value_is_set(tmp_path, key, value):
  p = DirParams(tmp_path / "d")
  assert not ca.row_visible(p, cloud_free=True)
  (p.root / key).write_text(value)
  assert ca.row_visible(p, cloud_free=True)


def test_row_hidden_without_account_info(tmp_path):
  p = DirParams(tmp_path / "d")
  for key, value in {**KEPT, "PairingEmail": "", "PrimeType": "-1"}.items():
    (p.root / key).write_text(value)
  assert not ca.has_saved_account(p)   # device ids, empty email and "not paired" do not count


def test_row_hidden_on_a_cloud_build(params):
  assert ca.has_saved_account(params)
  assert not ca.row_visible(params, cloud_free=False)


def test_row_hides_after_a_clear(params):
  assert ca.row_visible(params, cloud_free=True)
  ca.clear_saved_account(params, cloud_free=True)
  assert not ca.row_visible(params, cloud_free=True)


def test_nothing_runs_at_import_or_by_itself(params):
  # the module only defines functions: importing it read no params; a visibility check reads only the three account keys
  params.reads.clear()
  ca.has_saved_account(params)
  assert set(params.reads) <= {"PairingEmail", "PairingProvider", "PrimeType"}
  assert not params.removed
