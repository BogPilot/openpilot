"""Pre-AP radar retrofit: corroborated braking-lead fast aLeadTau is enabled only with the Bosch radar retrofit."""
from openpilot.selfdrive.controls.radard import RadarD
from openpilot.selfdrive.controls.lib.corroborated_brake_tau import CorroboratedBrakeTau


def test_preap_retrofit_gets_corroborated_brake_tau():
  rd = RadarD(preap=True, radar_guards=True)
  assert isinstance(rd.corroborated_brake_tau, CorroboratedBrakeTau)


def test_vision_only_preap_keeps_stock_tau():
  assert RadarD(preap=True).corroborated_brake_tau is None
  assert RadarD(preap=True, radar_guards=False).corroborated_brake_tau is None


def test_non_preap_unchanged():
  assert isinstance(RadarD().corroborated_brake_tau, CorroboratedBrakeTau)
  assert isinstance(RadarD(preap=False).corroborated_brake_tau, CorroboratedBrakeTau)
