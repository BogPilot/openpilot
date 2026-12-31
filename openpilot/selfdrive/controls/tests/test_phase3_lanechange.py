"""Deterministic lane-change policy tests plus a replay of the real consumers (no IPC/CAN).

The desire_helper and radard sources are read from this tree by default;
PHASE3_CORE_OVERLAY can point the replay at another tree root. AST-extracted
RadarD methods/functions avoid importing the AGNOS-only msgq/Kalman binaries;
real capnp schemas and the adjacent producer are used. This is not full
process / IPC / onroad validation.
"""

import ast
from collections import deque
from dataclasses import replace
import importlib.util
import inspect
import math
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

import numpy as np

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib.phase3_lanechange import (
  HUMAN_LANE_CHANGES_ACK,
  LANE_CHANGE_ACK,
  NUDGELESS_LANE_CHANGE_ACK,
  TURN_DESIRES_ACK,
  LaneChangePolicy,
  LaneChangeSettings,
  LaneChangeSettingsReader,
  STOCK_MIN_SPEED,
  adjacent_lane_width,
  bsm_side_occupied,
  configure,
  human_lane_change_track,
  human_lane_changes_adopted,
  human_lane_changes_default_on,
  lane_change_adopted,
  read_settings,
  turn_desires_adopted,
  valid_vision_lead,
)
from openpilot.selfdrive.controls.lib.bogpilot_radar import get_adjacent_lead
from openpilot.selfdrive.ui.bogpilot.phase3_lanechange import (
  visible_rows, ROWS, HUMAN_PATH, numeric_bounds, human_row_available,
  turn_desire_row_available, display_bool,
)
from opendbc.car.tesla_ap1.blindspot import Ap1Blindspot, BSM_CLEAR, BSM_SNA, BSM_STALE_S

LCS, LCD = log.LaneChangeState, log.LaneChangeDirection
ROOT = Path(__file__).resolve().parents[4]
OVERLAY = os.getenv('PHASE3_CORE_OVERLAY') or str(ROOT)  # default: replay this tree's own consumer files


class Store:
  def __init__(self, **values):
    self.values = {k: str(int(v)) if isinstance(v, bool) else str(v) for k, v in values.items()}

  def raw(self, k):
    return self.values.get(k)

  def tuning_level(self):
    return 3

  def honoured(self, k, level):
    return True

  def get_bool(self, k, default=False):
    return self.values.get(k, str(int(default))) in ('1', 'true', 'True', 'yes', 'on')

  def get_float(self, k, default=0.0):
    try:
      return float(self.values.get(k, default))
    except (TypeError, ValueError):
      return float(default)

  def put(self, k, v):
    self.values[k] = str(v)

  def put_bool(self, k, v):
    self.values[k] = '1' if v else '0'

  def invalidate(self, key=None):
    pass

def adopt_lane(store, **values):
  """Write prefs then adopt the Lane Changes panel (and optional Human/Turn markers)."""
  for k, v in values.items():
    if isinstance(v, bool):
      store.put_bool(k, v)
    else:
      store.put(k, v)
  store.put_bool(LANE_CHANGE_ACK, True)
  if "NudgelessLaneChange" in values:
    store.put_bool(NUDGELESS_LANE_CHANGE_ACK, True)
  return store

def adopt_human(store, **values):
  for k, v in values.items():
    if isinstance(v, bool):
      store.put_bool(k, v)
    else:
      store.put(k, v)
  store.put_bool(HUMAN_LANE_CHANGES_ACK, True)
  return store

def adopt_turn(store, **values):
  for k, v in values.items():
    if isinstance(v, bool):
      store.put_bool(k, v)
    else:
      store.put(k, v)
  store.put_bool(TURN_DESIRES_ACK, True)
  return store


def car(**kw):
  d = {
    'vEgo': 25.0,
    'leftBlinker': True,
    'rightBlinker': False,
    'leftBlindspot': False,
    'rightBlindspot': False,
    'steeringPressed': False,
    'steeringTorque': 0.0,
    'standstill': False,
  }
  return NS(**(d | kw))


def line(y):
  return NS(x=[0.0, 20.0, 80.0], y=[y, y, y])


def model(**kw):
  d = {
    'laneLines': [line(y) for y in (-5.4, -1.8, 1.8, 5.4)],
    'roadEdges': [line(-7.0), line(7.0)],
    'position': NS(x=[0.0, 20.0, 80.0], y=[0.0, 0.0, 0.0]),   # radard reads the model path (x and y) for the radar lead lock
    'meta': NS(laneChangeState=LCS.laneChangeStarting, laneChangeDirection=LCD.left),
  }
  return NS(**(d | kw))


class Track:
  def __init__(self, tid, d, y, speed=20.0):
    self.identifier, self.dRel, self.yRel, self.vLeadK = tid, d, y, speed
    self.vRel = 0.0

  def update(self, d, y, relative, speed):
    self.dRel, self.yRel, self.vRel, self.vLeadK = d, y, relative, speed

  def get_RadarState(self, model_prob=0.0):
    return {
      'present': True,
      'radar': True,
      'radarTrackId': self.identifier,
      'dRel': self.dRel,
      'yRel': self.yRel,
      'vRel': 0.0,
      'vLead': self.vLeadK,
      'vLeadK': self.vLeadK,
      'aLeadK': 0.0,
      'aLeadTau': 1.5,
      'modelProb': model_prob,
    }

  def potential_low_speed_lead(self, v):
    return abs(self.yRel) < 1 and v < 4 and 0.75 < self.dRel < 25


