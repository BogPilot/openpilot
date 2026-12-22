"""AP1 long stalk hold: Experimental Mode switches on the hold's frame, not when the saved param comes back.

card saves ExperimentalMode with a non blocking put. The new value is visible to other processes only after the
writer thread's fsync, which took 0.35-3.2 s on a bench comma device while engaged, so the published mode used to switch
late, often after the stalk was released. These tests run the real selfdrived / card methods (AST-extracted, inert
fakes, no sockets, processes or real Params) against a param store whose writes land 3 s late.
"""
import ast
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from opendbc.car.tesla_ap1.phase3_stalk_controls import (
  AP1, PENDING_TIMEOUT_S, ExperimentalHold, PendingExperimental, apply_experimental_toggle, experimental_hold_flips)

ROOT = Path(__file__).resolve().parents[2]
WRITE_DELAY_S = 3.0
DT = 0.01


class Clock:
  def __init__(self):
    self.t = 100.0

  def __call__(self):
    return self.t


class SlowParams:
  """Non blocking writes become visible WRITE_DELAY_S later, in order (one writer thread). delay=None: never."""
  def __init__(self, clock, delay=WRITE_DELAY_S, **values):
    self.clock = clock
    self.delay = delay
    self.values = {"ExperimentalMode": False, "ExperimentalModeConfirmed": True, **values}
    self.queue = []
    self.writes = []

  def _land(self):
    while self.queue and self.queue[0][0] <= self.clock():
      _, key, value = self.queue.pop(0)
      self.values[key] = value

  def get_bool(self, key, block=False):
    self._land()
    return bool(self.values.get(key, False))

  def get(self, key, return_default=False, block=False):
    self._land()
    return self.values.get(key)

  def put_bool(self, key, value, block=False):
    self.writes.append((key, value, block))
    if self.delay is not None:
      land = max([self.clock() + self.delay] + [q[0] for q in self.queue])
      self.queue.append((land, key, value))

  def put(self, key, value, block=False):
    self.put_bool(key, value, block)


# These tests cover the manual Chill / Experimental switch, i.e. automatic speed switched off
# (common/bogpilot_autospeed.py AUTOMATIC_SPEED = False). The automatic-speed tests at the end pass the real function.
AUTOMATIC_SPEED_OFF = lambda CP: False  # noqa: E731


def car_params(fp=AP1, long=True):
  return NS(carFingerprint=fp, dashcamOnly=False, passive=False, openpilotLongitudinalControl=long, brand="tesla_ap1")


def car_state(pull=False, fwd=False, can_valid=True):
  return NS(canValid=can_valid, bogpilot=NS(ap1StalkPullToggle=pull, ap1StalkFwdToggle=fwd))


def method(path, cls, name):
  tree = ast.parse((ROOT / path).read_text())
  klass = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
  fn = next(n for n in klass.body if isinstance(n, ast.FunctionDef) and n.name == name)
  fn.returns = None
  return fn


def compile_method(path, cls, name, scope):
  fn = method(path, cls, name)
  exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), f"<{cls}.{name}>", "exec"), scope)
  return scope[name]


class OneLoop:
  """params_thread runs its loop body once."""
  def __init__(self):
    self.calls = 0

  def is_set(self):
    self.calls += 1
    return self.calls > 1


class SM:
  def __init__(self, started=True):
    self.device = NS(started=started)
    self.valid = {"deviceState": True}
    self.alive = {"deviceState": True}

  def __getitem__(self, key):
    return self.device


class Selfdrived:
  """The real selfdrived ap1_stalk_experimental / params_thread on a fake self."""
  def __init__(self, clock, params, cp=None, started=True, auto=AUTOMATIC_SPEED_OFF):
    fake_time = NS(sleep=lambda s: None, monotonic=clock)
    scope = {"time": fake_time, "automatic_speed": auto}
    self.flip = compile_method("selfdrived/selfdrived.py", "SelfdriveD", "ap1_stalk_experimental", dict(scope))
    self.thread = compile_method("selfdrived/selfdrived.py", "SelfdriveD", "params_thread", dict(scope))
    self.obj = NS(CP=cp or car_params(), params=params, sm=SM(started), CS_prev=car_state(),
                  experimental_mode=params.get_bool("ExperimentalMode"), ap1_personality=None,
                  experimental_pending=PendingExperimental(clock=clock), is_metric=False, is_ldw_enabled=False,
                  disengage_on_accelerator=False, personality=1)

  def step(self, cs):
    self.flip(self.obj, cs)
    self.obj.CS_prev = cs
    return self.obj.experimental_mode

  def poll(self):
    self.thread(self.obj, OneLoop())
    return self.obj.experimental_mode


