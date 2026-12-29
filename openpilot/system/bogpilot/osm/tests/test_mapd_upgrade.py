"""Tests for mapd v2 upgrade resilience: compatible-previous fallback, resumable background download + atomic swap,
rate-limited install failure logging, non-blocking prefetch during BogPilot update, Map Data page warning, and
compact cscMapPath logging on BogPilotPlan."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.system.bogpilot.osm import installer as I
from openpilot.system.bogpilot.osm import map_data_controller as M
from openpilot.system.bogpilot.osm import supervisor as S
from openpilot.system.bogpilot.osm.memparams import MemParams
from openpilot.system.bogpilot.osm.storage import OsmStorage
from openpilot.system.bogpilot.osm.tests.test_installer import elf, fetcher, manifest_for


def _make_pair(tmp_path):
  old_blob = elf() + b"old-v240"
  new_blob = elf() + b"new-v250-bigger"
  old_man = {**manifest_for(old_blob), "version": "v2.4.0"}
  new_man = {**manifest_for(new_blob), "version": "v2.5.0"}
  new_man["install_name"] = "mapd_v2"
  old_man["install_name"] = "mapd_v2"
  new_man["compatible_previous"] = [{"version": "v2.4.0", "sha256": old_man["sha256"], "size": old_man["size"]}]
  st = OsmStorage(tmp_path / "osm")
  I.install(st, old_man, fetcher(old_blob))
  return st, old_blob, new_blob, old_man, new_man


def test_verify_compatible_accepts_previous_and_rejects_symlink(tmp_path):
  st, old_blob, _new_blob, _old_man, new_man = _make_pair(tmp_path)
  assert I.verify_installed(st, new_man) is False
  assert I.verify_compatible(st, new_man) == "v2.4.0"

  # Symlink must be rejected (S_ISREG required)
  real_bin = I.binary_path(st, new_man)
  alt = st.root / "real_mapd"
  real_bin.rename(alt)
  real_bin.symlink_to(alt)
  assert I.verify_compatible(st, new_man) is None


def test_resumable_install_resumes_from_partial_after_interruption(tmp_path):
  st, _old_blob, new_blob, _old_man, new_man = _make_pair(tmp_path)
  cut = len(new_blob) // 2
  calls = []

  def flaky_fetch(url, offset=0):
    calls.append(offset)
    if len(calls) == 1:
      def _half():
        yield new_blob[:cut]
        raise OSError("wifi dropped")
      return _half()
    return iter([new_blob[offset:]])

  with pytest.raises(I.InstallError):
    I.install_resumable(st, new_man, flaky_fetch)
  part = I.partial_path(st, new_man)
  assert part.exists() and part.stat().st_size == cut
  # Old v2.4.0 binary is untouched and still runnable!
  assert I.verify_compatible(st, new_man) == "v2.4.0"

  assert I.install_resumable(st, new_man, flaky_fetch) is True
  assert calls == [0, cut]
  assert I.verify_installed(st, new_man) is True
  assert not part.exists()


def test_supervisor_keeps_compatible_previous_running_when_upgrade_fails_and_swaps_on_success(tmp_path, monkeypatch):
  st, _old_blob, new_blob, _old_man, new_man = _make_pair(tmp_path)
  mem = MemParams(tmp_path / "d")
  logged = []
  monkeypatch.setattr(S, "_log_install_failure", lambda ver, exc: logged.append((ver, str(exc))))
  monkeypatch.setattr(S.installer, "load_manifest", lambda *a, **k: new_man)

  class FakeProc:
    def __init__(self):
      self.terminated = False
    def poll(self):
      return 0 if self.terminated else None
    def terminate(self):
      self.terminated = True

  procs = []
  def popen(cmd, **kw):
    p = FakeProc()
    procs.append(p)
    return p

  # 1. Offline / failing upgrade: supervisor STILL launches v2.4.0 immediately and logs failure rate-limited!
  clk = [0.0]
  def mono(): return clk[0]
  def slp(dt): clk[0] += dt
  res = S.run(st, mem, popen=popen, sm=None, sleep=slp, monotonic=mono, max_ticks=25,
              fetch=lambda url, offset=0: (_ for _ in ()).throw(OSError("offline")), bg_upgrade=False)
  assert res["launches"] == 1
  assert len(logged) == 1 and logged[0][0] == "v2.5.0"
  assert I.verify_compatible(st, new_man) == "v2.4.0"

  # 2. Now network returns: background upgrade installs v2.5.0 and supervisor swaps cleanly!
  res2 = S.run(st, mem, popen=popen, sm=None, sleep=slp, monotonic=mono, max_ticks=25,
               fetch=fetcher(new_blob), bg_upgrade=False)
  assert I.verify_installed(st, new_man) is True
  assert res2["restarts"] >= 1 and res2["launches"] >= 2


def test_partial_keyed_by_sha256_and_locked_against_concurrent_writers(tmp_path):
  st, old_blob, new_blob, old_man, new_man = _make_pair(tmp_path)
  old_part = I.partial_path(st, old_man)
  new_part = I.partial_path(st, new_man)
  assert old_part != new_part
  assert old_man["sha256"] in old_part.name and new_man["sha256"] in new_part.name

  # Leftover partial from another version must NOT be resumed for new_man
  old_part.write_bytes(old_blob[:10])
  seen_offsets = []
  def record_fetch(url, offset=0):
    seen_offsets.append(offset)
    return iter([new_blob[offset:]])
  assert I.stage_resumable(st, new_man, record_fetch) is True
  assert seen_offsets == [0]
  assert not old_part.exists()  # stale partial cleaned up on success
  assert I.verify_staged(st, new_man) is True

  # Concurrent writer on the same sha256 partial is rejected with InstallBusyError
  I.staged_path(st, new_man).unlink()
  with I._partial_lock(new_part):
    with pytest.raises(I.InstallBusyError):
      I.stage_resumable(st, new_man, fetcher(new_blob))
    with pytest.raises(I.InstallBusyError):
      I.install_resumable(st, new_man, fetcher(new_blob))


def test_supervisor_defers_swap_while_driving_and_swaps_when_parked_or_offroad(tmp_path, monkeypatch):
  st, _old_blob, new_blob, _old_man, new_man = _make_pair(tmp_path)
  mem = MemParams(tmp_path / "d")
  monkeypatch.setattr(S.installer, "load_manifest", lambda *a, **k: new_man)

  class FakeProc:
    def __init__(self):
      self.terminated = False
    def poll(self):
      return 0 if self.terminated else None
    def terminate(self):
      self.terminated = True

  procs = []
  def popen(cmd, **kw):
    p = FakeProc()
    procs.append(p)
    return p

  clk = [0.0]
  def mono(): return clk[0]
  def slp(dt): clk[0] += dt

  # While driving (swap_allowed=False): new binary is staged in background, old v2.4.0 keeps running with 0 restarts
  res = S.run(st, mem, popen=popen, sm=None, sleep=slp, monotonic=mono, max_ticks=25,
              fetch=fetcher(new_blob), bg_upgrade=False, swap_allowed=lambda: False)
  assert res["launches"] == 1 and res["restarts"] == 0
  assert I.verify_staged(st, new_man) is True
  assert I.verify_compatible(st, new_man) == "v2.4.0"
  assert I.verify_installed(st, new_man) is False

  # Once parked / offroad (swap_allowed=True): supervisor adopts staged v2.5.0 without re-downloading!
  called = []
  def no_fetch(url, offset=0):
    called.append(url)
    raise AssertionError("should adopt staged without network")
  res2 = S.run(st, mem, popen=popen, sm=None, sleep=slp, monotonic=mono, max_ticks=10,
               fetch=no_fetch, bg_upgrade=False, swap_allowed=lambda: True)
  assert called == []
  assert res2["launches"] == 1 and I.verify_installed(st, new_man) is True

  # Also verify live transition inside one run() call: starts driving (False), then flips to True -> swaps!
  st2, _ob2, nb2, _om2, nm2 = _make_pair(tmp_path / "live")
  monkeypatch.setattr(S.installer, "load_manifest", lambda *a, **k: nm2)
  ticks_seen = [0]
  def flip_swap():
    ticks_seen[0] += 1
    return ticks_seen[0] >= 5
  res3 = S.run(st2, MemParams(tmp_path / "d3"), popen=popen, sm=None, sleep=slp, monotonic=mono, max_ticks=25,
               fetch=fetcher(nb2), bg_upgrade=False, swap_allowed=flip_swap)
  assert res3["restarts"] >= 1 and res3["launches"] >= 2 and I.verify_installed(st2, nm2) is True

  # Unit check _swap_safe helper
  class _FakeSM:
    def __init__(self, gear):
      self.valid = {"carState": True}
      self.recv_frame = {"carState": 5}
      self._gear = gear
    def __getitem__(self, k):
      return SimpleNamespace(gearShifter=self._gear)
  sm_park = _FakeSM("park")
  sm_drive = _FakeSM("drive")
  assert S._swap_safe(lambda: False, sm_drive) is True   # offroad -> safe
  assert S._swap_safe(lambda: True, sm_park) is True     # onroad + Park -> safe
  assert S._swap_safe(lambda: True, sm_drive) is False   # onroad + Drive -> defer
  assert S._swap_safe(lambda: True, None) is False       # onroad + no carState -> fail closed
  assert S._swap_safe(lambda: (_ for _ in ()).throw(RuntimeError("x")), sm_park) is False


def test_updated_prefetch_mapd_stages_with_time_budget_and_never_breaks_live_binary(tmp_path):
  from openpilot.system.updated.updated import prefetch_mapd
  st, _old_blob, new_blob, old_man, new_man = _make_pair(tmp_path)
  fake_repo = tmp_path / "repo"
  mdir = fake_repo / "openpilot/system/bogpilot/osm"
  mdir.mkdir(parents=True)
  (mdir / "mapd_v2_manifest.json").write_text(json.dumps(new_man), encoding="utf-8")

  params = SimpleNamespace(get=lambda k: b"1" if k == "SpeedLimitController" else None,
                           all_keys=lambda: ["SpeedLimitController"])
  # Failing fetch must NOT raise (never breaks BogPilot update)
  assert prefetch_mapd(str(fake_repo), params=params, storage=st,
                       fetch=lambda url, offset=0: (_ for _ in ()).throw(OSError("offline"))) is False
  assert I.verify_installed(st, old_man) is True

  # Slow trickle exceeding total wall-clock budget aborts cleanly, keeps partial, leaves live v2.4.0 intact
  clk = [0.0]
  cut = len(new_blob) // 2
  def slow_fetch(url, offset=0):
    def _gen():
      yield new_blob[offset:offset + cut]
      clk[0] += 50.0
      yield new_blob[offset + cut:]
    return _gen()
  assert prefetch_mapd(str(fake_repo), params=params, storage=st, fetch=slow_fetch,
                       max_duration_s=10.0, monotonic=lambda: clk[0]) is False
  assert I.partial_path(st, new_man).exists()
  assert I.verify_installed(st, old_man) is True

  # Successful prefetch stages v2.5.0 WITHOUT overwriting live v2.4.0 (safe if update is never applied)
  assert prefetch_mapd(str(fake_repo), params=params, storage=st, fetch=fetcher(new_blob)) is True
  assert I.verify_staged(st, new_man) is True
  assert I.verify_installed(st, old_man) is True
  assert I.verify_installed(st, new_man) is False

  # New release adopts staged binary atomically without touching the network
  assert I.adopt_staged(st, new_man) is True
  assert I.verify_installed(st, new_man) is True
  assert not I.staged_path(st, new_man).exists()


def test_map_data_page_warns_when_mapd_v2_missing_and_clears_with_compatible(tmp_path):
  from opendbc.car.structs import car
  st = OsmStorage(tmp_path / "osm")
  old_blob = elf() + b"old-v240"
  new_blob = elf() + b"new-v250-bigger"
  old_man = {**manifest_for(old_blob), "version": "v2.4.0"}
  new_man = {**manifest_for(new_blob), "version": "v2.5.0"}
  old_man["install_name"] = new_man["install_name"] = "mapd_v2"
  new_man["compatible_previous"] = [{"version": "v2.4.0", "sha256": old_man["sha256"], "size": old_man["size"]}]
  cp_ap1 = car.CarParams.new_message(brand="tesla_ap1", carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True)
  cp_honda = car.CarParams.new_message(brand="honda", carFingerprint="HONDA_CIVIC", openpilotLongitudinalControl=True)

  class Store:
    def __init__(self, sel=""):
      self.d = {"SpeedLimitController": True, "CurveSpeedController": True, "CSCMapCurvature": True, "MapsSelected": sel}
    def get(self, k, default=""): return self.d.get(k, default)
    def get_int(self, k, default=0): return default
    def get_bool(self, k, default=False): return bool(self.d.get(k, default))
    def toggle_bool(self, k): return bool(self.d.get(k, False))

  clk = [100.0]
  store = Store(sel="")
  ctl = M.MapDataController(store, mem=MemParams(tmp_path / "d"), storage=st, manifest=new_man,
                            monotonic=lambda: clk[0], spawn=lambda fn: fn(), cp=cp_ap1)
  # No region selected -> supervisor does not install mapd yet -> mapd_missing=False
  assert ctl.view(True, True).mapd_missing is False

  # Region selected on CSC-supported car with no binary -> mapd_missing=True
  store.d["MapsSelected"] = '{"states": ["WY"]}'
  clk[0] += 2.0
  assert ctl.view(True, True).mapd_missing is True

  # CSC-unsupported car (e.g. Honda) with region selected -> mapd_missing=False
  ctl_honda = M.MapDataController(store, mem=MemParams(tmp_path / "d2"), storage=st, manifest=new_man,
                                  monotonic=lambda: clk[0], spawn=lambda fn: fn(), cp=cp_honda)
  assert ctl_honda.view(True, True).mapd_missing is False

  # Install compatible previous v2.4.0 -> mapd_missing clears!
  I.install(st, old_man, fetcher(old_blob))
  clk[0] += 2.0
  assert ctl.view(True, True).mapd_missing is False


def test_csc_map_path_logged_compactly_and_thinned_to_5hz_on_bogpilot_plan():
  from openpilot.cereal import messaging
  from opendbc.car.structs import car
  from openpilot.selfdrive.controls.lib.ap1_curve_speed import (
    Ap1CurveSpeed, MAP_PATH_LOG_DECIMATION, MAX_LOG_MAP_POINTS,
  )

  cp = car.CarParams.new_message(brand="tesla_ap1", carFingerprint="TESLA_AP1_MODELS", openpilotLongitudinalControl=True)
  ctrl = Ap1CurveSpeed(cp)
  ctrl.map_expected = True
  ctrl.map_ready = True
  # 60 points with a sharp peak at index 23
  ctrl.map_points = [(i * 5.0, 0.025 if i == 23 else 0.001) for i in range(60)]
  counts = []
  first_logged = None
  assert MAP_PATH_LOG_DECIMATION == 4
  for i in range(MAP_PATH_LOG_DECIMATION + 1):
    msg = messaging.new_message("bogpilotPlan")
    ctrl.fill(msg.bogpilotPlan)
    pts = [(p.distance, p.curvature) for p in msg.bogpilotPlan.cscMapPath]
    counts.append(len(pts))
    if i == 0:
      first_logged = pts
  assert counts == [MAX_LOG_MAP_POINTS, 0, 0, 0, MAX_LOG_MAP_POINTS]
  assert first_logged[0][0] == pytest.approx(0.0)
  assert first_logged[-1][0] == pytest.approx(295.0)
  assert any(abs(k - 0.025) < 1e-5 for _, k in first_logged)
