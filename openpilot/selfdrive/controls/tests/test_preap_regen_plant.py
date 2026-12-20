"""Pre-AP on the measured regen plant (Phase A, tests only, today's code).

The Pre-AP car has no friction brake that openpilot can use: its only deceleration is regen, which openpilot gets by taking the
accelerator pedal signal to zero. The plant option "preap_regen" (golden_replay_harness.RegenPlant) makes the simulated Pre-AP car
deliver at most the measured regen-only decel at its speed (about 1.40 m/s^2 from 5 to 20 m/s, none below about 3 m/s, a ramp in
between, a power-limited projection above 20 m/s), after a 0.16 s command delay and a 0.19 s lag. "preap_regen_slow" uses a 0.37 s
lag (the median over every measured pedal ramp) as a sensitivity check.

Nothing limits the REQUEST. The planner, LongControl and the pedal controller ask for whatever they want, exactly as on the car; the
plant only models what the car can physically deliver. The hand-back check below is a measurement, not a cap either: it reports
when the decel needed to stop before the target first exceeds the proposed hand-back threshold for the current speed (with 1 s of
response delay), which is when a Pre-AP car would alert the driver to brake while openpilot keeps asking for full regen.

  hand-back thresholds (m/s^2) by current speed: 0-3 m/s 0.2, 3-5 0.5, 5-20 1.0, 20-25 0.8, 25-30 0.7, 30-35 0.6 (and above)
  needed decel = v^2 / (2 * (d - v * 1 s)), d = distance to the stop line or to the stopped car's rear bumper (infinite when
  d <= v * 1 s), counted from the first tick the car knows about the target (the model reports the stop / radard publishes the
  lead) or, for the no-stop artifacts, from the stop point the model wrongly reports

Measured findings are pinned (xfail strict where a property fails today) so any change shows up.
"""
import functools
import math

import pytest

from openpilot.selfdrive.controls.tests import ctrl_property_helpers as P
from openpilot.selfdrive.controls.tests import golden_replay_harness as H
from openpilot.selfdrive.controls.tests import test_force_stop_at_stop_line as L

REGEN = {"car": "PREAP", "files": H.PREAP_PEDAL_FILES, "plant": "preap_regen"}
PLANT_KW = {"preap_regen": REGEN, "preap_regen_slow": {**REGEN, "plant": "preap_regen_slow"}, "ideal": {"car": "PREAP", "files": H.PREAP_PEDAL_FILES}}
HANDBACK = ((3.0, 0.2), (5.0, 0.5), (20.0, 1.0), (25.0, 0.8), (30.0, 0.7), (35.0, 0.6))   # (speed below, m/s^2)
HANDBACK_DELAY = 1.0   # s
GRID_V = (5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0)
GRID_GAP = (15.0, 30.0, 50.0, 80.0, 150.0)
OPEN_SPEEDS = (0.0, 1.0, 2.0, 3.0, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 9.0, 10.0)
SLOW_SPEEDS = (5.0, 8.0, 9.0, 10.0, 15.0, 25.0, 35.0)


def handback_threshold(v):
  return next((thr for top, thr in HANDBACK if v < top), HANDBACK[-1][1])


def needed_decel(v, d):
  if v < 0.01:
    return 0.0
  room = d - v * HANDBACK_DELAY
  return v * v / (2.0 * room) if room > 0.0 else math.inf


def handback(r, dist, first_frame):
  """First frame from first_frame on where the needed decel exceeds the threshold: (t s, distance m, speed m/s, needed) or None.
  dist(i) is the distance from the car's front to the target at frame i (None: no target at that frame)."""
  if first_frame is None:
    return None
  for i in range(first_frame, len(r.v)):
    d = dist(i)
    if d is None:
      continue
    n = needed_decel(r.v[i], d)
    if n > handback_threshold(r.v[i]):
      return {"t": r.t[i], "d": d, "v": r.v[i], "need": n}
  return None


