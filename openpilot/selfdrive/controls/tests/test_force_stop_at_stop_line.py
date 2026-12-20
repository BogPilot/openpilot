"""Force Stops at a stop line (control-layering spec, defects S4 and step 9): does the car stop before the line?

Closed loop on today's code (radard, planner, LongControl, the CarController chain; plant with the CarParams actuator delay and the
harness first-order lag). Cars: the AP1 Model S (the headline numbers below), the AP1 Model X and Pre-AP (the real PreApCarController
pedal chain, calibrated pedal, camera only). Force Stops on (ForceStops plus its acknowledgement). The car cruises at its set speed v on
an open road toward a red light; the synthetic model reports the stop at the line once the line is inside its 10 s horizon
(v * 10 s) and the stop needs at least 0.3 m/s^2; there is no lead. Speeds 5-15 m/s in 0.5 m/s steps and 16-35 m/s in 1 m/s
steps. The line is LINE m ahead, beyond the model horizon at every speed, so every run starts before the stop is seen.
Property: the car comes to a stop with its front at or before the line (EPS 0.5 m).
Per speed the test reports (and the peak decel the planner asks for and the car actually gets): where the model first reports the
stop point (distance to the line), where force stop first engages, the decel needed from each of those points to stop at the line
(v^2 / 2d), the speed at the line and the overrun past it.
Measured findings are xfail(strict=True) with the numbers; the part that passes today is pinned as a normal test.
"""
import functools

import pytest

from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H

LINE = 400.0
CARS = {"S": {"car": "S"}, "X": {"car": "X"}, "PREAP": {"car": "PREAP", "files": H.PREAP_PEDAL_FILES}}
EPS = 0.5
SPEEDS = [5.0 + 0.5 * i for i in range(21)] + [float(v) for v in range(16, 36)]


def _seconds(v, line):
  return 30.0 if line is None else line / v + 40.0


@functools.cache
def evaluate(v, line=LINE, car="S"):
  sc = H.Scenario(f"force_stop_line_{car}_{v:g}ms_{line if line is not None else 'none'}", v0=v, v_set=v, seconds=_seconds(v, line),
                  stop_line=line, params=P.FORCE_STOP_PARAMS, **CARS[car])
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe)
  i0 = P.first_stop_index(r)
  stop_s = r.ego_s[i0] if i0 is not None else None
  flags = [t["forcing_stop"] for t in probe.ticks]
  first = next((i for i, f in enumerate(flags) if f), None)
  seen = next((i for i, m in enumerate(r.model_stop) if m), None)
  drops = [i for i in range(1, len(flags)) if flags[i - 1] and not flags[i]]

  def at_tick(k):   # (distance to the line, speed) at the start of planner tick k
    f = k * H.CTRL_PER_TICK
    s = r.ego_s[f - 1] if f > 0 else 0.0
    vv = r.v[f - 1] if f > 0 else v
    return (line - s if line is not None else None), vv

  def need(k):
    if k is None or line is None:
      return None, None, None
    d, vv = at_tick(k)
    return d, vv, (vv * vv / (2.0 * d) if d > 0 else float("inf"))

  seen_d, seen_v, seen_need = need(seen)
  fs_d, fs_v, fs_need = need(first)
  cross = next((i for i in range(len(r.v)) if line is not None and r.ego_s[i] >= line), None)
  return {"v": v, "stopped": i0 is not None, "stop_s": stop_s,
              "overrun": (stop_s - line) if (stop_s is not None and line is not None) else None,
              "v_at_line": r.v[cross] if cross is not None else 0.0, "crossed": cross is not None,
              "seen_d": seen_d, "seen_v": seen_v, "seen_need": seen_need, "fs_tick": first, "fs_d": fs_d, "fs_v": fs_v, "fs_need": fs_need,
              "drop_ticks": drops, "min_a": min(r.a_target), "min_plant_a": min(r.a), "s_end": r.ego_s[-1]}


