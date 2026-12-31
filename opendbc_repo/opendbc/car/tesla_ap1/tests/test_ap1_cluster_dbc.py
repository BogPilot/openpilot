"""AP105 cluster frames use the DBC the AP1 platform really loads (tesla_ap1_can.dbc).

tesla_can.dbc packs DAS_accSpeedLimit with factor 0.2; the AP1 instrument cluster (and tesla_ap1_can.dbc) read 0.4,
so a 30 mph set speed was shown as 60. Display only: no panda or control frame is involved.
"""
import os

from opendbc import DBC_PATH
from opendbc.car.tesla_ap1 import cluster as c


def _hud(**kw):
  args = dict(enabled=True, fcw=False, steer_required=False, audible=False, human_steering=False,
              left_lane_depart=False, right_lane_depart=False, left_blinker=False, right_blinker=False,
              curvature=0.0, ic_integration=True, model_path=None, cruise_set_mph=None)
  args.update(kw)
  return c.HudInputs(**args)


def test_cluster_loads_the_ap1_dbc_the_platform_uses():
  assert os.path.basename(c._dbc_path()) == "tesla_ap1_can.dbc"
  assert os.path.exists(c._dbc_path())


def test_acc_speed_limit_factor_is_0_4():
  sig = c.SIGNALS[c.DAS_STATUS2]["DAS_accSpeedLimit"]
  assert (sig.start, sig.size, sig.factor, sig.offset) == (0, 10, 0.4, 0.0)
  # the legacy DBC would have doubled it; the cluster must not be built from that file
  legacy = c.load_signals(os.path.join(DBC_PATH, "tesla_can.dbc"))[c.DAS_STATUS2]["DAS_accSpeedLimit"]
  assert legacy.factor == 0.2


def test_30_mph_packs_as_raw_75_and_decodes_back_to_30():
  word = c.build_das_status2({}, _hud(cruise_set_mph=30), "engaged")
  dat = word.to_bytes(8, "little")
  assert c.get_raw(word, 0, 10) == 75
  assert c.unpack(c.DAS_STATUS2, dat)["DAS_accSpeedLimit"] == 30.0
  for mph in (20, 40, 60, 80):
    w = c.build_das_status2({}, _hud(cruise_set_mph=mph), "engaged")
    assert c.get_raw(w, 0, 10) == round(mph / 0.4)
    assert c.unpack(c.DAS_STATUS2, w.to_bytes(8, "little"))["DAS_accSpeedLimit"] == mph


def test_cluster_signals_other_than_the_set_speed_are_unchanged():
  legacy = c.load_signals(os.path.join(DBC_PATH, "tesla_can.dbc"))
  for addr, sigs in c.SIGNALS.items():
    for name, sig in sigs.items():
      if (addr, name) != (c.DAS_STATUS2, "DAS_accSpeedLimit"):
        assert legacy[addr][name] == sig, (hex(addr), name)


def test_controller_keeps_last_nonzero_set_while_enabled():
  """While enabled, a missing (None/0) set keeps our last nonzero set on 0x389, not the stock digit; reset on disengage."""
  ctl = c.ClusterController()
  stock = {c.DAS_STATUS2: {"DAS_accSpeedLimit": 10.0}}
  t = [0]

  def digit(**kw):
    t[0] += 10_000_000
    frames = dict(ctl.update(_hud(**kw), stock, t[0]))
    return c.unpack(c.DAS_STATUS2, frames[c.DAS_STATUS2])["DAS_accSpeedLimit"] if c.DAS_STATUS2 in frames else None

  assert digit(cruise_set_mph=None) == 10.0          # nothing ours yet this engagement: stock
  assert digit(cruise_set_mph=40.0) == 40.0
  assert digit(cruise_set_mph=None) == 40.0          # set missing: keep ours
  assert digit(cruise_set_mph=0.0) == 40.0
  assert digit(cruise_set_mph=35.2) == 35.2          # a real change still shows
  digit(enabled=False)                                # disengage clears it
  assert digit(cruise_set_mph=None) == 10.0


def test_cluster_preserves_stock_alc_unavailable_state_3_without_blinker():
  from types import SimpleNamespace
  from opendbc.car.tesla_ap1.cluster import (
    ALC_IN_PROGRESS_L, ALC_IN_PROGRESS_R, AUTOPILOT_STATUS,
    alc_state, build_autopilot_status,
  )
  from opendbc.car.tesla_ap1.tests.ap1_harness import decode
  stock = {"autopilotStatus": 3, "DAS_autoLaneChangeState": 3}
  lanes = {"DAS_leftLaneExists": 1, "DAS_rightLaneExists": 1}
  base = dict(enabled=True, steer_required=False, audible=False, human_steering=False,
              fcw=False, left_lane_depart=False, right_lane_depart=False)
  h_off = SimpleNamespace(**base, left_blinker=False, right_blinker=False)
  assert alc_state(h_off, True, True, stock_alc=3) == 3
  raw_off = build_autopilot_status(stock, h_off, lanes, "engaged")
  assert decode(AUTOPILOT_STATUS, raw_off.to_bytes(8, 'little'))[1]["DAS_autoLaneChangeState"] == 3
  h_l = SimpleNamespace(**base, left_blinker=True, right_blinker=False)
  raw_l = build_autopilot_status(stock, h_l, lanes, "engaged")
  assert decode(AUTOPILOT_STATUS, raw_l.to_bytes(8, 'little'))[1]["DAS_autoLaneChangeState"] == ALC_IN_PROGRESS_L
  h_r = SimpleNamespace(**base, left_blinker=False, right_blinker=True)
  raw_r = build_autopilot_status(stock, h_r, lanes, "engaged")
  assert decode(AUTOPILOT_STATUS, raw_r.to_bytes(8, 'little'))[1]["DAS_autoLaneChangeState"] == ALC_IN_PROGRESS_R