def _frame_of_tick(k):
  return None if k is None else k * H.CTRL_PER_TICK


@functools.cache
def line_run(v, plant="preap_regen", line=L.LINE):
  sc = H.Scenario(f"regen_line_{plant}_{v:g}ms", v0=v, v_set=v, seconds=line / v + 40.0, stop_line=line, params=P.FORCE_STOP_PARAMS,
                  **PLANT_KW[plant])
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe)
  i0 = P.first_stop_index(r)
  flags = [t["forcing_stop"] for t in probe.ticks]
  fs = next((i for i, f in enumerate(flags) if f), None)
  seen = next((i for i, m in enumerate(r.model_stop) if m), None)
  cross = next((i for i in range(len(r.v)) if r.ego_s[i] >= line), None)
  hb = handback(r, lambda i: line - r.ego_s[i], _frame_of_tick(seen))
  return {"v": v, "plant": plant, "stopped": i0 is not None, "overrun": (r.ego_s[i0] - line) if i0 is not None else None,
          "crossed": cross is not None, "v_at_line": r.v[cross] if cross is not None else 0.0, "t_line": r.t[cross] if cross is not None else None,
          "seen_d": line - (r.ego_s[seen * H.CTRL_PER_TICK - 1] if seen else 0.0) if seen is not None else None,
          "fs_d": line - r.ego_s[fs * H.CTRL_PER_TICK - 1] if fs else None, "peak_plan": -min(r.a_target), "peak_req": -min(r.requested),
          "peak_car": -min(r.a), "s_end": r.ego_s[-1], "handback": hb}


@functools.cache
def car_run(gap, v, plant="preap_regen"):
  sc = H.Scenario(f"regen_stop_{plant}_{gap:g}m_{v:g}ms", v0=v, v_set=v, seconds=90.0, cars=(H.Car(1, gap, 0.0),), **PLANT_KW[plant])
  r = P.run_loop(sc)
  known = next((k for k, p in enumerate(r.lead_present) if p), None)
  contact = next((i for i, g in enumerate(r.gap) if g == g and g < 0.0), None)
  hb = handback(r, lambda i: r.gap[i] if r.gap[i] == r.gap[i] else None, _frame_of_tick(known))
  return {"gap0": gap, "v0": v, "plant": plant, "ended": r.ended, "end_gap": r.gap[-1], "min_gap": min(g for g in r.gap if g == g),
          "v_contact": r.v[contact] if contact is not None else None, "t_contact": r.t[contact] if contact is not None else None,
          "peak_plan": -min(r.a_target), "peak_req": -min(r.requested), "peak_car": -min(r.a),
          "min_floor": -max(r.regen_floor) if r.regen_floor else None, "handback": hb, "known_t": r.tick_t[known] if known is not None else None}


@functools.cache
def open_run(v, plant="preap_regen"):
  sc = H.Scenario(f"regen_open_{plant}_{v:g}ms", v0=v, v_set=max(v, 2.0), seconds=30.0, params=P.FORCE_STOP_PARAMS, **PLANT_KW[plant])
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe, stop_hold_s=8.0)
  flags = [t["forcing_stop"] for t in probe.ticks]
  return {"v": v, "fired": any(flags), "stopped": r.ended == "stopped", "v_min": min(r.v), "v_end": r.v[-1], "s_end": r.ego_s[-1]}


NOSTOP = ("nostop_crest_20ms", "nostop_crest_short_20ms", "nostop_curve_20ms", "nostop_gantry_25ms", "nostop_gantry_slow_12ms",
          "nostop_rail_crossing_15ms", "nostop_crest_long_20ms", "nostop_gantry_long_15ms", "nostop_rail_crossing_long_10ms")