def _f(x, fmt=".1f"):
  return "-" if x is None else format(x, fmt)


def _line(m):
  if not m["stopped"]:
    res = f"never stopped (past the line by {m['s_end'] - LINE:.0f} m at the end)" if m["crossed"] else "never stopped"
  else:
    res = f"stopped {m['overrun']:+.2f} m from the line"
  return (f"v={m['v']:4.1f} m/s: model stop seen {_f(m['seen_d'])} m before the line (needs {_f(m['seen_need'], '.2f')} m/s^2), " +
          f"force stop from {_f(m['fs_d'])} m at {_f(m['fs_v'], '.2f')} m/s (needs {_f(m['fs_need'], '.2f')} m/s^2), " +
          f"flag drops at ticks {m['drop_ticks']}, peak decel planner {-m['min_a']:.2f} car {-m['min_plant_a']:.2f}; " +
          f"speed at the line {m['v_at_line']:.2f} m/s, {res}")


def _ok(m):
  return m["stopped"] and m["overrun"] is not None and m["overrun"] <= EPS


@pytest.mark.parametrize("car", ["S", "X"])
def test_force_stop_stops_before_line_5_5_to_8ms(car):
  # today's passing region, pinned so a later step cannot lose it
  # 5.0 m/s is left out: there Force Stops already stops the car on the open road (see the open-road finding below)
  ms = [evaluate(v, car=car) for v in SPEEDS if 5.5 <= v <= 8.0]
  P.report("Force Stops at a line, 5.5-8 m/s", [_line(m) for m in ms])
  # 1.0: 6.3-16.8 m before the line (alpha stopped 1-16 m before it)
  assert all(-18.0 < m["overrun"] < -1.0 for m in ms), [_line(m) for m in ms]
  assert all(_ok(m) for m in ms), [_line(m) for m in ms if not _ok(m)]


# On alpha (0.11.2) this was the strict-xfail HEADLINE finding: the car did not stop at the line from 8.5 m/s up. On 1.0 (and on the
# 29cc08ce base) the AP1 Model S and Model X stop at or before the line at every speed from 5 to 35 m/s, so it is a normal test.
@pytest.mark.parametrize("car", ["S", "X"])
def test_force_stop_stops_before_line_5_to_35ms(car):
  # the AP1 Model X gives exactly the Model S numbers
  ms = [evaluate(v, car=car) for v in SPEEDS]
  P.report(f"Force Stops at a line {LINE:g} m ahead, 5-35 m/s, car {car}", [_line(m) for m in ms])
  bad = [m for m in ms if not _ok(m)]
  assert not bad, [_line(m) for m in bad]
  # from 22 to 26 m/s the car crosses the line at 0.11-0.14 m/s and stops within 0.01 m past it (inside the 0.5 m EPS above)
  assert all(m["v_at_line"] <= 0.15 for m in ms), [_line(m) for m in ms if m["v_at_line"] != 0.0]


OPEN_ROAD_SPEEDS = (3.0, 4.0, 4.5, 5.0, 5.5, 6.0)


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding on today's code: with Force Stops on, at 5 m/s and below the car is force-stopped on an open road with no line and " +
  "no lead (3.0, 4.0, 4.5 m/s from tick 30 = 1.5 s, stopped after 28 / 40 / 45 m; 5.0 m/s from tick 37, stopped after 52 m; " +
  "5.5 and 6.0 m/s not). The model-stopped test is 'model path shorter than 5 x horizon' (50 m), which a 10 s path at <= 5 m/s " +
  "always is. In the line sweep the same thing stops the 5.0 m/s run 348 m before a line 400 m ahead"))