class PolicyTests(unittest.TestCase):
  def test_defaults_off_and_saved_preferences_unchanged(self):
    store = Store()
    self.assertFalse(read_settings(store).nudgeless)
    self.assertFalse(lane_change_adopted(store))
    for v in (False, True):
      # Without adoption, saved ON stays dormant and prefs are never rewritten.
      store = Store(NudgelessLaneChange=v, LaneChangeTime=2.5, MinimumLaneChangeSpeed=40)
      before = dict(store.values)
      cfg = read_settings(store)
      self.assertFalse(cfg.nudgeless)
      self.assertEqual(store.values, before)
      # Adopting the panel group alone never wakes a dormant NudgelessLaneChange=1.
      adopt_lane(store)
      before = dict(store.values)
      cfg = read_settings(store)
      self.assertFalse(cfg.nudgeless)
      self.assertEqual(cfg.delay, 2.5)
      self.assertEqual(store.values, before)
      # Only explicit NudgelessLaneChange adoption activates it.
      store.put_bool(NUDGELESS_LANE_CHANGE_ACK, True)
      before = dict(store.values)
      cfg = read_settings(store)
      self.assertEqual(cfg.nudgeless, v)
      self.assertEqual(cfg.delay, 2.5)
      self.assertEqual(store.values, before)

  def test_settings_units_and_stock_speed_floor(self):
    a = read_settings(adopt_lane(Store(), MinimumLaneChangeSpeed=40, LaneDetectionWidth=10))
    b = read_settings(adopt_lane(Store(IsMetric=True), MinimumLaneChangeSpeed=64.37376, LaneDetectionWidth=3.048))
    self.assertAlmostEqual(a.minimum_speed, b.minimum_speed)
    self.assertAlmostEqual(a.minimum_width, b.minimum_width)
    self.assertEqual(read_settings(adopt_lane(Store(), MinimumLaneChangeSpeed=0)).minimum_speed, STOCK_MIN_SPEED)

  def test_bad_numeric_preferences_fail_closed(self):
    for key in ('LaneChangeTime', 'LaneDetectionWidth', 'MinimumLaneChangeSpeed'):
      for value in ('nan', 'inf', '-1', 'garbage'):
        with self.subTest(key=key, value=value):
          self.assertFalse(read_settings(adopt_lane(Store(), NudgelessLaneChange=True, **{key: value})).nudgeless)

  def test_reader_fail_closed_instead_of_stale_automatic(self):
    s = adopt_lane(Store(), NudgelessLaneChange=True)
    r = LaneChangeSettingsReader(s)
    self.assertTrue(r.read(0).nudgeless)
    s.raw = lambda k: (_ for _ in ()).throw(OSError('unreadable'))
    self.assertFalse(r.read(2).nudgeless)

  def test_human_hardware_longitudinal_and_parent_gates(self):
    s = adopt_human(Store(HumanLaneChanges=True, LongitudinalTune=True))
    cp = NS(radarUnavailable=False, openpilotLongitudinalControl=True)
    self.assertTrue(read_settings(s, cp).human)
    self.assertFalse(read_settings(s).human)
    for k in ('radarUnavailable', 'openpilotLongitudinalControl'):
      bad = NS(**vars(cp))
      setattr(bad, k, k == 'radarUnavailable')
      self.assertFalse(read_settings(s, bad).human)
    self.assertFalse(read_settings(adopt_human(Store(HumanLaneChanges=True, LongitudinalTune=False)), cp).human)

  def test_delay_and_opposing_intent_blindspot_resets(self):
    for side in ('left', 'right'):
      cs = car(leftBlinker=side == 'left', rightBlinker=side == 'right')
      p = LaneChangePolicy()
      cfg = LaneChangeSettings(nudgeless=True, delay=0.2)
      self.assertFalse(p.observe(cs, True, False, cfg, model(), True))
      for _ in range(3):
        self.assertFalse(p.observe(cs, True, True, cfg, model(), True))
      self.assertTrue(p.observe(cs, True, True, cfg, model(), True))
      setattr(cs, side + 'Blindspot', True)
      self.assertFalse(p.observe(cs, True, True, cfg, model(), True))
      self.assertEqual(p.wait, 0)
      setattr(cs, side + 'Blindspot', False)
      cs.steeringPressed = True
      cs.steeringTorque = -1 if side == 'left' else 1
      self.assertFalse(p.observe(cs, True, True, cfg, model(), True))
      self.assertEqual(p.wait, 0)

  def test_safety_negative_matrix(self):
    cfg = LaneChangeSettings(nudgeless=True, delay=0)
    for kw in (
      {'rightBlinker': True},
      {'leftBlinker': False},
      {'standstill': True},
      {'vEgo': 0},
      {'vEgo': math.nan},
      {'leftBlindspot': True},
      {'steeringPressed': True, 'steeringTorque': -1},
    ):
      p = LaneChangePolicy()
      cs = car(**kw)
      p.observe(cs, True, False, cfg, model(), True)
      self.assertFalse(p.observe(cs, True, True, cfg, model(), True), kw)
    for active, valid, settings in (
      (False, True, cfg),
      (True, False, cfg),
      (True, True, replace(cfg, enabled=False)),
      (True, True, replace(cfg, nudgeless=False)),
    ):
      p = LaneChangePolicy()
      p.observe(car(), active, False, settings, model(), valid)
      self.assertFalse(p.observe(car(), active, True, settings, model(), valid))

  def test_reengage_held_signal_and_mid_signal_flip_not_automatic(self):
    p = LaneChangePolicy()
    cfg = LaneChangeSettings(nudgeless=True, delay=0)
    p.observe(car(), False, False, cfg, model(), True)
    self.assertFalse(p.observe(car(), True, True, cfg, model(), True))
    p.observe(car(leftBlinker=False), True, False, cfg, model(), True)
    p.observe(car(), True, False, cfg, model(), True)
    self.assertTrue(p.observe(car(), True, True, cfg, model(), True))
    self.assertFalse(p.observe(car(leftBlinker=False, rightBlinker=True), True, True, cfg, model(), True))

  def test_one_per_signal_completion_requires_signal_release(self):
    p = LaneChangePolicy()
    cfg = LaneChangeSettings(nudgeless=True, delay=0, one_per_signal=True)
    p.observe(car(), True, False, cfg, model(), True)
    p.started(cfg)
    self.assertFalse(p.observe(car(), True, True, cfg, model(), True))
    p.observe(car(leftBlinker=False), True, False, cfg, model(), True)
    p.observe(car(), True, False, cfg, model(), True)
    self.assertTrue(p.observe(car(), True, True, cfg, model(), True))

  def test_width_roadedge_and_missing_geometry(self):
    m = model()
    self.assertAlmostEqual(adjacent_lane_width(m, True), 3.6)
    cfg = LaneChangeSettings(nudgeless=True, delay=0, minimum_width=3.0)
    for bad in (model(roadEdges=[line(-3), line(7)]), model(laneLines=[]), model(roadEdges=[]), model(roadEdges=[line(math.nan), line(7)])):
      p = LaneChangePolicy()
      p.observe(car(), True, False, cfg, bad, True)
      self.assertFalse(p.observe(car(), True, True, cfg, bad, True))

  def test_human_native_row_gate_and_saved_off_is_still_visible(self):
    cp = NS(radarUnavailable=False, openpilotLongitudinalControl=True)
    store = Store(LongitudinalTune=True, HumanLaneChanges=False)
    self.assertFalse(human_row_available(store, cp))
    self.assertTrue(human_row_available(store, cp, runtime_integrated=True))
    self.assertFalse(human_row_available(Store(LongitudinalTune=False), cp, runtime_integrated=True))
    self.assertFalse(human_row_available(store, NS(radarUnavailable=True, openpilotLongitudinalControl=True), runtime_integrated=True))
    # Registry/saved HumanLaneChanges=1 stays dormant without adoption marker.
    self.assertFalse(read_settings(Store(HumanLaneChanges=True, LongitudinalTune=True), cp).human)
    self.assertTrue(read_settings(adopt_human(Store(HumanLaneChanges=True, LongitudinalTune=True)), cp).human)

  def test_human_is_on_by_default_on_the_ap1_model_s_and_x(self):
    ap1 = NS(carFingerprint="TESLA_AP1_MODELS", radarUnavailable=False, openpilotLongitudinalControl=True)
    preap = NS(carFingerprint="TESLA_PREAP_MODELS", radarUnavailable=True, openpilotLongitudinalControl=True)
    ap1x = NS(carFingerprint="TESLA_AP1_MODELX", radarUnavailable=False, openpilotLongitudinalControl=False)
    fresh = Store(HumanLaneChanges=True, LongitudinalTune=True)          # registry default, no marker
    saved_off = Store(HumanLaneChanges=False, LongitudinalTune=True)
    self.assertTrue(human_lane_changes_default_on(ap1))
    self.assertTrue(read_settings(fresh, ap1).human)
    self.assertTrue(display_bool(fresh, "HumanLaneChanges", ap1))
    self.assertFalse(read_settings(saved_off, ap1).human)                 # a saved off stays off
    self.assertFalse(display_bool(saved_off, "HumanLaneChanges", ap1))
    self.assertFalse(read_settings(Store(HumanLaneChanges=True, LongitudinalTune=False), ap1).human)
    self.assertFalse(read_settings(Store(HumanLaneChanges=True, LongitudinalTune=True,
                                         DisableOpenpilotLongitudinal=True), ap1).human)
    self.assertFalse(human_lane_changes_default_on(preap))
    self.assertFalse(read_settings(fresh, preap).human)
    # AP1 Model X: on by default like the S, but only effective with its openpilot longitudinal on; a saved off stays off
    self.assertTrue(human_lane_changes_default_on(ap1x))
    self.assertFalse(read_settings(fresh, ap1x).human)
    ap1x_long = NS(carFingerprint="TESLA_AP1_MODELX", radarUnavailable=False, openpilotLongitudinalControl=True)
    self.assertTrue(read_settings(fresh, ap1x_long).human)
    self.assertFalse(read_settings(saved_off, ap1x_long).human)
    self.assertTrue(display_bool(fresh, "HumanLaneChanges", ap1x_long))
    self.assertFalse(human_row_available(fresh, preap, runtime_integrated=True))
    self.assertFalse(human_row_available(fresh, ap1x, runtime_integrated=True))
    for cp in (preap, None, NS(radarUnavailable=False, openpilotLongitudinalControl=True)):
      self.assertFalse(display_bool(fresh, "HumanLaneChanges", cp))       # every other car: off until the row changes
    self.assertFalse(read_settings(fresh).human)                          # no CarParams (desire_helper's reader)

  def test_turn_desires_default_parent_and_ui_integration_gate(self):
    self.assertFalse(read_settings(Store()).turn_desires)
    self.assertFalse(read_settings(Store(TurnDesires=True, LateralTune=True)).turn_desires)  # dormant
    self.assertTrue(read_settings(adopt_turn(Store(TurnDesires=True, LateralTune=True))).turn_desires)
    self.assertFalse(read_settings(adopt_turn(Store(TurnDesires=True, LateralTune=False))).turn_desires)
    self.assertFalse(turn_desire_row_available(Store()))
    self.assertTrue(turn_desire_row_available(Store(), runtime_integrated=True))
    self.assertFalse(turn_desire_row_available(Store(LateralTune=False), runtime_integrated=True))

  def test_ui_only_after_integration_and_authentic_nesting(self):
    self.assertEqual(visible_rows(Store()), ())
    rows = visible_rows(Store(), runtime_integrated=True)
    self.assertNotIn('LaneChangeTime', [r[0] for r in rows])
    rows = visible_rows(adopt_lane(Store(), NudgelessLaneChange=True), runtime_integrated=True)
    self.assertEqual(tuple(r[0] for r in rows), tuple(r[0] for r in ROWS))
    self.assertIn('Gas / Brake', HUMAN_PATH)
    self.assertEqual(numeric_bounds(ROWS[4], True), (0, 5, 0.1))