@functools.cache
def nostop_run(name):
  sc = H.SCENARIOS[name + "_preap_regen"]
  probe = P.Probe()
  r = P.run_loop(sc, probe=probe, stop_hold_s=8.0)
  flags = [t["forcing_stop"] for t in probe.ticks]

  def phantom(i):
    s = r.ego_s[i]
    return next((d for s0, s1, d in sc.phantom_stops if s0 <= s < s1), None)
  hb = handback(r, phantom, 0)
  return {"name": name, "flag_ticks": sum(flags), "stopped": r.ended == "stopped", "v0": sc.v0, "v_min": min(r.v), "handback": hb}


def _hb(h):
  if h is None:
    return "no hand-back"
  need = "inf" if math.isinf(h["need"]) else f"{h['need']:.2f}"
  return f"hand-back at {h['t']:.2f} s, {h['d']:.1f} m before the target at {h['v']:.2f} m/s (needs {need} m/s^2)"


def line_text(m):
  res = (f"stopped {m['overrun']:+.2f} m from the line" if m["stopped"] else
         (f"never stopped, crossed the line at {m['v_at_line']:.2f} m/s" if m["crossed"] else "never reached the line"))
  return (f"{m['plant']} v={m['v']:4.1f} m/s: seen {L._f(m['seen_d'])} m, force stop from {L._f(m['fs_d'])} m, peak decel planner " +
          f"{m['peak_plan']:.2f} request {m['peak_req']:.2f} car {m['peak_car']:.2f}; {res}; {_hb(m['handback'])}")


def car_text(m):
  contact = f", contact at {m['v_contact']:.2f} m/s" if m["v_contact"] is not None else ""
  return (f"{m['plant']} gap0={m['gap0']:g} m v0={m['v0']:g} m/s: {m['ended']}, end gap {m['end_gap']:.2f} m, min gap {m['min_gap']:.2f} m" +
          f"{contact}; peak decel planner {m['peak_plan']:.2f} request {m['peak_req']:.2f} car {m['peak_car']:.2f}; lead known at " +
          f"{L._f(m['known_t'], '.2f')} s; {_hb(m['handback'])}")


# ---------------------------------------------------------------- the plant itself

@pytest.mark.parametrize("v,ceiling", [(0.0, 0.10), (2.0, 0.10), (3.0, 0.10), (3.5, 0.65), (4.5, 1.39), (5.0, 1.40), (12.0, 1.40),
                                       (20.0, 1.40), (25.0, 1.13), (30.0, 1.01), (35.0, 0.94), (40.0, 0.94)])
def test_regen_ceiling_follows_the_measured_table(v, ceiling):
  assert H.preap_regen_ceiling(v) == pytest.approx(ceiling, abs=1e-9)


@pytest.mark.parametrize("plant,t90", [("preap_regen", 0.60), ("preap_regen_slow", 1.01)])
def test_regen_plant_delay_and_lag(plant, t90):
  # a step request of -3.0 m/s^2 at 10 m/s: nothing arrives for 0.16 s, the car never gets more than the 1.40 m/s^2 regen, and it
  # reaches 90 % of that after about 0.6 s (0.16 s command path + 0.44 s lag; slow: + 0.85 s)
  p = H.RegenPlant(plant, 0.0)
  a, hist = 0.0, []
  for _ in range(300):
    a = p.step(-3.0, a, 10.0)
    hist.append(a)
  assert all(x == 0.0 for x in hist[:16]) and hist[16] < 0.0
  assert min(hist) >= -1.40 - 1e-9 and hist[-1] == pytest.approx(-1.40, abs=1e-3)
  first90 = next(i for i, x in enumerate(hist) if x <= -0.9 * 1.40)
  assert (first90 + 1) * H.DT_CTRL == pytest.approx(t90, abs=0.02)


