"""AP1 card CPU trims: model-derived cluster inputs once per modelV2, the IC toggle once a second, 20 Hz trim detection.

The cluster frames must carry the same values as when everything was recomputed on every 100 Hz step.
"""
import pytest

from openpilot.selfdrive.car.tesla import carcontroller as CCmod
from openpilot.selfdrive.car.tesla import ic_lanes as L
from openpilot.selfdrive.car.tesla import cluster as c
from openpilot.selfdrive.car.tesla import toggles
from openpilot.selfdrive.car.tesla import trims as T
from openpilot.selfdrive.car.tesla.tests.test_ap1_ic_lanes import NS, _cc, _cs, model, stock_lanes
from openpilot.selfdrive.car.tesla.tests.ap1_harness import make_controller
from openpilot.selfdrive.car.tesla.values import CAR


@pytest.fixture(autouse=True)
def _files(tmp_path, monkeypatch):
  monkeypatch.setattr(L, "_iclanes_path", tmp_path / "ICLanes")
  monkeypatch.setattr(toggles, "_ic_integration_path", tmp_path / "EnableICIntegration")
  return tmp_path


def _lanes(can):
  m = [x for x in can if x[0] == c.DAS_LANES]
  return bytes(m[0][1]) if m else None


def test_lane_fit_once_per_model_message(monkeypatch):
  calls = []
  real = L.model_lane_poly
  monkeypatch.setattr(L, "model_lane_poly", lambda m: calls.append(m) or real(m))
  m1, m2 = model(center=lambda x: 0.2 + 0.0002 * x * x), model(center=lambda x: -0.1 + 0.0004 * x * x)
  cur = [m1]
  ctl = make_controller(long=True, raw=True)
  ctl.model_v2_provider = lambda: cur[0]
  for _ in range(5):
    ctl.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  assert calls == [m1]
  cur[0] = m2
  for _ in range(5):
    ctl.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  assert calls == [m1, m2]


def test_cached_lane_frame_matches_uncached():
  m = model(center=lambda x: 0.25 + 0.0003 * x * x)
  cached = make_controller(long=True, raw=True)
  cached.model_v2_provider = lambda: m
  for _ in range(3):
    _, can = cached.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  fresh = make_controller(long=True, raw=True)
  fresh.model_v2_provider = lambda: m
  _, can_fresh = fresh.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  # the lanes counter follows the stock frame, which is the same in both, so the whole frame must match
  assert _lanes(can) == _lanes(can_fresh) is not None


def test_curvature_fallback_follows_every_step():
  il = L.IcLanes(CAR.TESLA_AP1_MODELS)
  assert il.poly(None, 0.001)[0].c2 == pytest.approx(0.0005)
  assert il.poly(None, 0.002)[0].c2 == pytest.approx(0.001)
  bad = model(probs=(0.9, -1.0, -1.0, 0.9), n=3)   # no usable lane lines and too short a path: curvature fallback
  assert il.poly(bad, 0.001)[1] == L.SRC_CURV and il.poly(bad, 0.002)[0].c2 == pytest.approx(0.001)


def test_model_lane_poly_matches_corrected_lane_poly():
  m = model(center=lambda x: 0.3 + 0.0001 * x * x)
  il = L.IcLanes(CAR.TESLA_AP1_MODELS)
  assert il.poly(m, 0.001) == L.corrected_lane_poly(m, 0.001)
  assert il.poly(m, 0.005) == L.corrected_lane_poly(m, 0.005)


def test_ic_integration_read_once_a_second(monkeypatch):
  reads = []
  monkeypatch.setattr(CCmod, "enable_ic_integration", lambda fp, stored=None: reads.append(fp) or True)
  ctl = make_controller(long=True, raw=True)
  for _ in range(250):
    ctl.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  assert len(reads) == 3   # steps 0, 100 and 200


def test_ic_integration_off_takes_effect_within_a_second(_files):
  ctl = make_controller(long=True, raw=True)
  _, can = ctl.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
  assert _lanes(can) is not None
  (_files / "EnableICIntegration").write_text("0")
  seen_off = None
  for i in range(1, CCmod.IC_TOGGLE_POLL_FRAMES + 1):
    _, can = ctl.update(_cc(), _cs({c.DAS_LANES: stock_lanes()}), NS)
    if _lanes(can) is None:
      seen_off = i
      break
  assert seen_off is not None and seen_off <= CCmod.IC_TOGGLE_POLL_FRAMES


def test_drive_detector_keeps_3s_to_measured_at_20hz():
  for dt, rate in ((0.01, 100), (0.05, 20)):
    d = T.DriveDetector(CAR.TESLA_AP1_MODELS, dt)
    for i in range(3 * rate - 1):
      d.update(20.0, 20.0 * 250.0)
    assert not d.measured
    d.update(20.0, 20.0 * 250.0)
    assert d.measured and d.rear_k == pytest.approx(250.0)