class AdjacentBehaviorTests(unittest.TestCase):
  def setUp(self):
    self.tracks = {1: Track(1, 30, 0), 2: Track(2, 35, 3.4), 3: Track(3, 50, 3.6), 4: Track(4, 25, -3.4)}
    self.m = model()

  def test_real_producer_selects_left_or_right_nearest(self):
    lead = get_adjacent_lead(self.tracks, self.m, True, {1})
    self.assertEqual(lead['radarTrackId'], 2)
    self.assertIs(human_lane_change_track(self.tracks, self.m, {1}, enabled=True, valid=True), self.tracks[2])
    self.m.meta.laneChangeDirection = LCD.right
    self.assertIs(human_lane_change_track(self.tracks, self.m, {1}, enabled=True, valid=True), self.tracks[4])

  def test_negative_consumer_gates(self):
    for enabled, valid, state, direction in (
      (False, True, LCS.laneChangeStarting, LCD.left),
      (True, False, LCS.laneChangeStarting, LCD.left),
      (True, True, LCS.preLaneChange, LCD.left),
      (True, True, LCS.off, LCD.left),
      (True, True, LCS.laneChangeStarting, LCD.none),
    ):
      self.m.meta = NS(laneChangeState=state, laneChangeDirection=direction)
      self.assertIsNone(human_lane_change_track(self.tracks, self.m, {1}, enabled=enabled, valid=valid))

  def test_absent_behind_stationary_nan_and_no_fabrication(self):
    for track in (Track(2, -2, 3.4), Track(2, 30, 3.4, 0), Track(2, 30, 3.4, math.nan)):
      self.assertIsNone(human_lane_change_track({2: track}, self.m, enabled=True, valid=True))
    self.assertIsNone(human_lane_change_track({}, self.m, enabled=True, valid=True))
    self.assertIsNone(human_lane_change_track(self.tracks, model(laneLines=[]), enabled=True, valid=True))
    self.assertIsNone(human_lane_change_track(self.tracks, self.m, {2, 3}, enabled=True, valid=True))


