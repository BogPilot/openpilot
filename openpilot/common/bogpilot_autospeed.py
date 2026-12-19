"""Automatic speed: openpilot 1.0's model-driven speed as the default way BogPilot drives speed.

openpilot 1.0 always lets the driving model choose the speed (no Chill / Experimental choice). BogPilot keeps its own
0.11.2-based planner, so automatic speed is put in as the equivalent of Experimental Mode always on there: whenever the car
has openpilot longitudinal control, selfdrived publishes selfdriveState.experimentalMode = True and the planner always adds
the model's (end-to-end) acceleration as a candidate, whatever the saved ExperimentalMode value says.

With automatic speed the manual Chill / Experimental switches are kept but do nothing:
- the AP1 stalk long pull / push hold no longer flips the mode or raises the "confirm in Settings" alert (card.py,
  selfdrived.py); the hold is still detected and its handler stays, so a later decision can give it a new job;
- the offroad home button and the hidden onroad button only show the mode; the saved ExperimentalMode value is no longer read.

The Speed Limit Controller (phase3_speed_control.py; enabled by default for legacy Teslas on bogpilot-1.0-testap1 via
bogpilot_ap1_profile.apply_testap1_slc_on_once, opt-in elsewhere) still caps the set speed at the posted limit + offset while
approaching SLC-lowered limits at SLC_SLOWDOWN_FLOOR_MS2 (-0.875 m/s^2); the model keeps handling lights, stops and curves
underneath it. Cars without openpilot longitudinal control are unchanged (the car's own cruise drives speed).

AUTOMATIC_SPEED is the one switch: False restores the pre-1.0 behaviour (the saved ExperimentalMode and the stalk hold decide).
"""
from __future__ import annotations

AUTOMATIC_SPEED = True


def automatic_speed(CP) -> bool:
  """True when the driving model always drives speed for this car (openpilot longitudinal control and the switch on)."""
  if not AUTOMATIC_SPEED or CP is None:
    return False
  try:
    return bool(CP.openpilotLongitudinalControl)
  except AttributeError:
    return False

