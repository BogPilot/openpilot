"""AP2 / AP2.5 Model S and Model X CAN detection and AP1 guard.

AP2_S_ONLY holds CAN addresses that Tinkla's AP2 Model S capture carries and
its AP1 Model S captures do not, with the length seen on that capture. They are read on
the chassis bus (0) and on the Autopilot-side bus (2). On a panda between the
Autopilot computer and the chassis, the Autopilot computer's own frames only
arrive on bus 2 (a real AP2 Model S drive log showed 19 of the 26 on
bus 2 and none on bus 0), so reading bus 0 alone never saw them.

0x32B and 0x350 are also AP2-only in Tinkla's dicts but they appear on the AP1
radar bus (bus 1) in our own AP1 Model S logs, so they are not markers. No
other marker address appeared on any bus of any AP1 Model S log checked
(see docs/bogpilot_ap2_port_plan.md).

AP2 Model X bus-0 CAN frames in Tinkla's dictionary are byte-identical to AP1
Model X. With a second panda on the powertrain bus (ap2_powertrain_present:
buses 4 and 6), AP2 Model X and AP2 Model S are distinguished from AP1
cars and positively auto-detected. If the second panda is missing at startup:
  - AP2 Model S auto-detects via AP2_S_ONLY bus-0 markers (and match_ap1_chassis).
  - AP2 Model X shares identical bus-0 frames with AP1 Model X, so AP1 detection
    matches TESLA_AP1_MODELX (identical steering, stalks, radar, dash and regen;
    AP2 powertrain longitudinal requires the second panda anyway). If a future
    AP2 Model X has extra bus-0 frames that fail AP1 detection, Car Selection
    remains the fallback when nothing is detected.
"""

from opendbc.car.tesla_ap1.ap2_gate import ap2_powertrain_present
from opendbc.car.tesla_ap1.values import CANBUS, CAR, match_ap1_chassis

AP2_S_ONLY = {
  0x259: 8, 0x260: 1, 0x36C: 8, 0x38A: 8, 0x3C9: 6, 0x3CB: 8, 0x3EF: 8, 0x3F0: 8,
  0x3F2: 6, 0x3F6: 1, 0x3F7: 8, 0x3F9: 8, 0x3FA: 8, 0x3FC: 8, 0x419: 8, 0x425: 8,
  0x429: 8, 0x439: 8, 0x449: 8, 0x459: 8, 0x469: 8, 0x479: 8, 0x499: 8, 0x549: 8,
  0x5C9: 8, 0x5E9: 8,
}

# A fingerprint window is short and slow messages can be missed, so the guard
# fires on a few markers instead of all of them.
AP2_S_MIN_MARKERS = 3


def ap2_s_evidence(fp) -> frozenset:
  """AP2-only addresses on the chassis bus or the Autopilot-side bus whose observed length matches Tinkla."""
  try:
    seen = set()
    for bus in (CANBUS.chassis, CANBUS.autopilot_chassis):
      frames = fp.get(bus)
      if not isinstance(frames, dict):
        continue
      seen.update(addr for addr, length in AP2_S_ONLY.items() if frames.get(addr) == length)
    return frozenset(seen)
  except Exception:
    return frozenset()


def looks_like_ap2_s(fp) -> bool:
  return len(ap2_s_evidence(fp)) >= AP2_S_MIN_MARKERS


def detect_ap2_candidate(fp, car_fw=None):
  """Detect TESLA_AP2_MODELS or TESLA_AP2_MODELX after AP1 and Pre-AP checks.

  Requires the AP1/AP2 chassis + Autopilot computer signature (match_ap1_chassis).
  - With the second panda's powertrain traffic (buses 4 and 6):
      * clean Model X evidence -> TESLA_AP2_MODELX
      * AP2 Model S markers, or no Model X evidence -> TESLA_AP2_MODELS
      * ambiguous Model X evidence -> None
  - If the second panda is missing at startup (AP2 / AP2.5 needs the second panda; steering only, stock TACC):
      * AP2 Model S bus-0 markers (and no Model X evidence) -> TESLA_AP2_MODELS
      * otherwise -> None (AP1 Model X / S already ran first).
  """
  from opendbc.car.tesla_ap1.modelx_fingerprint import fw_says_x, match_ap1_modelx, x_evidence
  try:
    if not match_ap1_chassis(fp):
      return None
    has_x = bool(x_evidence(fp) or fw_says_x(car_fw))
    if ap2_powertrain_present(fp):
      if match_ap1_modelx(fp, car_fw):
        return CAR.TESLA_AP2_MODELX
      if looks_like_ap2_s(fp) and not has_x:
        return CAR.TESLA_AP2_MODELS
      if not has_x:
        return CAR.TESLA_AP2_MODELS
      return None
    if looks_like_ap2_s(fp) and not has_x:
      return CAR.TESLA_AP2_MODELS
  except Exception:
    return None
  return None
