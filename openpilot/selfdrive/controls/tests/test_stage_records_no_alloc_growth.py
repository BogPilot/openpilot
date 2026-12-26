"""Step 1: the stage records do not grow memory over a long drive, and log at most one winner event per stage per second.

A 10-minute synthetic drive (12,000 planner ticks at 20 Hz) runs closed loop twice through golden_replay_harness, once with the
records on and once with them off. Everything else in the two runs is identical, so the difference in memory growth after the
warm-up is what the records keep. It must stay under a small fixed bound (not exactly zero: the interpreter and logging allocate
small amounts). Allocations made inside arbitration_record.py and still alive at the end are checked against the same bound.
"""
import gc
import tracemalloc
from unittest import mock

import pytest

from openpilot.selfdrive.controls.lib import arbitration_record as ar
from openpilot.selfdrive.controls.tests.golden_replay_harness import Car, Scenario, run_scenario

SECONDS = 600.0
TICKS = int(SECONDS * 20)
WARMUP_TICKS = 2000
MAX_GROWTH_BYTES = 64 * 1024
MAX_GROWTH_OBJECTS = 200
STAGES = ("speed_target", "accel_limits", "arbitration", "lead_selection")


def _drive():
  # a lead that speeds up and slows down every 40 s, a car that moves into the lane and out again every 60 s, and a posted limit
  # (Speed Limit Controller) that a held stalk overrides every 90 s with a tap between
  lead_accel = tuple((t, a) for k in range(15) for t, a in ((40.0 * k, 0.0), (40.0 * k + 10.0, -1.0), (40.0 * k + 20.0, 0.0),
                                                            (40.0 * k + 30.0, 1.0)))
  cut_y = tuple(p for k in range(10) for p in ((60.0 * k, 3.6), (60.0 * k + 20.0, 3.6), (60.0 * k + 23.0, 0.0),
                                               (60.0 * k + 35.0, 0.0), (60.0 * k + 38.0, 3.6)))
  stalk = tuple(p for k in range(7) for p in ((90.0 * k + 5.0, 90.0 * k + 6.2, "accel"), (90.0 * k + 50.0, 90.0 * k + 50.15, "decel")))
  return Scenario("long_drive_records", v0=22.0, v_set=25.0, seconds=SECONDS,
                  cars=(Car(1, 60.0, 22.0, accel=lead_accel), Car(2, 30.0, 20.0, y=cut_y)), stalk=stalk,
                  dash_limit=20.1168)


class EventCheck:
  """cloudlog.event stand-in: checks the rate on the fly and keeps only counters (it must not grow memory itself)."""

  def __init__(self):
    self.last = dict.fromkeys(STAGES)
    self.count = dict.fromkeys(STAGES, 0)
    self.too_fast = 0
    self.mono = 0

  def __call__(self, event, stage=None, **kw):
    if event != ar.EVENT:
      return
    last = self.last[stage]
    if last is not None and self.mono - last < ar.LOG_INTERVAL_NS:
      self.too_fast += 1
    self.last[stage] = self.mono
    self.count[stage] += 1


def _run(enabled):
  events = EventCheck()
  marks = {}
  init_p, init_l = ar.PlannerRecords.__init__, ar.LeadRecord.__init__

  def planner_init(self):
    init_p(self)
    self.enabled = enabled

  def lead_init(self):
    init_l(self)
    self.enabled = enabled

  def observer(tick, planner, rd, sm, lp):
    events.mono = sm.logMonoTime['modelV2']
    if tick == WARMUP_TICKS or tick == TICKS - 1:
      gc.collect()
      marks[tick] = (tracemalloc.get_traced_memory()[0], len(gc.get_objects()),
                     tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, ar.__file__)]) if enabled else None)

  # the event's mono time is the modelV2 time of the tick being recorded; the observer runs after the planner, so the event for a
  # tick is checked against the previous tick's time at worst (50 ms), well inside the one-second rule's margin
  with mock.patch.object(ar.PlannerRecords, "__init__", planner_init), mock.patch.object(ar.LeadRecord, "__init__", lead_init), \
       mock.patch.object(ar.cloudlog, "event", events):
    tracemalloc.start(1)
    try:
      run_scenario(_drive(), observer=observer)
    finally:
      tracemalloc.stop()
  (b0, o0, s0), (b1, o1, s1) = marks[WARMUP_TICKS], marks[TICKS - 1]
  kept = sum(st.size_diff for st in s1.compare_to(s0, "filename")) if enabled else 0
  return b1 - b0, o1 - o0, kept, events


@pytest.fixture(scope="module")
def runs():
  return _run(True), _run(False)


def test_records_do_not_grow_memory(runs):
  (b_on, o_on, kept, _), (b_off, o_off, _, _) = runs
  print(f"growth after warm-up: on {b_on} B / {o_on} objects, off {b_off} B / {o_off} objects, alive from the record module {kept} B")
  assert b_on - b_off < MAX_GROWTH_BYTES, (b_on, b_off)
  assert o_on - o_off < MAX_GROWTH_OBJECTS, (o_on, o_off)
  assert kept < MAX_GROWTH_BYTES, kept


def test_winner_events_at_most_once_per_second_per_stage(runs):
  (_, _, _, ev), (_, _, _, ev_off) = runs
  assert ev.too_fast == 0, ev.count
  assert all(n <= SECONDS + 1 for n in ev.count.values()), ev.count
  # the drive keeps changing the accel limit, arbitration and lead winners; the speed target stays with the limit controller
  # (its override is part of that stage's value), so it logs once. Speed target winner changes are covered per scenario in
  # test_arbitration_record_complete.py. Nothing is logged with the records off.
  assert ev.count["speed_target"] >= 1 and all(ev.count[s] >= 2 for s in STAGES[1:]), ev.count
  assert sum(ev_off.count.values()) == 0