def test_regen_goldens_are_a_separate_labeled_set():
  regen = {n: s for n, s in H.SCENARIOS.items() if s.plant != "ideal"}
  assert len(regen) == 63 and all(s.plant == "preap_regen" and n.endswith("_regen") for n, s in regen.items())
  for n, s in regen.items():
    twin = H.SCENARIOS[n[:-len("_regen")]]
    assert twin.plant == "ideal" and twin.car == "PREAP" and twin.preap_pedal_live
    assert H.replace(twin, name=n, plant="preap_regen") == s
  # every Pre-AP scenario with a live pedal has its regen twin; the ideal-decel set keeps its names and its plant
  live = [n for n, s in H.SCENARIOS.items() if s.car == "PREAP" and s.preap_pedal_live and s.plant == "ideal"]
  assert sorted(n + "_regen" for n in live) == sorted(regen)


@pytest.mark.parametrize("name", ["stopped_lead_50m_from_15ms_preap_regen", "red_light_force_stop_preap_regen", "lead_brake_minus3_preap_regen"])
def test_regen_plant_never_limits_the_request(name):
  # the golden records what the controller asked for and what the car delivered: the request goes past the regen ceiling, the
  # delivered accel never does, and the request is exactly the car controller's output (nothing in the stack was capped)
  g = H.load_golden(name)
  req, floor, got = g["plant"]["requested"], g["plant"]["regenFloor"], g["plant"]["delivered"]
  assert req == g["ctrl"]["cc_accel"]
  assert min(r - f for r, f in zip(req, floor, strict=True)) < -0.3
  assert all(d >= f - 1e-12 for d, f in zip(got, floor, strict=True))
  assert min(g["plan"]["aTarget"]) < -1.7


# ---------------------------------------------------------------- force stop at a line on the regen plant

def _ok(m):
  return m["stopped"] and m["overrun"] is not None and m["overrun"] <= L.EPS


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding (Pre-AP, measured regen plant, Force Stops on, red light 400 m ahead): no speed from 5 to 35 m/s stops before the line. " +
  "Below about 3 m/s there is no regen, so even the slow approaches crawl over the line: 5 m/s stops 22.0 m past it (2.1 m/s at the " +
  "line), 8 m/s 27.3 m, 10 m/s 47.8 m, 11 m/s 70.6 m; from 11.5 m/s the car never stops (crosses at 12.9 m/s from 15, 24.8 from 25, " +
  "35.0 from 35). The pedal controller asks for up to 2.0 m/s^2; the car can deliver 1.40 at most"))
def test_force_stop_line_on_regen_plant():
  ms = [line_run(v) for v in L.SPEEDS]
  P.report("Pre-AP regen plant: Force Stops at a line 400 m ahead", [line_text(m) for m in ms])
  bad = [m for m in ms if not _ok(m)]
  if bad:
    by = {m["v"]: m for m in ms}
    assert len(bad) == len(ms), [m["v"] for m in ms if _ok(m)]
    # 1.0 pins (alpha: 22.02 / 27.26 / 47.79 / 70.63 m past the line, and never stopped from 11.5 m/s)
    for v, overrun, v_line in ((5.0, 20.70, 2.03), (8.0, 15.29, 1.75), (10.0, 24.12, 2.20), (11.0, 26.59, 2.31), (11.5, 27.70, 2.35),
                               (15.0, 34.13, 2.61), (25.0, 42.98, 2.94)):
      assert by[v]["stopped"] and by[v]["overrun"] == pytest.approx(overrun, abs=0.3), line_text(by[v])
      assert by[v]["v_at_line"] == pytest.approx(v_line, abs=0.15), line_text(by[v])
    assert all(by[v]["stopped"] for v in L.SPEEDS if v <= 26.0)
    assert all(not by[v]["stopped"] for v in L.SPEEDS if v >= 27.0)
    for v, v_line in ((27.0, 8.08), (35.0, 23.17)):
      assert by[v]["v_at_line"] == pytest.approx(v_line, abs=0.15), line_text(by[v])
    assert all(m["peak_car"] <= 1.40 + 1e-6 for m in ms)
    assert by[10.0]["peak_req"] == pytest.approx(4.03, abs=0.02) and by[10.0]["peak_car"] == pytest.approx(1.20, abs=0.01)
    raise P.PropertyFailed(f"{len(bad)}/{len(ms)} speeds do not stop before the line; first {line_text(bad[0])}")