@pytest.mark.parametrize("car", ["S", "X"])
def test_force_stop_never_stops_on_an_open_road(car):
  # no stop line, no lead: Force Stops must not bring the car to a stop
  ms = [evaluate(v, line=None, car=car) for v in OPEN_ROAD_SPEEDS]
  P.report("Force Stops on an open road (no line, no lead)",
           [f"v={m['v']} m/s: stopped={m['stopped']} at {_f(m['stop_s'])} m, force stop from tick {m['fs_tick']}" for m in ms])
  bad = [m for m in ms if m["stopped"] or m["fs_tick"] is not None]
  if bad:
    # 1.0: 3.0, 4.0 and 4.5 m/s are force-stopped (stopped after 25.7 / 37.1 / 42.9 m); 5.0 m/s no longer is (alpha: also 5.0 m/s)
    assert [(m["v"], m["fs_tick"]) for m in bad] == [(3.0, 30), (4.0, 30), (4.5, 30)], bad
    for m, s_stop in zip(bad, (25.7, 37.1, 42.9), strict=True):
      assert m["stop_s"] == pytest.approx(s_stop, abs=0.5), (m["v"], m["stop_s"])
    raise P.PropertyFailed(f"Force Stops acted on an open road: {[(m['v'], m['fs_tick'], m['stop_s']) for m in bad]}")


# ---------------------------------------------------------------- Pre-AP (the real PreApCarController pedal chain, camera only)

def test_force_stop_stops_before_line_pre_ap_5_to_9_5ms():
  # today's passing region on Pre-AP: stops 2.2-17 m before the line (it passes one step longer than the AP1 cars: 9.5 m/s)
  ms = [evaluate(v, car="PREAP") for v in SPEEDS if v <= 9.5]
  P.report("Force Stops at a line, Pre-AP, 5-9.5 m/s", [_line(m) for m in ms])
  assert all(_ok(m) for m in ms), [_line(m) for m in ms if not _ok(m)]
  assert all(-18.0 < m["overrun"] < -2.0 for m in ms), [_line(m) for m in ms]


# On alpha (0.11.2) this was a strict-xfail finding: Pre-AP did not stop at the line from 10 m/s. On 1.0 Pre-AP stops at or before
# the line at every speed from 5 to 35 m/s, so it is a normal test.
def test_force_stop_stops_before_line_pre_ap_5_to_35ms():
  ms = [evaluate(v, car="PREAP") for v in SPEEDS]
  P.report(f"Force Stops at a line {LINE:g} m ahead, 5-35 m/s, Pre-AP", [_line(m) for m in ms])
  bad = [m for m in ms if not _ok(m)]
  assert not bad, [_line(m) for m in bad]
  assert all(m["v_at_line"] <= 0.1 for m in ms), [_line(m) for m in ms if m["v_at_line"] != 0.0]


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding on today's code (Pre-AP): with Force Stops on, at 4.5 m/s and below the car is force-stopped on an open road with no line " +
  "and no lead (3.0, 4.0, 4.5 m/s from tick 30 = 1.5 s, stopped after 25.9 / 37.3 / 43.1 m); 5.0 m/s and above not"))
def test_force_stop_never_stops_on_an_open_road_pre_ap():
  ms = [evaluate(v, line=None, car="PREAP") for v in OPEN_ROAD_SPEEDS]
  P.report("Force Stops on an open road (no line, no lead), Pre-AP",
           [f"v={m['v']} m/s: stopped={m['stopped']} at {_f(m['stop_s'])} m, force stop from tick {m['fs_tick']}" for m in ms])
  bad = [m for m in ms if m["stopped"] or m["fs_tick"] is not None]
  if bad:
    assert [(m["v"], m["fs_tick"]) for m in bad] == [(3.0, 30), (4.0, 30), (4.5, 30)], bad
    for m, s_stop in zip(bad, (25.9, 37.3, 43.1), strict=True):
      assert m["stop_s"] == pytest.approx(s_stop, abs=0.5), (m["v"], m["stop_s"])
    raise P.PropertyFailed(f"Force Stops acted on an open road: {[(m['v'], m['fs_tick'], m['stop_s']) for m in bad]}")
