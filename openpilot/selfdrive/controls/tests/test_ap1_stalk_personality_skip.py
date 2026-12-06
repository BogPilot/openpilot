"""ap1_personality_step skips update() only when update() would do nothing: the personality write after the ring rests, the
read back and the shown value keep exactly the timing they had when update() ran every step."""
import random
from types import SimpleNamespace as NS

import pytest

from opendbc.car.tesla_ap1 import stalk_follow as SF
from openpilot.selfdrive.controls.lib import phase3_following as F
from openpilot.selfdrive.controls.tests.test_ap1_stalk_personality_write import Store, LOGGED_TWIST, QUICK_TWIST, AGGRESSIVE, STANDARD, RELAXED

RAWS = (0, 33, 66, 100, 133, 166, 200)


def step_every_time(sync, CS, current, now):
  """ap1_personality_step as it was: the decision and update() on every step."""
  bp = getattr(CS, "bogpilot", None)
  decision = SF.decision_from_seconds(getattr(bp, "ap1StalkFollowS", 0.0))
  if decision is not None:
    sync.update(decision, now)
  return current if sync.shown is None else sync.shown


class World:
  """One Ap1PersonalitySync on a Store, driven like selfdrived: step at 100 Hz, resolve from the 10 Hz params thread."""

  def __init__(self, step, stored, latency=0.0, lose=False):
    self.step, self.store = step, Store(stored, latency=latency, lose=lose)
    self.sync = F.Ap1PersonalitySync(self.store)
    self.updates = 0
    inner = self.sync.update

    def counted(decision, now):
      self.updates += 1
      return inner(decision, now)
    self.sync.update = counted
    self.current = stored
    self.log = []

  def restart(self):
    """selfdrived restarts: a new sync on the same Params, the stalk still where it was."""
    self.sync = F.Ap1PersonalitySync(self.store)
    inner = self.sync.update

    def counted(decision, now):
      self.updates += 1
      return inner(decision, now)
    self.sync.update = counted
    self.current = self.store.stored

  def tick(self, t, follow_s, screen=None):
    self.store.tick(t)
    if screen is not None:
      self.store.stored = screen
    cs = NS(bogpilot=NS(ap1StalkFollowS=follow_s))
    self.current = self.step(self.sync, cs, self.current, t)
    if round(t / 0.01) % 10 == 0:
      self.current = self.sync.resolve(self.store.stored, t)
    s = self.sync
    self.log.append((round(t, 3), self.current, s.shown, s._detent, s._target, s._pending, s._written, s._hold_t, s._traffic,
                     tuple(sorted(s._known, key=lambda v: (v is None, v))), s.writes, tuple(self.store.puts), self.store.stored))


def follow_for(raw):
  return SF.follow_seconds(SF.parse_stalk_raw(raw, None)) if raw is not None else 0.0


def script_from_changes(changes, end):
  """(t, follow_s) per 10 ms step from (t, raw) change points; raw None = not ready."""
  out, i, raw, t = [], 0, None, 0.0
  while t < end:
    while i < len(changes) and changes[i][0] <= t + 1e-9:
      raw = changes[i][1]
      i += 1
    out.append((round(t, 6), follow_for(raw)))
    t = round(t + 0.01, 6)
  return out


def run_both(script, stored=STANDARD, latency=0.0, lose=False, screen_at=None, restart_at=None):
  a, b = World(step_every_time, stored, latency, lose), World(F.ap1_personality_step, stored, latency, lose)
  for t, follow in script:
    for w in (a, b):
      if restart_at is not None and abs(t - restart_at) < 0.005:
        w.restart()
      w.tick(t, follow, screen=screen_at[1] if screen_at and abs(t - screen_at[0]) < 0.005 else None)
  assert a.log == b.log
  return a, b


def test_press_writes_once_after_the_ring_rests_on_the_same_timer():
  script = script_from_changes(((0.0, 200), (1.0, 66)), 5.0)
  a, b = run_both(script, stored=RELAXED)
  assert b.store.puts == [(pytest.approx(1.0 + F.AP1_PERSONALITY_SETTLE_S, abs=0.02), AGGRESSIVE)]
  assert b.updates < a.updates


def test_hold_calls_update_only_while_a_timer_runs():
  script = script_from_changes(((0.0, 200), (1.0, 66)), 40.0)
  a, b = run_both(script, stored=RELAXED)
  assert len(b.store.puts) == 1
  assert a.updates == len(script)
  # update() runs from the press until the read back is done, then not at all for the rest of the hold
  busy_steps = int((1.0 + F.AP1_PERSONALITY_SETTLE_S + F.AP1_PERSONALITY_VERIFY_S + 0.5) / 0.01)
  assert 0 < b.updates < busy_steps


def test_rapid_taps_write_once():
  a, b = run_both(script_from_changes(QUICK_TWIST, 6.0), stored=STANDARD)
  assert len(b.store.puts) == len(a.store.puts) == 1


def test_logged_twist_same_as_always_updating():
  for stored in (AGGRESSIVE, STANDARD, RELAXED):
    for latency, lose in ((0.0, False), (0.4, False), (3.0, False), (0.0, True)):
      run_both(script_from_changes(LOGGED_TWIST, 16.0), stored, latency, lose)


def test_restart_with_the_ring_where_it_was():
  script = script_from_changes(((0.0, 66), (0.5, 200)), 8.0)
  run_both(script, stored=AGGRESSIVE, restart_at=4.0)
  run_both(script, stored=RELAXED, restart_at=1.0)
  run_both(script, stored=STANDARD, restart_at=0.6)   # mid-settle


def test_screen_change_wins_same_as_before():
  script = script_from_changes(((0.0, 200), (1.0, 66)), 8.0)
  run_both(script, stored=RELAXED, screen_at=(1.1, STANDARD))
  run_both(script, stored=RELAXED, screen_at=(3.0, STANDARD))


def test_not_ready_and_return_to_the_same_detent():
  script = script_from_changes(((0.0, 200), (1.0, None), (2.0, 200), (3.0, 0), (3.2, None), (4.0, 33)), 8.0)
  run_both(script, stored=STANDARD)


def test_random_sequences_are_identical_in_every_state_field():
  rng = random.Random(77)
  for _ in range(60):
    t, changes = 0.0, []
    for _ in range(rng.randint(1, 14)):
      t += rng.choice([0.01, 0.05, 0.12, 0.29, 0.31, 0.6, 1.5, 4.0])
      changes.append((t, rng.choice(RAWS + (None,))))
    end = t + 8.0
    script = script_from_changes(changes, end)
    run_both(script, stored=rng.choice([AGGRESSIVE, STANDARD, RELAXED, None]),
             latency=rng.choice([0.0, 0.0, 0.2, 1.0, 4.0]), lose=rng.random() < .15,
             screen_at=(round(rng.uniform(0, end), 2), rng.choice([0, 1, 2])) if rng.random() < .4 else None,
             restart_at=round(rng.uniform(0, end), 2) if rng.random() < .3 else None)


def test_nan_follow_time_still_reaches_update_logic_unchanged():
  a, b = World(step_every_time, STANDARD), World(F.ap1_personality_step, STANDARD)
  for i in range(200):
    for w in (a, b):
      w.tick(i * 0.01, float("nan"))
  assert a.log == b.log and b.updates == 0
