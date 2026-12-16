from openpilot.common.bogpilot_training_migration import KEY, carry_training_over
from openpilot.common.version import training_version


class P:
  def __init__(self, **vals):
    self.vals = dict(vals)

  def get(self, key):
    return self.vals.get(key)

  def put(self, key, value, block=False):
    self.vals[key] = value


def test_pre_1_0_training_is_carried_over_once():
  p = P(**{KEY: "0.2.0"})
  assert carry_training_over(p) == "carried" and p.vals[KEY] == training_version
  assert carry_training_over(p) == "unchanged" and p.vals[KEY] == training_version


def test_bytes_value_is_read():
  p = P(**{KEY: b"0.2.0"})
  assert carry_training_over(p) == "carried" and p.vals[KEY] == training_version


def test_never_trained_or_other_versions_still_see_the_guide():
  for vals in ({}, {KEY: "0"}, {KEY: "0.1.0"}, {KEY: "junk"}):
    p = P(**vals)
    assert carry_training_over(p) == "unchanged" and p.vals == vals
