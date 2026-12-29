"""Force Stops trigger, both sides at once (control-layering spec, step 9 gate), measured on today's code.

The improved force stop on AP1 may only be switched on by default once this replay passes. One test per car (AP1 Model S, AP1 Model X,
Pre-AP with the real pedal chain); Force Stops on, no lead:

  side A, a red light 400 m (1312 ft) ahead, cruising at 5 to 35 m/s (11 to 78 mph): the car stops before the line, no more than
          LATE_LIMIT before it (a stop far short of the line is the other side's failure, not a success)
  side B, an open road, no line and no lead, at 0 to 10 m/s (0 to 22 mph) with the set speed at least 2 m/s: Force Stops never acts
          (the flag never goes up and the car never stops)

Today both sides fail; the measured numbers are pinned so a change that moves them (for better or worse) is visible, and the
test is xfail(strict): it turns into a failure the day the replay passes, which is the cue to flip the default.
"""
import functools

import pytest

from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H
from openpilot.selfdrive.controls.tests import test_force_stop_at_stop_line as L

LATE_LIMIT = 25.0   # m: a stop more than this far before the line does not count as stopping at it (test-owned)
OPEN_SPEEDS = (0.0, 1.0, 2.0, 3.0, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 10.0)
CARS = ("S", "X", "PREAP")


@functools.cache
def open_road(car, v):
  sc = H.Scenario(f"force_stop_open_{car}_{v:g}ms", v0=v, v_set=max(v, 2.0), seconds=30.0, params=P.FORCE_STOP_PARAMS, **L.CARS[car])
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe, stop_hold_s=8.0)
  flags = [t["forcing_stop"] for t in probe.ticks]
  return {"v": v, "fired": any(flags), "first": next((i for i, f in enumerate(flags) if f), None), "stopped": r.ended == "stopped",
          "s_end": r.ego_s[-1], "v_end": r.v[-1]}


def line_ok(m):
  return m["stopped"] and -LATE_LIMIT <= m["overrun"] <= L.EPS


# measured (today's code): speeds where each side fails
EXPECTED = {
  "S": {"line_fail": [5.0] + [v for v in L.SPEEDS if v >= 9.0], "open_fired": [0.0, 1.0, 2.0, 3.0, 4.0, 4.5, 5.0]},
  "X": {"line_fail": [5.0] + [v for v in L.SPEEDS if v >= 9.0], "open_fired": [0.0, 1.0, 2.0, 3.0, 4.0, 4.5, 5.0]},
  "PREAP": {"line_fail": [v for v in L.SPEEDS if v >= 10.0], "open_fired": [0.0, 1.0, 2.0, 3.0, 4.0, 4.5]},
}


@pytest.mark.parametrize("car", [pytest.param(c, marks=pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "gate not met on today's code: " + {
    "S": ("the AP1 Model S fails both sides. Line 400 m (1312 ft) ahead: it stops before the line at 5.5-8 m/s (12-18 mph) only; " +
          "5 m/s (11 mph) is force-stopped 348 m (1142 ft) short, and from 9.0 m/s (20 mph) up it stops past the line or not at all " +
          "(8.5 m/s now stops 0.03 m past the line, inside the 0.5 m tolerance). " +
          "Open road: force stop fires from a standstill and at 1, 2, 3, 4, 4.5 and 5 m/s (0 to 11 mph) and stops the car"),
    "X": "the AP1 Model X gives exactly the Model S numbers",
    "PREAP": ("Pre-AP fails both sides. Line 400 m (1312 ft) ahead: it stops before the line up to 9.5 m/s (21 mph) and not from " +
              "10 m/s (22 mph). Open road: force stop fires from a standstill and at 1, 2, 3, 4 and 4.5 m/s (0 to 10 mph) " +
              "and stops the car")}[c]))) for c in CARS])
def test_force_stop_trigger_two_sided(car):
  line = [L.evaluate(v, car=car) for v in L.SPEEDS]
  opened = [open_road(car, v) for v in OPEN_SPEEDS]
  rows = []
  for m in opened:
    fired = f"FIRED from tick {m['first']}" if m["fired"] else "never"
    rows.append(f"open road v={m['v']:g} m/s: force stop {fired}, {'stopped' if m['stopped'] else 'kept driving'}, {m['s_end']:.0f} m in 30 s")
  P.report(f"two-sided force stop trigger, car {car}", [f"line side: {sum(line_ok(m) for m in line)}/{len(line)} speeds stop before the line", *rows])
  line_fail = [m["v"] for m in line if not line_ok(m)]
  open_fired = [m["v"] for m in opened if m["fired"] or m["stopped"]]
  if line_fail or open_fired:
    assert line_fail == EXPECTED[car]["line_fail"], line_fail
    assert open_fired == EXPECTED[car]["open_fired"], open_fired
    raise P.PropertyFailed(f"{car}: {len(line_fail)}/{len(line)} line speeds fail, force stop fires on an open road at {open_fired}")
