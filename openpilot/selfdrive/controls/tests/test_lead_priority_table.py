"""Step 7 (Phase B): stage 4, lead selection, split into one RadarD method per layer (re-applied on the Dec 13 base with
the far lead hold, stopped lead gate, ghost filter and lead lock that landed after Dec 9).

The radard golden replay is the bit-exact proof. These tests pin the order: RadarD.LEAD_PRIORITY must match the step 1
record's LEAD_SELECTION, _select_leads must call the layer methods in that order, each layer method may record only its own
layer, and the two layers that stay in update() (stuck_filter before, stopped_offset after) must stay on their side.
The file is read as text (ast), so the test needs no radard runtime.
"""
import ast
from pathlib import Path

from openpilot.selfdrive.controls.lib import radar_priority
from openpilot.selfdrive.controls.lib.arbitration_record import LEAD_SELECTION

RADARD = Path(__file__).resolve().parents[1] / "radard.py"
# _select_leads call order. The ghost filter and the lead lock are inputs to the stock layer (they choose which tracks it may
# pick / which locked track it keeps) and the lock-follow step only remembers the lead for the next tick: none of them
# replaces leadOne, so none records a layer.
LAYER_METHODS = {
  "_lead_ghost_filter": set(),
  "_lead_lock_track": set(),
  "_lead_stock": {"stock"},
  "_lead_human_lane_change": {"human_lane_change"},
  "_lead_lock_follow": set(),
  "_lead_radar_only": {"radar_only"},
  "_lead_glitch_filter": {"glitch_filter"},
  "_lead_far_hold": {"far_hold"},
  "_lead_radar_priority": {"radar_priority", "vision_restore"},
  "_lead_stopped_gate": {"stopped_gate"},
}


def _radard_class():
  tree = ast.parse(RADARD.read_text())
  return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RadarD")


def _methods(cls):
  return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}


def _lead_priority(cls):
  for n in cls.body:
    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LEAD_PRIORITY" for t in n.targets):
      return ast.literal_eval(n.value)
  raise AssertionError("RadarD.LEAD_PRIORITY not found")


def _self_calls(fn):
  out = []
  for n in ast.walk(fn):
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "self":
      out.append((n.lineno, n.col_offset, n.func.attr))
  return [name for _, _, name in sorted(out)]


def _recorded_layers(fn):
  names = []
  for n in ast.walk(fn):
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "layer" and n.args and
        isinstance(n.args[0], ast.Constant)):
      names.append(n.args[0].value)
  return names


def test_table_matches_the_record():
  table = _lead_priority(_radard_class())
  assert table[0] == "stuck_filter"
  assert table[1:] == LEAD_SELECTION


def test_select_leads_calls_the_layers_in_table_order():
  m = _methods(_radard_class())
  assert _self_calls(m["_select_leads"]) == list(LAYER_METHODS)
  order = [layer for meth in LAYER_METHODS for layer in sorted(LAYER_METHODS[meth], key=LEAD_SELECTION.index)]
  assert order == list(LEAD_SELECTION[:-1])


def test_each_layer_method_records_only_its_own_layers():
  m = _methods(_radard_class())
  for meth, layers in LAYER_METHODS.items():
    assert set(_recorded_layers(m[meth])) == layers, meth
  assert _recorded_layers(m["_select_leads"]) == []
  assert _recorded_layers(m["update"]) == []


def test_update_keeps_stuck_filter_before_and_stopped_offset_after():
  src = ast.get_source_segment(RADARD.read_text(), _methods(_radard_class())["update"])
  i_stuck = src.index("self.stuck_filter.update(")
  i_begin = src.index("self.lead_record.begin()")
  i_select = src.index("self._select_leads(")
  i_offset = src.index("self.stopping_runtime.adjust_radar_state(")
  i_end = src.index("self.lead_record.end(")
  assert i_stuck < i_begin < i_select < i_offset < i_end
  assert src.count("self._select_leads(") == 1


def test_radar_priority_cap_is_unchanged():
  # Phase B review note (N5), not a fix: the cap holds -1.5 m/s^2 where the plan asked up to -1.92 m/s^2 in the
  # second-car-ahead replays (13 ticks each on Model S and Model X). Any change is a Phase C step with its own approval.
  assert radar_priority.RP_DECEL_CAP == 1.5
  assert radar_priority.RP_MODEL_PROB == 0.001