@unittest.skipUnless(OVERLAY, 'consumer replay needs a source tree root (PHASE3_CORE_OVERLAY or this tree)')
class ConsumerReplayTests(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    path = Path(OVERLAY) / 'openpilot/selfdrive/controls/lib/desire_helper.py'
    spec = importlib.util.spec_from_file_location('phase3_proposed_desire', path)
    cls.desire = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cls.desire)
    stock_path = os.getenv('STOCK_DESIRE_HELPER')
    if stock_path:
      stock_source = Path(stock_path).read_text()
    else:
      stock_source = subprocess.check_output(
        ['git', '-C', str(ROOT), 'show', 'HEAD:openpilot/selfdrive/controls/lib/desire_helper.py'], text=True
      )
    cls.stock = NS()
    exec(compile(stock_source, 'committed-stock-desire', 'exec'), vars(cls.stock))
    # Load the real source bodies without importing the AGNOS-only msgq/Kalman binaries.
    tree = ast.parse((Path(OVERLAY) / 'openpilot/selfdrive/controls/radard.py').read_text())
    names = {'laplacian_pdf', 'match_vision_to_track', 'get_RadarState_from_vision', 'get_lead'}
    tree.body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names) or (isinstance(n, ast.ClassDef) and n.name == 'RadarD')]
    cls.radar = {
      'math': math,
      'np': np,
      'RADAR_TO_CAMERA': 1.52,
      'capnp': NS(_DynamicStructReader=object),
      'Track': Track,
      'Any': object,
      'valid_vision_lead': valid_vision_lead,
      'human_lane_change_track': human_lane_change_track,
      'log': log,
      'messaging': NS(SubMaster=object, PubMaster=object),
      'car': NS(RadarData=object),
    }
    exec(compile(tree, 'proposed-radard-functions', 'exec'), cls.radar)
    from openpilot.selfdrive.controls.lib.arbitration_record import LeadRecord
    cls.radar['LeadRecord'] = LeadRecord

  def helper(self, cfg):
    dh = self.desire.DesireHelper()
    dh.lane_change_settings = NS(read=lambda: cfg)
    return dh

  def test_real_desire_helper_delay_default_off_and_blindspot(self):
    dh = self.helper(LaneChangeSettings())
    for _ in range(100):
      dh.update(car(), True, 0.1, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.preLaneChange)
    dh = self.helper(LaneChangeSettings(nudgeless=True, delay=0.2))
    for _ in range(4):
      dh.update(car(), True, 0.1, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.preLaneChange)
    dh.update(car(), True, 0.1, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.laneChangeStarting)
    self.assertEqual(dh.desire, log.Desire.laneChangeLeft)
    for cs in (car(leftBlindspot=True), car(steeringPressed=True, steeringTorque=-1)):
      dh = self.helper(LaneChangeSettings(nudgeless=True, delay=0))
      for _ in range(30):
        dh.update(cs, True, 0.1, model(), True)
      self.assertEqual(dh.lane_change_state, LCS.preLaneChange)

  def test_manual_path_stock_parity_deterministic_trace(self):
    stock = self.stock.DesireHelper()
    new = self.helper(LaneChangeSettings(one_per_signal=False))
    trace = [(car(leftBlinker=False), True, 0.1)] * 5 + [(car(), True, 0.1)] * 5 + [(car(steeringPressed=True, steeringTorque=1), True, 0.1)] * 5
    trace += (
      [(car(), True, 0)] * 40 + [(car(), False, 0)] * 5 + [(car(leftBlinker=False), False, 0)] * 2 +
      [(car(leftBlinker=False, rightBlinker=True, steeringPressed=True, steeringTorque=-1), True, 0.1)] * 20
    )
    for cs, active, prob in trace:
      stock.update(cs, active, prob)
      new.update(cs, active, prob, model(), True)
      self.assertEqual((new.lane_change_state, new.lane_change_direction, new.desire), (stock.lane_change_state, stock.lane_change_direction, stock.desire))

  def test_blinker_already_on_at_engage_is_not_a_lane_change_request(self):
    # Turn exit: right blinker on while disengaged, engage above the 20 mph floor with torque toward the blinker.
    exit_turn = car(vEgo=21 * 0.44704, leftBlinker=False, rightBlinker=True, steeringPressed=True, steeringTorque=-1.3)
    for cfg in (LaneChangeSettings(), LaneChangeSettings(nudgeless=True, delay=0)):
      dh = self.helper(cfg)
      for _ in range(20):
        dh.update(exit_turn, False, 0.0, model(), True)
      for _ in range(40):
        dh.update(exit_turn, True, 0.0, model(), True)
        self.assertEqual(dh.lane_change_state, LCS.off)
        self.assertEqual(dh.desire, log.Desire.none)
    # A blinker held across a brief lateral drop does not restart a lane change when lateral returns.
    dh = self.helper(LaneChangeSettings())
    held = car(steeringPressed=True, steeringTorque=1)
    dh.update(car(leftBlinker=False), True, 0.0, model(), True)
    for _ in range(2):
      dh.update(held, True, 0.5, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.laneChangeStarting)
    for _ in range(3):
      dh.update(held, False, 0.5, model(), True)
    for _ in range(20):
      dh.update(held, True, 0.0, model(), True)
      self.assertEqual(dh.lane_change_state, LCS.off)

  def test_engaged_blinker_then_nudge_still_changes_lanes(self):
    dh = self.helper(LaneChangeSettings())
    for _ in range(5):
      dh.update(car(leftBlinker=False), True, 0.0, model(), True)
    dh.update(car(), True, 0.0, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.preLaneChange)
    self.assertEqual(dh.lane_change_direction, LCD.left)
    dh.update(car(steeringPressed=True, steeringTorque=1), True, 0.5, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.laneChangeStarting)
    self.assertEqual(dh.desire, log.Desire.laneChangeLeft)

  def test_blinker_cycled_after_engage_requests_lane_change(self):
    dh = self.helper(LaneChangeSettings())
    held = car(leftBlinker=False, rightBlinker=True)
    for active in (False, True, True):
      dh.update(held, active, 0.0, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.off)
    dh.update(car(leftBlinker=False), True, 0.0, model(), True)
    dh.update(held, True, 0.0, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.preLaneChange)
    self.assertEqual(dh.lane_change_direction, LCD.right)
    dh.update(car(leftBlinker=False, rightBlinker=True, steeringPressed=True, steeringTorque=-1), True, 0.5, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.laneChangeStarting)
    self.assertEqual(dh.desire, log.Desire.laneChangeRight)

  def test_real_desire_timeout_and_nan_model_negative(self):
    dh = self.helper(LaneChangeSettings(nudgeless=True, delay=0))
    for _ in range(20):
      dh.update(car(), True, math.nan, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.preLaneChange)
    dh.lane_change_state = LCS.laneChangeStarting
    dh.lane_change_timer = 11.0
    dh.update(car(), True, 0.1, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.off)

  def test_actual_turn_desires_consumer_and_negative_safety_matrix(self):
    cfg = LaneChangeSettings(turn_desires=True)
    for left, expected in ((True, log.Desire.turnLeft), (False, log.Desire.turnRight)):
      dh = self.helper(cfg)
      dh.update(car(vEgo=5.0, leftBlinker=left, rightBlinker=not left), True, 0.1, model(), True)
      self.assertEqual(dh.desire, expected)
    for cs, active in (
      (car(vEgo=0.0), True),
      (car(vEgo=5.0, standstill=True), True),
      (car(vEgo=5.0, rightBlinker=True), True),
      (car(vEgo=25.0), True),
      (car(vEgo=5.0), False),
      (car(vEgo=math.nan), True),
    ):
      dh = self.helper(cfg)
      dh.update(cs, active, 0.1, model(), True)
      self.assertEqual(dh.desire, log.Desire.none)
    dh = self.helper(LaneChangeSettings())
    dh.update(car(vEgo=5.0), True, 0.1, model(), True)
    self.assertEqual(dh.desire, log.Desire.none)

  def test_real_desire_one_per_signal_and_disable(self):
    dh = self.helper(LaneChangeSettings(nudgeless=True, delay=0, one_per_signal=True))
    for _ in range(50):
      dh.update(car(), True, 0, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.off)
    for _ in range(5):
      dh.update(car(leftBlinker=False), True, 0, model(), True)
    for _ in range(2):
      dh.update(car(), True, 0, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.laneChangeStarting)
    dh.lane_change_settings = NS(read=lambda: LaneChangeSettings(enabled=False))
    dh.update(car(), True, 0.1, model(), True)
    self.assertEqual(dh.lane_change_state, LCS.off)

  def lead(self, prob=0.9):
    return NS(prob=prob, x=[31.52], y=[0.0], v=[20.0], a=[0.0], xStd=[1.0], yStd=[1.0], vStd=[1.0])

  def test_actual_adjacent_producer_to_real_get_lead_consumer(self):
    tracks = {1: Track(1, 30, 0), 2: Track(2, 35, 3.4)}
    preferred = human_lane_change_track(tracks, model(), {1}, enabled=True, valid=True)
    get = self.radar['get_lead']
    baseline = get(20, True, tracks, self.lead(), 20, 0.9)
    active = get(20, True, tracks, self.lead(), 20, 0.9, preferred_track=preferred)
    self.assertEqual(baseline['radarTrackId'], 1)
    self.assertEqual(active['radarTrackId'], 2)
    self.assertTrue(active['present'])

  def test_invalid_vision_no_takeover_and_low_speed_override_preserved(self):
    tracks = {1: Track(1, 30, 0), 2: Track(2, 35, 3.4)}
    get = self.radar['get_lead']
    for prob in (0.0, 0.5, math.nan):
      # Filtering may retain .9: raw lead probability must still forbid new takeover.
      out = get(20, True, tracks, self.lead(prob), 20, 0.9, preferred_track=tracks[2])
      self.assertNotEqual(out.get('radarTrackId'), 2)
    out = get(20, True, tracks, self.lead(), 20, 0, preferred_track=tracks[2])
    self.assertFalse(out['present'])
    out = get(20, False, tracks, self.lead(), 20, 0.9, preferred_track=tracks[2])
    self.assertFalse(out['present'])
    tracks[1].dRel = 10.0
    out = get(0, True, tracks, self.lead(), 20, 0.9, preferred_track=tracks[2])
    self.assertEqual(out['radarTrackId'], 1)

  def test_real_radard_update_producer_consumer_and_ap1_filter_order(self):
    class SM(dict):
      seen = {'modelV2': True}
      recv_frame = {'carState': 1}
      logMonoTime = {'modelV2': 12345}
      valid = True

      def all_checks(self):
        return self.valid

    m = model()
    m.velocity = NS(x=[20.0])
    m.leadsV3 = [self.lead(), self.lead()]
    sm = SM(modelV2=m, carState=car(vEgo=20.0))
    rr = NS(
      errors=log.RadarState.new_message().radarErrors, points=[NS(trackId=1, dRel=30.0, yRel=0.0, vRel=0.0), NS(trackId=2, dRel=35.0, yRel=3.4, vRel=0.0)]
    )
    seen = []

    class AP1FilterSpy:
      def update(self, lead, *args):
        seen.append(lead.get('radarTrackId'))
        return lead

    class ProbFilter:
      x = 0.9

      def update(self, probability):
        self.x = probability

    def make(enabled):
      rd = self.radar['RadarD'].__new__(self.radar['RadarD'])
      rd.tracks = {1: Track(1, 30, 0), 2: Track(2, 35, 3.4)}
      rd.last_v_ego_frame = -1
      rd.v_ego_hist = deque([20.0], maxlen=1)
      rd.lead_prob_filters = [ProbFilter(), ProbFilter()]
      rd.stopping_runtime = None
      rd.lane_change_settings = NS(read=lambda: LaneChangeSettings(human=enabled))
      rd.ap1_lead_filters = [AP1FilterSpy(), AP1FilterSpy()]
      # __new__ skips RadarD.__init__; assign lead_threshold as __init__ does, from its own default.
      rd.lead_threshold = inspect.signature(self.radar['RadarD'].__init__).parameters['lead_threshold'].default
      rd.vision_only_gate = inspect.signature(self.radar['RadarD'].__init__).parameters['vision_only_gate'].default
      # The radar lead guards and filters added to RadarD.__init__ after this test was written: all off, as on a car without them
      # (their own tests are test_radar_lead_guards.py, test_stopped_lead_gate.py and test_preap_radar_fusion.py).
      rd.ghost_filter = rd.far_hold = rd.stuck_filter = rd.radar_priority = rd.stopped_gate = None
      rd.lead_lock, rd.lead_lock_id, rd.side_check, rd.low_speed_override = False, -1, False, True
      rd.radar_only = NS(enabled=False)
      # The lead selection record RadarD.__init__ creates (arbitration_record.LeadRecord); update() records into it.
      rd.lead_record = self.radar['LeadRecord']()
      return rd

    rd = make(False)
    rd.update(sm, rr)
    self.assertEqual(rd.radar_state.leadOne.radarTrackId, 1)
    rd = make(True)
    rd.update(sm, rr)
    self.assertEqual(rd.radar_state.leadOne.radarTrackId, 2)
    self.assertEqual(seen[-2:], [2, 1])  # leadOne=preferred adjacent; leadTwo keeps in-lane
    self.assertTrue(rd.radar_state.leadOne.present)
    for valid, fault in ((False, False), (True, True)):
      sm.valid = valid
      rr.errors.radarFault = fault
      rd = make(True)
      rd.update(sm, rr)
      self.assertEqual(rd.radar_state.leadOne.radarTrackId, 1)

  def test_patch_order_keeps_ap1_filter_after_consumer(self):
    src = (Path(OVERLAY) / 'openpilot/selfdrive/controls/radard.py').read_text()
    self.assertLess(src.index('preferred = human_lane_change_track('), src.index('if self.ap1_lead_filters is not None:'))
    self.assertIn('valid=self.ready and self.radar_state_valid and not any(rr.errors.to_dict().values())', src)
    for path in ('openpilot/selfdrive/controls/radard.py', 'openpilot/selfdrive/controls/lib/desire_helper.py', 'openpilot/selfdrive/modeld/modeld.py'):
      compile((Path(OVERLAY) / path).read_text(), path, 'exec')



