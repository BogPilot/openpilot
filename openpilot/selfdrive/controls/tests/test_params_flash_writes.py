"""Flash writes per minute from BogPilot's onroad Params writers over a simulated 30 min drive (fake clocks, counting stores).

Run as a script it prints the counts as JSON, so the same file measures a tree before and after the memory-params change.
As a test it holds the new cadence: CurvatureData, PreviousSpeedLimit and MapBoxRequests each save at most once a minute
(plus the Park flush), and the two derived curve values only when their rounded value moves.
"""
import json
import random
import sys
import tempfile
from collections import Counter
from concurrent.futures import Future

DT = 0.05
DRIVE_S = 30 * 60


class CountStore:
  """ParamStore stand-in: every put is one flash write (Params.put or the file store)."""
  def __init__(self, **vals):
    self.vals = {k: str(v) for k, v in vals.items()}
    self.puts = Counter()

  def get(self, key, default=None):
    return self.vals.get(key, default)

  def get_float(self, key, default=0.0):
    try:
      return float(self.vals[key])
    except (KeyError, ValueError):
      return default

  def raw(self, key):
    return self.vals.get(key)

  def invalidate(self, key=None):
    pass

  def put(self, key, value, **kw):
    self.puts[key] += 1
    self.vals[key] = str(value)


class Clock:
  def __init__(self):
    self.t = 1000.0

  def __call__(self):
    return self.t


def _drive_csc(csc, clock, seed):
  rng = random.Random(seed)
  for i in range(int(DRIVE_S / DT)):
    clock.t += DT
    in_curve = (i * DT) % 30.0 >= 20.0
    k = 0.004 + 0.0002 * rng.randrange(60)
    csc.log_data(20.0, False, False, in_curve, False, 1.2 + 2.0 * rng.random(), k)


def sim_csc(seed=1):
  """Manual driving, no lead, no op long, a fresh install: a 10 s curve every 30 s, each curve a new bucket and a noisy lateral
  accel. The learning is far from done, so progress and the percentile move at almost every save (worst case for the gating)."""
  from openpilot.selfdrive.controls.lib.bogpilot_csc import CurveSpeedController
  store, clock = CountStore(), Clock()
  csc = CurveSpeedController(store, 3.0, clock=clock)
  _drive_csc(csc, clock, seed)
  return store.puts


def sim_csc_converged(seed=2):
  """The same drive on a car that has learned: every required bucket already holds 300+ samples, so progress sits at its
  cap and the percentile barely moves."""
  from openpilot.selfdrive.controls.lib.bogpilot_csc import CurveSpeedController
  store, clock = CountStore(), Clock()
  seeded = CurveSpeedController(store, 3.0, clock=clock)
  rng = random.Random(7)
  for n, key in enumerate(seeded.required_curvatures):
    seeded.curvature_data[key] = {"average": 1.2 + 2.0 * rng.random(), "count": 300, "last": n + 1}
  seeded.sample_number = len(seeded.required_curvatures)
  seeded.update_lateral_acceleration()
  seeded.persist()
  store.puts.clear()
  csc = CurveSpeedController(store, 3.0, clock=clock)         # next drive: reads what was saved
  _drive_csc(csc, clock, seed)
  return store.puts


def sim_previous_limit(change_every_s, park_at_end=True):
  from openpilot.selfdrive.controls.tests.test_phase3_speed_control import CP_AP1, MPH, Sm, toggles
  from openpilot.selfdrive.controls.tests.test_phase3_speed_control import FakeStore
  import openpilot.selfdrive.controls.lib.phase3_speed_control as sc
  from opendbc.car.structs import car
  G = car.CarState.GearShifter
  clock, store = Clock(), FakeStore()
  ctl = sc.Ap1SpeedControl(CP_AP1, store=store, toggles_fn=lambda: toggles(), clock=clock, adopted=True, auto_speed=True)
  tmp = tempfile.mkdtemp(prefix="ram_params_mem_")
  if hasattr(ctl, "_mem"):      # the production wiring creates this itself; tests inject a store, so attach one here
    from pathlib import Path
    from openpilot.common.bogpilot_ram_params import RamParams as MemParams
    ctl._mem = MemParams(root=Path(tmp))
  sm = Sm()
  sm["carState"].gearShifter = G.drive
  limits = [25, 30, 35, 40, 45, 50, 55, 65]
  n, next_change = 0, 0.0
  for i in range(int(DRIVE_S / DT)):
    clock.t += DT
    if i * DT >= next_change:
      n += 1
      ctl._persist_previous(limits[n % len(limits)] * MPH)
      next_change += change_every_s
    ctl._previous_limit_tick(sm)
  if park_at_end:
    sm["carState"].gearShifter = G.park
    ctl._previous_limit_tick(sm)
  return Counter({"PreviousSpeedLimit": sum(1 for k, _ in store.puts if k == "PreviousSpeedLimit")}), n


