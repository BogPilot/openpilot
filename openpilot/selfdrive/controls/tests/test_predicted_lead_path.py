"""openpilot 1.0 predicted lead path in the BogPilot long MPC (commaai 7837414753, ab4d9a7b5, 0a3796ccf) and the 20-iteration
solver: the model's lead acceleration shapes the lead trajectory only when the camera is sure of the lead, the radar-only path is
unchanged otherwise, a short leadsV3 list never raises, and hard radar braking falls back to the pessimistic path."""
import json
import os

import numpy as np
import pytest

from openpilot.cereal import log
from openpilot.selfdrive.modeld.constants import ModelConstants
try:
  import openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc as LM
except Exception as e:  # the generated solver is native (aarch64/x86 build); skip where it can't load
  pytest.skip(f"native long MPC unavailable: {e}", allow_module_level=True)

HERE = os.path.dirname(LM.__file__)


def radar_lead(d=40.0, v=20.0, a=0.0, prob=0.9, present=True):
  return log.RadarState.LeadData.new_message(dRel=d, vLead=v, aLeadK=a, aLeadTau=LM._LEAD_ACCEL_TAU, modelProb=prob, present=present)


def model_lead(a):
  m = log.ModelDataV2.LeadDataV3.new_message()
  m.t = ModelConstants.LEAD_T_IDXS
  m.a = [float(x) for x in a]
  m.v = [20.0] * 6
  m.x = [40.0] * 6
  m.prob = 0.9
  return m


def old_extrapolate(x, v, a, tau):
  a_traj = a * np.exp(-tau * (LM.T_IDXS ** 2) / 2.)
  v_traj = np.clip(v + np.cumsum(LM.T_DIFFS * a_traj), 0.0, 1e8)
  return np.column_stack((x + np.cumsum(LM.T_DIFFS * v_traj), v_traj))


@pytest.fixture
def mpc():
  m = LM.LongitudinalMpc()
  m.set_cur_state(20.0, 0.0)
  return m


def test_solver_runs_20_qp_iterations():
  src = open(LM.__file__).read()
  assert "qp_solver_iter_max = 20" in src
  ocp = json.load(open(os.path.join(HERE, "acados_ocp_long.json")))
  assert ocp["solver_options"]["qp_solver_iter_max"] == 20   # the generated solver was rebuilt with 20


def test_no_model_is_the_old_radar_path(mpc):
  xv = mpc.process_lead(None, radar_lead(a=-1.0))
  np.testing.assert_allclose(xv, old_extrapolate(40.0, 20.0, -1.0, LM._LEAD_ACCEL_TAU))


def test_unsure_camera_keeps_the_radar_path(mpc):
  xv = mpc.process_lead(model_lead([-2.0] * 6), radar_lead(a=0.0, prob=0.5))
  np.testing.assert_allclose(xv, old_extrapolate(40.0, 20.0, 0.0, LM._LEAD_ACCEL_TAU))


def test_model_braking_shortens_the_lead_path(mpc):
  radar = mpc.process_lead(None, radar_lead(a=0.0))
  fused = mpc.process_lead(model_lead([0.0, -1.5, -1.5, -1.5, -1.5, -1.5]), radar_lead(a=0.0))
  assert fused[0, 0] == pytest.approx(radar[0, 0])       # the start always comes from the radar
  assert fused[-1, 0] < radar[-1, 0] - 5.0                # the model sees the lead slowing
  assert fused[-1, 1] < radar[-1, 1]


def test_model_acceleration_is_capped_at_2_ms2(mpc):
  fused = mpc.process_lead(model_lead([5.0] * 6), radar_lead(a=0.0))
  capped = mpc.integrate_lead(40.0, 20.0, np.clip(np.full(LM.N + 1, LM.CLIP_MODEL_LEAD_ACCEL) - LM.CLIP_MODEL_LEAD_ACCEL * LM.RADAR_RESIDUAL_W,
                                                  -10., LM.CLIP_MODEL_LEAD_ACCEL))
  np.testing.assert_allclose(fused, capped)


def test_hard_radar_braking_falls_back_to_the_pessimistic_path(mpc):
  mpc.set_cur_state(30.0, 0.0)
  lead = radar_lead(d=25.0, v=5.0, a=-3.0)   # close and braking hard: the radar needs far more than 0.36 g
  radar = mpc.process_lead(None, lead)
  fused = mpc.process_lead(model_lead([2.0] * 6), lead)   # an optimistic model
  comfort = lambda xv: xv[:, 0] + LM.get_stopped_equivalence_factor(xv[:, 1])
  assert np.all(comfort(fused) <= comfort(radar) + 1e-6)


class _Short:
  def __init__(self, n):
    self.leadsV3 = [model_lead([-1.0] * 6) for _ in range(n)]


@pytest.mark.parametrize("n", [0, 1])
def test_short_leads_list_never_raises(n):
  assert LM.LongitudinalMpc.model_leads(_Short(n)) == (None, None)
  assert LM.LongitudinalMpc.model_leads(None) == (None, None)


def test_update_with_and_without_model(mpc):
  rs = log.RadarState.new_message()
  rs.leadOne = radar_lead()
  rs.leadTwo = radar_lead(present=False)
  md = log.ModelDataV2.new_message()
  leads = md.init("leadsV3", 3)
  for i in range(3):
    leads[i].t = ModelConstants.LEAD_T_IDXS
    leads[i].a = [-1.0] * 6
    leads[i].prob = 0.9
  for model in (md, None, log.ModelDataV2.new_message()):
    mpc.update(model, rs)
    assert mpc.solution_status == 0
    assert np.all(np.isfinite(mpc.a_solution))
