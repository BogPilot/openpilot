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