def card_stalk_statements(scope):
  """The real stalk lines of card.state_update: `mode = apply_experimental_toggle(...)` and the `if mode` block after it,
  run as `card_stalk(self, CS, started)` (the rest of state_update needs sockets and the CAN parser)."""
  fn = method("car/card.py", "Car", "state_update")
  body = fn.body
  i = next(k for k, n in enumerate(body) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
           and getattr(n.value.func, "id", None) == "apply_experimental_toggle")
  assert isinstance(body[i + 1], ast.If) and ast.unparse(body[i + 1].test) == "mode is not None"
  args = ast.arguments(posonlyargs=[], args=[ast.arg("self"), ast.arg("CS"), ast.arg("started")], kwonlyargs=[],
                       kw_defaults=[], defaults=[])
  wrapper = ast.FunctionDef(name="card_stalk", args=args, body=body[i:i + 2], decorator_list=[], returns=None,
                            type_params=[])
  exec(compile(ast.fix_missing_locations(ast.Module(body=[wrapper], type_ignores=[])), "<Car.state_update stalk>", "exec"),
       scope)
  return scope["card_stalk"]


class Card:
  """The real card stalk lines of state_update and params_thread on a fake self."""
  def __init__(self, clock, params, cp=None, started=True, auto=AUTOMATIC_SPEED_OFF):
    fake_time = NS(sleep=lambda s: None, monotonic=clock)
    self.started = started
    self.obj = NS(CP=cp or car_params(), params=params, experimental_mode=params.get_bool("ExperimentalMode"),
                  experimental_pending=PendingExperimental(clock=clock), is_metric=True, onroad_distance_button=False,
                  preap_engage_set_limit=None, trim_persist=None, CS_prev=None)
    scope = {"apply_experimental_toggle": apply_experimental_toggle, "time": fake_time, "automatic_speed": auto,
             "use_10hz_distance_button": lambda fp: False, "PREAP_ENGAGE_SET_REFRESH_S": 1.0}
    self.update = card_stalk_statements(dict(scope))
    self.thread = compile_method("car/card.py", "Car", "params_thread", dict(scope))

  def step(self, cs):
    self.update(self.obj, cs, self.started)
    return self.obj.experimental_mode

  def poll(self):
    self.thread(self.obj, OneLoop())
    return self.obj.experimental_mode


def run(clock, procs, frames, pulses=(), poll_every=10, start=0):
  """100 Hz steps; params threads every 0.1 s. Returns {frame: (selfdrived, card, saved)}."""
  out = {}
  for f in range(start, start + frames):
    cs = car_state(pull=f in pulses)
    shown = [p.step(cs) for p in procs]
    if f % poll_every == 0:
      shown = [p.poll() for p in procs]
    out[f] = tuple(shown) + (procs[0].obj.params.get_bool("ExperimentalMode"),)
    clock.t += DT
  return out


# ---- the pending guard on its own -------------------------------------------------------------------------------

def test_flip_shows_at_once_and_stale_reads_do_not_flip_back():
  clock = Clock()
  obj = NS(mode=False)
  pending = PendingExperimental(clock=clock)
  pending.resolve_into(False, obj, "mode")
  assert pending.flip_into(True, obj, "mode") is True and obj.mode is True and pending.pending
  for _ in range(29):
    clock.t += 0.1
    assert pending.resolve_into(False, obj, "mode") is True     # old value still on disk: ignored
  clock.t += 0.1
  assert pending.resolve_into(True, obj, "mode") is True and not pending.pending   # landed: saved matches, cleared
  clock.t += 0.1
  assert pending.resolve_into(False, obj, "mode") is False      # a later real change (Settings) is followed again


