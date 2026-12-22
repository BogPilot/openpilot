"""Which cars run the radar and camera lead-fusion rules (radard.py, radar_priority.py, stopped_lead_gate.py, radar_lead_guards.py).

The rules (radar lead lock, stopped lead gate, steady-track radar priority and its braking and acceleration limits, the opt-in
close radar-only lead, the close stopped ghost guard and the far lead hold) run on:
  - the AP1 Model S, and the AP1 Model X with openpilot longitudinal (as before),
  - the AP2 / AP2.5 Model S and Model X, the same way, while openpilot longitudinal is on (the second panda on the
    powertrain bus; if the second panda is missing at startup, the car is steering only on its own cruise control
    (stock TACC), with no openpilot longitudinal, and they never run), and
  - the Pre-AP Model S, only while ALL of these hold: the Bosch radar retrofit is on (CarParams.radarUnavailable is False),
    openpilot longitudinal is on (the Comma Pedal is present; CarParams.openpilotLongitudinalControl), and the platform is the
    Pre-AP Model S.
A Pre-AP car without the radar retrofit (camera lead only) or without a Comma Pedal (steering only, stock cruise) never runs them.

The retrofit radar only reaches radard while it is VALID: radar_interface.py sends no points at all while the radar is not ready,
faulted or silent, so every one of these rules then sees an empty track list. Each rule drops its own state on the first frame
without its track (the lead lock id, the gate's active track and history, the radar priority and radar-only histories).

Pre-AP brakes by regen only (the Comma Pedal is clipped at the Pedal Regen Limit, 1.5 m/s^2, about 0.15 g, at most), so the lead
braking cap of 1.5 m/s^2 equals the most the pedal can ask for. The urgent cap of 3.5 m/s^2 changes only what the planner asks
for, never what the pedal delivers: the pedal clips it, and a plan past 1.2 m/s^2 for 0.3 s raises the existing "Brake if needed"
regen-limit alert (selfdrived/preap_regen.py), which is what a driver needs to see for a close stopped car.
"""
from opendbc.car.tesla_ap1.values import is_preap

# AP1 Model S / X and the AP2 / AP2.5 Model S / X (the AP1 family: one chassis steering and radar path).
_AP1 = ("TESLA_AP1_MODELS", "TESLA_AP1_MODELX", "TESLA_AP2_MODELS", "TESLA_AP2_MODELX")


def preap_radar_fusion_platform(fingerprint, op_long: bool, radar_unavailable) -> bool:
  """True only for the Pre-AP Model S with openpilot longitudinal and the Bosch radar retrofit on. Fails closed: anything
  other than a real False for radarUnavailable (None, missing) is "no radar"."""
  return bool(is_preap(fingerprint) and bool(op_long) and radar_unavailable is False)


def fusion_rules_platform(fingerprint, op_long: bool, preap_radar: bool = False) -> bool:
  """The cars the radar lead-fusion rules may run on: AP1 and AP2 / AP2.5 Model S / X with openpilot longitudinal, or the Pre-AP Model S when
  the caller computed preap_radar (preap_radar_fusion_platform). openpilot longitudinal is required either way."""
  if not op_long:
    return False
  fp = str(fingerprint)
  if fp in _AP1:
    return True
  return bool(preap_radar) and is_preap(fingerprint)