class SyncExecutor:
  def submit(self, fn):
    f = Future()
    f.set_result(fn())
    return f


class Resp:
  def raise_for_status(self):
    pass

  def json(self):
    return {"matchings": [{"legs": [{"annotation": {"distance": [45.0], "maxspeed": [{"speed": 50, "unit": "km/h"}]}}]}]}


class Session:
  def get(self, url, params=None, timeout=None):
    return Resp()


def sim_mapbox(park_at_end=True):
  """A Mapbox key set, 20 m/s: a request for each ~45 m segment, about every 2.3 s."""
  import datetime
  from openpilot.system.bogpilot.osm import mapbox as mb
  clock, store = Clock(), CountStore()
  kw = {"clock": clock}
  try:
    f = mb.MapboxFiller(store=store, session=Session(), ping=lambda u: True, executor=SyncExecutor(), **kw)
  except TypeError:
    f = mb.MapboxFiller(store=store, session=Session(), ping=lambda u: True, executor=SyncExecutor())
  f.set_token("pk.t")
  now = datetime.datetime(2026, 11, 9, 12, 0, tzinfo=datetime.timezone.utc)
  gps = {"latitude": 0.5, "longitude": -0.5, "bearing": 90.0}
  for _ in range(int(DRIVE_S / DT)):
    clock.t += DT
    f.update(gps, now, True, 20.0, 0.0)
  if park_at_end and hasattr(f, "flush"):
    f.flush()
  return store.puts, f.mapbox_requests["total_requests"]


def measure():
  out = {}
  out["csc_fresh_install"] = dict(sim_csc())
  out["csc_converged"] = dict(sim_csc_converged())
  pl_worst, n_worst = sim_previous_limit(15.0)
  pl_meas, n_meas = sim_previous_limit(DRIVE_S / 19.0)
  out["prev_limit_every_15s"] = {"changes": n_worst, **pl_worst}
  out["prev_limit_19_per_31min"] = {"changes": n_meas, **pl_meas}
  mbp, reqs = sim_mapbox()
  out["mapbox"] = {"requests": reqs, **mbp}
  mins = DRIVE_S / 60
  out["per_minute"] = {
    "CSC_fresh_install_3_keys": round(sum(out["csc_fresh_install"].values()) / mins, 2),
    "CSC_converged_3_keys": round(sum(out["csc_converged"].values()) / mins, 2),
    "PreviousSpeedLimit_every_15s": round(pl_worst["PreviousSpeedLimit"] / mins, 2),
    "PreviousSpeedLimit_19_per_31min": round(pl_meas["PreviousSpeedLimit"] / mins, 2),
    "MapBoxRequests": round(mbp["MapBoxRequests"] / mins, 2),
  }
  return out


def test_curve_data_saves_once_a_minute_even_on_a_fresh_install():
  puts = sim_csc()
  assert puts["CurvatureData"] <= DRIVE_S / 60 + 1
  assert puts["CalibrationProgress"] <= puts["CurvatureData"] and puts["CalibratedLateralAcceleration"] <= puts["CurvatureData"]


def test_converged_car_saves_curve_data_and_hardly_ever_the_derived_values():
  puts = sim_csc_converged()
  assert puts["CurvatureData"] >= 25
  assert puts["CalibrationProgress"] == 0
  assert puts["CalibratedLateralAcceleration"] <= 0.2 * puts["CurvatureData"]


def test_previous_speed_limit_saves_at_most_once_a_minute_plus_the_first_and_park():
  puts, changes = sim_previous_limit(15.0)
  assert changes > 100
  assert puts["PreviousSpeedLimit"] <= DRIVE_S / 60 + 2


def test_mapbox_count_saves_at_most_once_a_minute_plus_park():
  puts, requests = sim_mapbox()
  assert requests > 500
  assert puts["MapBoxRequests"] <= DRIVE_S / 60 + 2


def test_report_counts():
  """Prints the counts, and saves them under $HOME/counts.json when HOME is a scratch directory (the test runner's evidence dir)."""
  import os
  text = json.dumps(measure(), sort_keys=True)
  print("COUNTS " + text)
  home = os.environ.get("HOME", "")
  if home.startswith("/evidence"):
    with open(os.path.join(home, "counts.json"), "w") as f:
      f.write(text)


if __name__ == "__main__":
  json.dump(measure(), sys.stdout, indent=1, sort_keys=True)
  print()
