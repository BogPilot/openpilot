"""The real-segment replay loader (golden_real_replay.py): config, log reading, open-loop replay, and the local-only real goldens.

No drive data is in the repository. The loader tests build a small rlog from a synthetic closed-loop run (messages captured as the
planner saw them, written as cereal events) and check that replaying that log gives the closed loop's plan bit for bit. The tests on
real segments run only when $CTRL_REAL_SEGMENTS names a config file; their goldens live in the git-ignored
tests/fixtures/golden_replay_real/ and are compared when present.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from openpilot.selfdrive.controls.tests import golden_real_replay as R
from openpilot.selfdrive.controls.tests import golden_replay_harness as H

SERVICES = ("modelV2", "carState", "controlsState", "selfdriveState", "carControl", "vehicleParameters", "radarState", "radarTracks")


def synthetic_rlog(scenario):
  """(rlog bytes, closed-loop record) for a scenario: every planner input as a cereal event, then the plan the planner made."""
  from openpilot.cereal import log
  events, tick_msgs = [], []

  def observer(tick, planner, rd, sm, lp):
    tick_msgs.append(({s: sm.msgs[s] for s in SERVICES}, int(round((H.T0 + tick * 0.05) * 1e9)), lp.to_dict()))

  rec = H.run_scenario(scenario, observer=observer)
  for msgs, mono, plan in tick_msgs:
    for i, s in enumerate(s for s in SERVICES if s != "modelV2"):
      events.append(log.Event.new_message(logMonoTime=mono - 1000 + i, **{s: msgs[s].to_dict()}))
    events.append(log.Event.new_message(logMonoTime=mono, modelV2=msgs["modelV2"].to_dict()))
    events.append(log.Event.new_message(logMonoTime=mono + 1, longitudinalPlan=plan))
  return b"".join(e.to_bytes() for e in events), rec


@pytest.fixture(scope="module")
def rlog_s(tmp_path_factory):
  data, rec = synthetic_rlog(H.SCENARIOS["lead_brake_minus3"])
  path = tmp_path_factory.mktemp("rlog") / "rlog"
  path.write_bytes(data)
  return path, rec


def test_config_is_validated_and_relative_paths_resolve(tmp_path):
  cfg = tmp_path / "cfg" / "segments.json"
  cfg.parent.mkdir()
  cfg.write_text(json.dumps({"segments": [
    {"name": "a-1", "path": "logs/a.rlog.zst", "car": "S", "params": {"ForceStops": "1"}},
    {"name": "b", "path": "/abs/b.rlog", "car": "PREAP", "files": {"PedalDetected": "1"}}]}))
  a, b = R.load_config(cfg)
  assert a.path == cfg.parent / "logs" / "a.rlog.zst" and a.params == (("ForceStops", "1"),) and a.car == "S"
  assert b.path == Path("/abs/b.rlog") and b.files == (("PedalDetected", "1"),)
  for bad in ('{"segments": []}', '[]', '{"segments": [{"name": "x", "path": "p", "car": "Z"}]}',
              '{"segments": [{"name": "../x", "path": "p", "car": "S"}]}', '{"segments": [{"name": "x", "car": "S"}]}',
              '{"segments": [{"name": "x", "path": "p", "car": "S", "extra": 1}]}',
              '{"segments": [{"name": "x", "path": "p", "car": "S"}, {"name": "x", "path": "q", "car": "X"}]}',
              '{"segments": [{"name": "x", "path": "p", "car": "S", "params": {"k": 1}}]}', "not json"):
    cfg.write_text(bad)
    with pytest.raises(R.ConfigError):
      R.load_config(cfg)
  with pytest.raises(R.ConfigError):
    R.load_config(tmp_path / "missing.json")


def test_real_goldens_are_git_ignored_and_nothing_real_is_tracked():
  ignore = (R.REAL_DIR / ".gitignore").read_text().split()
  assert ignore == ["*", "!.gitignore"]
  git = shutil.which("git")
  top = subprocess.run([git, "rev-parse", "--show-toplevel"], cwd=R.REAL_DIR, capture_output=True, text=True) if git else None
  if top is None or top.returncode != 0:
    pytest.skip("not a git checkout")
  probe = R.REAL_DIR / "real_x.json.xz"
  assert subprocess.run([git, "check-ignore", "-q", str(probe)], cwd=R.REAL_DIR).returncode == 0
  tracked = subprocess.run([git, "ls-files", "--", str(R.REAL_DIR)], cwd=top.stdout.strip(), capture_output=True, text=True).stdout.split()
  assert [Path(t).name for t in tracked] in ([], [".gitignore"]), tracked


@pytest.mark.parametrize("suffix", ["", ".bz2", ".zst"])
def test_logs_read_plain_bz2_and_zst(rlog_s, tmp_path, suffix):
  import bz2
  path, _ = rlog_s
  raw = path.read_bytes()
  out = tmp_path / f"rlog{suffix}"
  if suffix == ".bz2":
    out.write_bytes(bz2.compress(raw))
  elif suffix == ".zst":
    if shutil.which("zstd") is None:
      pytest.skip("no zstd command to build the .zst test log")
    out.write_bytes(subprocess.run(["zstd", "-c"], input=raw, capture_output=True, check=True).stdout)
  else:
    out.write_bytes(raw)
  events = R.read_events(out)
  by = {s: sum(e[0] == s for e in events) for s in (*SERVICES, "longitudinalPlan")}
  assert len(set(by.values())) == 1 and by["modelV2"] == 360, by
  assert [e[1] for e in events] == sorted(e[1] for e in events)


def test_replay_of_a_logged_closed_loop_equals_the_closed_loop(rlog_s):
  path, rec = rlog_s
  out = R.replay(R.RealSegment("lead_brake", path, "S"))
  assert out["ticks"] == rec["ticks"] and out["meta"] == {"defaulted": [], "radar_tracks": True, "logged_plan": True}
  assert out["plan"] == rec["plan"] and out["bp"] == rec["bp"]
  assert out["radar_replay"] == rec["radar"], "radard on the logged radar tracks reproduces the logged leads"
  assert out["logged"]["aTarget"] == rec["plan"]["aTarget"]


def test_replay_is_deterministic(rlog_s):
  path, _ = rlog_s
  seg = R.RealSegment("lead_brake", path, "S")
  assert H.digest(R.replay(seg)) == H.digest(R.replay(seg))


def test_a_log_missing_services_replays_with_defaults(rlog_s, tmp_path):
  from openpilot.cereal import log
  path, _ = rlog_s
  keep = {"modelV2", "carState"}
  data = b"".join(ev.as_builder().to_bytes() for ev in log.Event.read_multiple_bytes(path.read_bytes()) if ev.which() in keep)
  cut = tmp_path / "cut.rlog"
  cut.write_bytes(data)
  out = R.replay(R.RealSegment("cut", cut, "X"))
  assert out["ticks"] == 360
  assert out["meta"]["defaulted"] == ["carControl", "controlsState", "radarState", "selfdriveState", "vehicleParameters"]
  assert not out["meta"]["radar_tracks"] and not out["meta"]["logged_plan"] and not out["radar_replay"]


def test_a_log_without_model_messages_is_refused(tmp_path):
  path = tmp_path / "empty.rlog"
  path.write_bytes(b"")
  with pytest.raises(R.ConfigError):
    R.replay(R.RealSegment("empty", path, "S"))


def _real_segments():
  cfg = os.environ.get(R.CONFIG_ENV)
  return R.load_config(cfg) if cfg else []


@pytest.mark.skipif(not os.environ.get(R.CONFIG_ENV), reason=f"set ${R.CONFIG_ENV} to a real segment config to replay real drives")
@pytest.mark.parametrize("seg", _real_segments(), ids=lambda s: s.name)
def test_real_segment_replay_matches_its_local_golden(seg):
  out = R.replay(seg)
  assert out["ticks"] > 0
  assert H.digest(R.replay(seg)) == H.digest(out), "two replays of the same segment differ"
  if not R.real_golden_path(seg.name).exists():
    pytest.skip(f"no real golden for {seg.name} yet: python -m openpilot.selfdrive.controls.tests.golden_real_replay --update")
  diffs = H.diff_channels(R.load_real_golden(seg.name), out, R.CHANNELS)
  assert not diffs, "\n".join(diffs[:40])