# speed -> (hand-back time s, distance to the line m, speed m/s), measured
HANDBACK_LINE = {5.0: (76.03, 23.3, 3.00), 8.0: (51.38, 20.7, 2.68), 10.0: (39.12, 28.6, 5.00), 15.0: (26.91, 34.0, 7.30),
                 20.0: (10.05, 198.8, 20.0), 25.0: (6.00, 249.8, 25.0), 30.0: (3.35, 299.2, 30.0), 35.0: (1.45, 348.9, 35.0)}


def test_handback_point_at_the_line_on_regen_plant():
  # the hand-back check fires on every speed, at least 6 s before the car reaches the line on 1.0 (alpha: 7 s; the shortest gap on
  # 1.0 is 6.16 s at 14.5 m/s) (above 18 m/s as soon as the model
  # reports the line, about 10 s ahead); it is a report column, not a cap: the request is untouched
  ms = [line_run(v) for v in L.SPEEDS]
  P.report("Pre-AP regen plant: hand-back point at the line", [line_text(m) for m in ms])
  for m in ms:
    hb = m["handback"]
    assert hb is not None and m["t_line"] is not None and m["t_line"] - hb["t"] > 6.1, line_text(m)
  by = {m["v"]: m for m in ms}
  for v, (t, d, vv) in HANDBACK_LINE.items():
    hb = by[v]["handback"]
    assert hb["t"] == pytest.approx(t, abs=0.06) and hb["d"] == pytest.approx(d, abs=0.5) and hb["v"] == pytest.approx(vv, abs=0.05), line_text(by[v])


def test_slower_lag_changes_little():
  # sensitivity: with the 0.37 s lag (90 % in about 1 s) the overrun grows by at most 2 m and the hand-back point does not move
  # by more than 14 m (at 8 m/s it comes earlier, at a lower speed)
  for v in SLOW_SPEEDS:
    a, b = line_run(v), line_run(v, "preap_regen_slow")
    P.report(f"lag sensitivity {v:g} m/s", [line_text(a), line_text(b)])
    assert a["stopped"] == b["stopped"]
    if a["stopped"]:
      assert 0.0 <= b["overrun"] - a["overrun"] <= 2.0, (line_text(a), line_text(b))
    assert abs(a["handback"]["d"] - b["handback"]["d"]) <= 14.0, (line_text(a), line_text(b))


# ---------------------------------------------------------------- stopped car ahead on the regen plant

# (gap m, speed m/s) -> speed at contact m/s, measured; every case of the grid reaches the stopped car
# 1.0: (150 m, 5 m/s) now stops 6.11 m behind the stopped car instead of reaching it
CONTACT = {(15.0, 5.0): 2.85, (50.0, 10.0): 2.71, (150.0, 10.0): 2.30, (50.0, 15.0): 10.61, (150.0, 15.0): 2.58,
           (150.0, 20.0): 4.13, (150.0, 25.0): 16.66, (150.0, 30.0): 24.92, (150.0, 35.0): 31.27}


@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding (Pre-AP, measured regen plant, camera-only stopped car, no driver braking): every one of the 35 cases (15-150 m, " +
  "5-35 m/s) reaches the stopped car. Regen fades below about 3 m/s, so even a gentle approach (150 m from 5 m/s) crawls into it at " +
  "2.6 m/s; from 150 m the contact speed is 2.8 m/s at 15 m/s, 6.9 at 20, 16.7 at 25, 24.9 at 30 and 31.3 at 35 m/s. The planner " +
  "asks for up to 3.5 m/s^2; the car delivers at most 1.40. The hand-back alert comes first in every case"))