class AdoptionDormancyTests(unittest.TestCase):
  """Bench snapshot Nudgeless=1 / HumanLaneChanges=1 must not activate without markers."""

  def test_bench_saved_prefs_dormant_until_configure(self):
    # Matches Nov7 bench: NudgelessLaneChange=1, HumanLaneChanges=1, LongitudinalTune=1, OneLaneChange=1
    store = Store(
      NudgelessLaneChange=True, HumanLaneChanges=True, LongitudinalTune=True,
      OneLaneChange=True, LaneChanges=True, TurnDesires=False, MinimumLaneChangeSpeed=20,
    )
    cp = NS(radarUnavailable=False, openpilotLongitudinalControl=True)
    before = dict(store.values)
    cfg = read_settings(store, cp)
    self.assertFalse(cfg.nudgeless)
    self.assertFalse(cfg.human)
    self.assertFalse(cfg.one_per_signal)  # stock-equivalent until adopted
    self.assertFalse(cfg.turn_desires)
    self.assertEqual(store.values, before)  # read never rewrites
    self.assertFalse(display_bool(store, "NudgelessLaneChange"))
    self.assertFalse(display_bool(store, "HumanLaneChanges"))

    configure(store, "NudgelessLaneChange", True)
    self.assertTrue(lane_change_adopted(store))
    self.assertTrue(store.get_bool(LANE_CHANGE_ACK, False))
    self.assertTrue(read_settings(store, cp).nudgeless)
    # Human still dormant until its own marker
    self.assertFalse(read_settings(store, cp).human)
    configure(store, "HumanLaneChanges", True)
    self.assertTrue(human_lane_changes_adopted(store))
    self.assertTrue(read_settings(store, cp).human)

  def test_configure_does_not_rewrite_unrelated_saved_values(self):
    store = Store(NudgelessLaneChange=True, LaneChangeTime=2.5, HumanLaneChanges=True)
    configure(store, "LaneChangeTime", "1.5")
    self.assertEqual(store.raw("NudgelessLaneChange"), "1")
    self.assertEqual(store.raw("HumanLaneChanges"), "1")
    self.assertEqual(store.raw("LaneChangeTime"), "1.5")
    self.assertTrue(store.get_bool(LANE_CHANGE_ACK, False))
    self.assertFalse(store.get_bool(HUMAN_LANE_CHANGES_ACK, False))


