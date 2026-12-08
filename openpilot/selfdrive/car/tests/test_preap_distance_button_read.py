"""card reads the on-screen personality button from the bogpilotUIEvent message: no Params read at any rate, no new
thread, and nothing added to the 10 Hz params thread for it."""
from pathlib import Path

CARD = Path(__file__).resolve().parents[1] / "card.py"


def test_button_comes_from_the_submaster_not_params():
  src = CARD.read_text()
  assert "OnroadDistanceButtonPressed" not in src
  assert "use_10hz_distance_button" not in src
  assert "'bogpilotUIEvent'" in src[src.index("self.sm = messaging.SubMaster"):src.index("self.pm = messaging.PubMaster")]
  state = src[src.index("def state_update"):src.index("def params_thread")]
  assert "self.distance_button.update(self.sm, now)" in state
  params = src[src.index("def params_thread"):src.index("def card_thread")]
  assert "onroad_distance_button" not in params and "distance" not in params.lower().replace("preap_engage", "")


def test_reader_is_created_before_the_first_step_and_only_there():
  src = CARD.read_text()
  assert src.count("DistanceButtonReader()") == 1
  init = src[src.index("self.rk = Ratekeeper"):src.index("def state_update")]
  assert "self.distance_button = DistanceButtonReader()" in init


def test_old_snapshot_helper_is_removed():
  import openpilot.selfdrive.car.preap_card_step as m
  assert not hasattr(m, "use_10hz_distance_button")
  assert m.PREAP_ENGAGE_SET_REFRESH_S == 1.0