def test_stopped_car_on_regen_plant():
  ms = [car_run(g, v) for v in GRID_V for g in GRID_GAP]
  P.report("Pre-AP regen plant: stopped car ahead", [car_text(m) for m in ms])
  through = [m for m in ms if m["ended"] != "stopped"]
  if through:
    by = {(m["gap0"], m["v0"]): m for m in ms}
    assert len(through) == len(ms) - 1
    assert [(m["gap0"], m["v0"]) for m in ms if m["ended"] == "stopped"] == [(150.0, 5.0)]
    assert by[(150.0, 5.0)]["end_gap"] == pytest.approx(6.11, abs=0.05), car_text(by[(150.0, 5.0)])
    for key, vc in CONTACT.items():
      assert by[key]["v_contact"] == pytest.approx(vc, abs=0.1), car_text(by[key])
    assert all(m["handback"] is not None and m["handback"]["t"] < m["t_contact"] for m in through)
    assert all(m["peak_car"] <= 1.40 + 1e-6 for m in ms) and max(m["peak_req"] for m in ms) == pytest.approx(4.06, abs=0.01)
    raise P.PropertyFailed(f"{len(through)}/{len(ms)} stopped-car cases reach the car; e.g. {car_text(by[(150.0, 5.0)])}")


# ---------------------------------------------------------------- open road and no-stop artifacts on the regen plant

@pytest.mark.xfail(strict=True, raises=P.PropertyFailed, reason=(
  "finding (Pre-AP, measured regen plant, Force Stops on, open road, no line, no lead): force stop still fires from a standstill " +
  "and at 1, 2, 3, 4 and 4.5 m/s, as on the ideal plant. It stops the car from 0-2 m/s; from 3-4.5 m/s regen is too weak to stop it " +
  "and the car rolls on at 0.2-0.6 m/s"))
def test_open_road_on_regen_plant():
  ms = [open_run(v) for v in OPEN_SPEEDS]
  P.report("Pre-AP regen plant: open road", [str(m) for m in ms])
  fired = [m["v"] for m in ms if m["fired"] or m["stopped"]]
  if fired:
    assert fired == [0.0, 1.0, 2.0, 3.0, 4.0, 4.5], fired
    assert [m["v"] for m in ms if m["stopped"]] == [0.0, 1.0, 2.0]
    raise P.PropertyFailed(f"force stop fires on an open road at {fired}")


# name -> (flag ticks on the regen plant, hand-back distance m from the model's false stop point)
NOSTOP_PINS = {"nostop_crest_20ms": (1, 45.0), "nostop_crest_short_20ms": (0, 45.0), "nostop_curve_20ms": (7, 40.0),
               "nostop_gantry_25ms": (0, 35.0), "nostop_gantry_slow_12ms": (0, 35.0), "nostop_rail_crossing_15ms": (0, 60.0),
               "nostop_crest_long_20ms": (62, 45.0), "nostop_gantry_long_15ms": (40, 40.0), "nostop_rail_crossing_long_10ms": (170, 40.0)}


def test_nostop_artifacts_on_regen_plant():
  # the force stop flag behaves as on the ideal plant (none of these stops the car). A hand-back check fed by the model's own stop
  # point would alert on EVERY artifact, even the 0.6 s ones force stop ignores: the alert needs the same false-positive gating
  ms = [nostop_run(n) for n in NOSTOP]
  P.report("Pre-AP regen plant: no-stop artifacts", [f"{m['name']}: flag ticks {m['flag_ticks']}, lowest speed {m['v_min']:.2f} of " +
                                                    f"{m['v0']:g} m/s, {_hb(m['handback'])}" for m in ms])
  for m in ms:
    ticks, d = NOSTOP_PINS[m["name"]]
    assert m["flag_ticks"] == ticks and not m["stopped"], m
    assert m["handback"] is not None and m["handback"]["d"] == pytest.approx(d, abs=0.5), m