class BsmFailClosedTests(unittest.TestCase):
  def test_ap1_blindspot_sna_and_stale_are_occupied(self):
    bsm = Ap1Blindspot(hold_s=1.0, stale_s=0.5)
    # Startup: stale => OCCUPIED
    self.assertTrue(bsm.left)
    self.assertTrue(bsm.right)
    # Checksum-OK NO_WARNING clears
    clear = { "DAS_blindSpotRearLeft": BSM_CLEAR, "DAS_blindSpotRearRight": BSM_CLEAR, "DAS_statusChecksum": 0 }
    # Bypass checksum by stubbing checksum_ok
    import opendbc.car.tesla_ap1.blindspot as mod
    orig = mod.checksum_ok
    mod.checksum_ok = lambda f: True
    try:
      left, right = bsm.update([{"DAS_blindSpotRearLeft": BSM_CLEAR, "DAS_blindSpotRearRight": BSM_CLEAR}], 0.05)
      self.assertFalse(left)
      self.assertFalse(right)
      # SNA => OCCUPIED
      left, right = bsm.update([{"DAS_blindSpotRearLeft": BSM_SNA, "DAS_blindSpotRearRight": BSM_CLEAR}], 0.05)
      self.assertTrue(left)
      self.assertFalse(right)
      # Clear again then go stale
      bsm.update([{"DAS_blindSpotRearLeft": BSM_CLEAR, "DAS_blindSpotRearRight": BSM_CLEAR}], 0.05)
      self.assertFalse(bsm.left)
      left, right = bsm.update([], 0.6)  # age past stale_s without frames
      self.assertTrue(left)
      self.assertTrue(right)
    finally:
      mod.checksum_ok = orig

  def test_policy_blocks_when_bsm_occupied_or_invalid_attr(self):
    cfg = LaneChangeSettings(nudgeless=True, delay=0)
    p = LaneChangePolicy()
    p.observe(car(), True, False, cfg, model(), True)
    self.assertTrue(p.observe(car(), True, True, cfg, model(), True))
    # Explicit valid=False => occupied even if Blindspot flag False
    cs = car(leftBlindspot=False, leftBlindspotValid=False)
    p = LaneChangePolicy()
    p.observe(cs, True, False, cfg, model(), True)
    self.assertFalse(p.observe(cs, True, True, cfg, model(), True))
    self.assertTrue(bsm_side_occupied(cs, left=True))

  def test_bsm_waiting_holds_off_automatic_lane_change_only(self):
    from openpilot.selfdrive.controls.lib.phase3_lanechange import bsm_waiting
    cfg = LaneChangeSettings(nudgeless=True, delay=0)
    waiting = car(bogpilot=NS(bsmWaiting=True))
    p = LaneChangePolicy()
    p.observe(waiting, True, False, cfg, model(), True)
    self.assertFalse(p.observe(waiting, True, True, cfg, model(), True))   # no automatic lane change while unknown
    self.assertTrue(bsm_waiting(waiting))
    self.assertFalse(bsm_side_occupied(waiting, left=True))                # manual nudge path: as a car without BSM
    up = car(bogpilot=NS(bsmWaiting=False))
    p = LaneChangePolicy()
    p.observe(up, True, False, cfg, model(), True)
    self.assertTrue(p.observe(up, True, True, cfg, model(), True))
    self.assertFalse(bsm_waiting(car()))                                   # no bogpilot struct: not waiting


