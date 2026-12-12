"""AP1 radar lead guards: the close radar object that first shows up while stopped and the camera does not see is left out
of the lead pick; a car tracked before the stop, one the camera sees, or one farther than 15 ft never is."""
from types import SimpleNamespace

from openpilot.selfdrive.controls.lib import radar_lead_guards as G

V_STATIONARY = 4.0


def tr(d):
  return SimpleNamespace(dRel=d)


def test_new_close_object_while_stopped_without_camera_is_a_ghost():
  f = G.StoppedGhostFilter()
  f.track_created(7, 0.0)
  assert f.ghost_ids(0.0, {7: tr(3.0)}, 0.05, 0.4, V_STATIONARY) == {7}
  assert f.ghost_ids(1.0, {7: tr(2.5)}, 0.05, 0.4, V_STATIONARY) == {7}     # creeping toward it


def test_car_tracked_before_the_stop_is_never_a_ghost():
  f = G.StoppedGhostFilter()
  f.track_created(3, 8.0)                                                 # created while moving
  assert f.ghost_ids(0.0, {3: tr(3.0)}, 0.0, 0.4, V_STATIONARY) == set()


def test_camera_seeing_a_car_or_distance_or_speed_ends_it():
  f = G.StoppedGhostFilter()
  f.track_created(7, 0.0)
  assert f.ghost_ids(0.0, {7: tr(3.0)}, 0.6, 0.4, V_STATIONARY) == set()   # the camera sees a car
  assert f.ghost_ids(0.0, {7: tr(G.GHOST_MAX_D_M + 0.1)}, 0.0, 0.4, V_STATIONARY) == set()
  assert f.ghost_ids(V_STATIONARY, {7: tr(3.0)}, 0.0, 0.4, V_STATIONARY) == set()


def test_pruned_tracks_forget_where_they_were_born():
  f = G.StoppedGhostFilter()
  f.track_created(7, 0.0)
  f.prune([])
  assert f.ghost_ids(0.0, {7: tr(3.0)}, 0.0, 0.4, V_STATIONARY) == set()


def test_numbers():
  assert G.GHOST_MAX_D_M * 3.28084 < 15.2 and G.GHOST_STOPPED_MS < 0.35


DT = 0.05


def run_hold(frames, **kw):
  h = G.FarLeadHold(DT)
  return [h.update(**dict(kw, present=p)) for p in frames]


def test_far_unconfirmed_slow_closing_lead_needs_a_steady_half_second():
  out = run_hold([True] * 12, v_ego=20.0, d_rel=100.0, v_lead=18.0, model_prob=0.45)
  n = round(G.FAR_HOLD_S / DT)
  assert out[:n - 1] == [False] * (n - 1) and all(out[n - 1:])


def test_a_far_blink_shorter_than_the_hold_never_counts():
  out = run_hold([True, True, False, True, True, False] * 3, v_ego=20.0, d_rel=110.0, v_lead=19.0, model_prob=0.4)
  assert not any(out[i] for i, p in enumerate([True, True, False, True, True, False] * 3) if p)


def test_close_confirmed_or_fast_closing_leads_are_never_held():
  assert run_hold([True], v_ego=20.0, d_rel=50.0, v_lead=18.0, model_prob=0.1) == [True]       # under 200 ft
  assert run_hold([True], v_ego=20.0, d_rel=100.0, v_lead=18.0, model_prob=0.6) == [True]      # camera confirmed
  assert run_hold([True], v_ego=30.0, d_rel=100.0, v_lead=0.0, model_prob=0.1) == [True]       # 3.3 s to reach it


def test_a_counted_lead_stays_counted_as_it_moves_away():
  h = G.FarLeadHold(DT)
  assert h.update(v_ego=20.0, present=True, d_rel=40.0, v_lead=18.0, model_prob=0.9)
  assert h.update(v_ego=20.0, present=True, d_rel=120.0, v_lead=25.0, model_prob=0.3)


def test_far_numbers():
  assert 199 < G.FAR_MIN_D_M * 3.28084 < 201 and G.FAR_HOLD_S <= 0.5 and G.FAR_MIN_TTC_S >= 8.0
