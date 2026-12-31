"""AP1 IC cluster human_steering reflects ap1_yield.active even when hands_on_level < 2."""
from types import SimpleNamespace

from opendbc.car import structs
from opendbc.car.tesla_ap1.interface import CarInterface
from opendbc.car.tesla_ap1.values import CAR


def test_cluster_frames_reports_human_steering_during_driver_yield():
  cp = CarInterface.get_params(CAR.TESLA_AP1_MODELS, {}, [], False, False, False)
  cc = CarInterface(cp).CC
  captured = {}

  def fake_update(h, stock, now_nanos):
    captured["h"] = h
    return []

  cc.cluster = SimpleNamespace(update=fake_update)
  cc._ic_integration_on = lambda: False
  cc._cluster_model = lambda enabled, ic_on: None
  cc._model_path_for_cluster = lambda enabled, ic_on, model: None
  cc._ic_lanes_poly = lambda enabled, ic_on, curv, model: None
  cc._lead_dist_for_cluster = lambda enabled, ic_on, model: None

  CS = SimpleNamespace(hands_on_level=0, cluster_stock={})
  CC = structs.CarControl.new_message(enabled=True)

  cc.ap1_yield.active = False
  cc.cluster_frames(CC, CS, 0)
  assert captured["h"].human_steering is False

  cc.ap1_yield.active = True
  cc.cluster_frames(CC, CS, 0)
  assert captured["h"].human_steering is True