class HumanLeadOneGateTests(unittest.TestCase):
  def test_human_track_none_without_adoption_even_if_saved_on(self):
    tracks = {1: Track(1, 30, 0), 2: Track(2, 35, 3.4)}
    m = model()
    m.meta = NS(laneChangeState=__import__('openpilot.cereal', fromlist=['log']).log.LaneChangeState.laneChangeStarting,
                laneChangeDirection=__import__('openpilot.cereal', fromlist=['log']).log.LaneChangeDirection.left)
    store = Store(HumanLaneChanges=True, LongitudinalTune=True)
    cp = NS(radarUnavailable=False, openpilotLongitudinalControl=True)
    self.assertFalse(read_settings(store, cp).human)
    self.assertIsNone(human_lane_change_track(tracks, m, enabled=read_settings(store, cp).human, valid=True))

  def test_human_enabled_only_after_human_ack(self):
    store = adopt_human(Store(HumanLaneChanges=True, LongitudinalTune=True))
    cp = NS(radarUnavailable=False, openpilotLongitudinalControl=True)
    self.assertTrue(read_settings(store, cp).human)
    # lead substitution still requires enabled+valid at the call site
    self.assertIsNone(human_lane_change_track({}, model(), enabled=False, valid=True))
    self.assertIsNone(human_lane_change_track({}, model(), enabled=True, valid=False))


if __name__ == '__main__':
  unittest.main(verbosity=2)
