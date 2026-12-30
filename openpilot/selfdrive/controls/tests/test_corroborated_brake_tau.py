"""Unit tests for corroborated braking-lead fast aLeadTau path into stock MPC."""
from types import SimpleNamespace as NS

from openpilot.selfdrive.controls.lib.corroborated_brake_tau import CorroboratedBrakeTau, CAM_PROB, A_LEAD_ON

DT = 0.05


def _lead(a_lead=-0.8, prob=0.95, radar=True, present=True, tid=10):
  return NS(present=present, radar=radar, aLeadK=a_lead, modelProb=prob, radarTrackId=tid)


def test_drives_tau_to_zero_after_persistence():
  c = CorroboratedBrakeTau(DT)
  assert c.update(_lead()) is None
  assert c.update(_lead()) is None
  assert c.update(_lead()) == 0.0
  assert c.update(_lead()) == 0.0


def test_uncorroborated_or_mild_keeps_stock_tau():
  c = CorroboratedBrakeTau(DT)
  for _ in range(5):
    assert c.update(_lead(prob=CAM_PROB - 0.05)) is None
    assert c.update(_lead(a_lead=A_LEAD_ON + 0.05)) is None
    assert c.update(_lead(radar=False)) is None
    assert c.update(_lead(present=False)) is None


def test_track_id_change_resets_persistence():
  c = CorroboratedBrakeTau(DT)
  assert c.update(_lead(tid=1)) is None
  assert c.update(_lead(tid=1)) is None
  # Switching to a new track restarts the persistence count
  assert c.update(_lead(tid=2)) is None
  assert c.update(_lead(tid=2)) is None
  assert c.update(_lead(tid=2)) == 0.0
