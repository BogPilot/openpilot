import pytest

import openpilot.common.bogpilot_autospeed as autospeed


@pytest.fixture
def manual_speed(monkeypatch):
  """Automatic speed off (common/bogpilot_autospeed.py), the pre-1.0 behaviour where the saved Experimental Mode flag decides.

  For tests of the cruise path on its own (profiles, the AP1 throttle gate, the down tap cut, curve and radar shaping).
  With automatic speed on, the model's acceleration is always a candidate as well and bounds those results from above.
  """
  monkeypatch.setattr(autospeed, "AUTOMATIC_SPEED", False)