def test_read_from_before_the_flip_cannot_overwrite_it():
  # params_thread read False, then the step flipped, then the thread stores what it read
  clock = Clock()
  obj = NS(mode=False)
  pending = PendingExperimental(clock=clock)
  pending.resolve_into(False, obj, "mode")
  stale = False
  pending.flip_into(True, obj, "mode")
  assert pending.resolve_into(stale, obj, "mode") is True and obj.mode is True


def test_failed_write_reverts_to_saved_after_timeout():
  clock = Clock()
  obj = NS(mode=False)
  pending = PendingExperimental(clock=clock)
  pending.resolve_into(False, obj, "mode")
  pending.flip_into(True, obj, "mode")
  clock.t += PENDING_TIMEOUT_S - 0.05
  assert pending.resolve_into(False, obj, "mode") is True
  clock.t += 0.05
  assert pending.resolve_into(False, obj, "mode") is False and obj.mode is False and not pending.pending


def test_second_flip_while_first_write_pending_never_shows_an_old_value():
  clock = Clock()
  obj = NS(mode=False)
  pending = PendingExperimental(clock=clock)
  pending.resolve_into(False, obj, "mode")
  pending.flip_into(True, obj, "mode")
  clock.t += 1.0
  pending.flip_into(False, obj, "mode")
  shown = []
  for saved in [False, False, True, True, False, False]:       # stale, stale, write 1 lands, write 2 lands
    clock.t += 0.1
    shown.append(pending.resolve_into(saved, obj, "mode"))
  assert shown == [False] * 6 and not pending.pending


def test_flip_before_any_params_read_uses_the_shown_value_as_the_old_one():
  clock = Clock()
  obj = NS(mode=False)
  pending = PendingExperimental(clock=clock)
  pending.flip_into(True, obj, "mode")
  assert pending.resolve_into(False, obj, "mode") is True
  assert pending.resolve_into(True, obj, "mode") is True and not pending.pending


# ---- selfdrived and card, real methods ---------------------------------------------------------------------------

def test_published_mode_flips_on_the_hold_frame_with_a_3s_write():
  clock = Clock()
  params = SlowParams(clock)
  sd, card = Selfdrived(clock, params), Card(clock, params)
  out = run(clock, [sd, card], 600, pulses={123})
  assert out[122][:2] == (False, False)
  assert out[123][:2] == (True, True) and out[123][2] is False          # on the pulse frame, param still old
  assert all(out[f][:2] == (True, True) for f in range(123, 600))       # no flip back while the write is pending
  assert out[123 + 300][2] is True                                      # the write landed 3 s later
  assert sd.obj.experimental_pending.pending is False and card.obj.experimental_pending.pending is False
  assert params.writes == [("ExperimentalMode", True, False)]           # saved once, non blocking


def test_failed_write_reverts_both_after_timeout():
  clock = Clock()
  params = SlowParams(clock, delay=None)
  sd, card = Selfdrived(clock, params), Card(clock, params)
  out = run(clock, [sd, card], 700, pulses={50})
  timeout_frames = int(PENDING_TIMEOUT_S / DT)
  assert all(out[f][:2] == (True, True) for f in range(50, 50 + timeout_frames - 10))
  assert all(out[f][:2] == (False, False) for f in range(50 + timeout_frames + 10, 700))


def test_second_hold_during_a_pending_write_flips_back_from_the_shown_value():
  clock = Clock()
  params = SlowParams(clock)
  sd, card = Selfdrived(clock, params), Card(clock, params)
  out = run(clock, [sd, card], 1000, pulses={100, 250})                 # second hold 1.5 s later, write 1 not landed
  assert all(out[f][:2] == (True, True) for f in range(100, 250))
  assert all(out[f][:2] == (False, False) for f in range(250, 1000))    # never shows True again when write 1 lands
  assert [w[1] for w in params.writes] == [True, False]                 # card flipped from its own value, not the file
  assert out[999][2] is False


def test_stale_carstate_does_not_flip_selfdrived_twice():
  clock = Clock()
  params = SlowParams(clock)
  sd = Selfdrived(clock, params)
  sd.poll()
  cs = car_state(pull=True)
  assert sd.step(cs) is True
  sd.obj.CS_prev = cs                     # data_sample() handed back CS_prev: no new carState this step
  sd.flip(sd.obj, cs)
  assert sd.obj.experimental_mode is True


