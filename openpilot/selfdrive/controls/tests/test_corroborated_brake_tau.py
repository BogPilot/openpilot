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
  assert c.update(_lead()) == 0.30
  assert c.update(_lead()) == 0.30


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
  assert c.update(_lead(tid=2)) == 0.30


def test_fast_tau_floor_and_hysteresis_prevent_chatter():
  from types import SimpleNamespace
  from openpilot.selfdrive.controls.lib.corroborated_brake_tau import CorroboratedBrakeTau, FAST_TAU
  c = CorroboratedBrakeTau(dt=0.05)
  # Sustained -2.0 m/s^2 tightens within 0.15 s (<= 0.30 s) to FAST_TAU (0.30 s, never 0.0)
  lead = SimpleNamespace(present=True, radar=True, modelProb=0.85, aLeadK=-2.0, radarTrackId=42)
  assert c.update(lead) is None
  assert c.update(lead) is None
  assert c.update(lead) == FAST_TAU and FAST_TAU >= 0.25
  # Brief modelProb dip to 0.77 and decel easing to -0.35 stays active (no chatter)
  lead_dip = SimpleNamespace(present=True, radar=True, modelProb=0.77, aLeadK=-0.35, radarTrackId=42)
  assert c.update(lead_dip) == FAST_TAU
  # Release only once below CAM_PROB_OFF or above A_LEAD_OFF
  lead_rel = SimpleNamespace(present=True, radar=True, modelProb=0.60, aLeadK=-0.35, radarTrackId=42)
  assert c.update(lead_rel) is None