@pytest.mark.parametrize("blocked", ["unconfirmed", "offroad", "no_long", "preap", "can_invalid"])
def test_selfdrived_gate_matches_card(blocked):
  clock = Clock()
  params = SlowParams(clock, ExperimentalModeConfirmed=blocked != "unconfirmed")
  cp = car_params(fp="TESLA_PREAP_MODELS" if blocked == "preap" else AP1, long=blocked != "no_long")
  sd = Selfdrived(clock, params, cp=cp, started=blocked != "offroad")
  card = Card(clock, params, cp=cp, started=blocked != "offroad")
  cs = car_state(pull=True, can_valid=blocked != "can_invalid")
  assert experimental_hold_flips(params, cp, cs, blocked != "offroad") is False
  assert sd.step(cs) is False and card.step(cs) is False
  assert params.writes == []


def test_non_tesla_brand_never_flips():
  clock = Clock()
  params = SlowParams(clock)
  cp = car_params()
  cp.brand = "toyota"
  sd = Selfdrived(clock, params, cp=cp)
  assert sd.step(car_state(pull=True)) is False


# ---- detector unchanged: engage pull never flips, one flip per hold ------------------------------------------------

def hold_pulses(spd_by_frame, engaged_by_frame):
  det = ExperimentalHold(2)
  pulses = set()
  for f, spd in enumerate(spd_by_frame):
    now = 10.0 + f * DT
    sample_ns = int(round(now * 10)) * 100_000_000      # STW_ACTN_RQ arrives at 10 Hz
    if det.update(spd, engaged_by_frame[f], now, sample_ns, True, True, True, 1.23):
      pulses.add(f)
  return pulses


def test_engage_pull_held_past_threshold_never_flips():
  # pull starts disengaged (the engage pull), cruise engages 0.2 s in, held 3 s
  spd = [0] * 50 + [2] * 300 + [0] * 50
  engaged = [False] * 70 + [True] * 330
  pulses = hold_pulses(spd, engaged)
  assert pulses == set()
  clock = Clock()
  params = SlowParams(clock)
  sd, card = Selfdrived(clock, params), Card(clock, params)
  out = run(clock, [sd, card], 400, pulses=pulses)
  assert all(v[:2] == (False, False) for v in out.values()) and params.writes == []


def test_engaged_long_pull_flips_once_mid_hold_and_release_does_nothing():
  spd = [0] * 50 + [2] * 300 + [0] * 150
  engaged = [True] * 500
  pulses = hold_pulses(spd, engaged)
  assert len(pulses) == 1
  (pulse,) = pulses
  assert 50 + 120 <= pulse <= 50 + 135                                   # ~1.23 s into the hold, stalk still held
  clock = Clock()
  params = SlowParams(clock)
  sd, card = Selfdrived(clock, params), Card(clock, params)
  out = run(clock, [sd, card], 500, pulses=pulses)
  assert out[pulse - 1][:2] == (False, False) and out[pulse][:2] == (True, True)
  assert all(out[f][:2] == (True, True) for f in range(pulse, 500))      # release at frame 350 changes nothing
  assert len(params.writes) == 1


@pytest.mark.parametrize("long", [True, False])
def test_automatic_speed_hold_switches_nothing(long):
  """Automatic speed (common/bogpilot_autospeed.py): with openpilot longitudinal the published mode is always on and an
  engaged long pull neither flips it nor saves anything; without openpilot longitudinal nothing changes either."""
  from openpilot.common.bogpilot_autospeed import automatic_speed
  spd = [0] * 50 + [2] * 300 + [0] * 150
  engaged = [True] * 500
  pulses = hold_pulses(spd, engaged)
  assert len(pulses) == 1
  clock = Clock()
  params = SlowParams(clock)
  cp = car_params(long=long)
  sd = Selfdrived(clock, params, cp=cp, auto=automatic_speed)
  card = Card(clock, params, cp=cp, auto=automatic_speed)
  out = run(clock, [sd, card], 500, pulses=pulses)
  assert all(out[f][0] is long for f in range(0, 500, 10))   # selfdrived publishes automatic speed after each params read
  assert params.writes == []                                 # the hold saves nothing
  assert all(v[1] is False for v in out.values())            # card's own (unused) copy never flips
