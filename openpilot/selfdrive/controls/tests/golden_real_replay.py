"""Real-segment replay: the golden replay for drives recorded on a car. A loader only - no drive data is in the repository.

A JSON config names the segments (paths to rlog files on the machine that runs the replay); this module reads each one, replays the
planner (and radard, when the log holds radar tracks) open loop on the logged messages and records the same channels as the
synthetic harness. The recorded numbers (the "real goldens") are written to tests/fixtures/golden_replay_real/, a directory that is
git-ignored (its .gitignore ignores everything but itself), so they stay local to the machine that made them.

Config (JSON; $CTRL_REAL_SEGMENTS, or --config):
  {"segments": [{"name": "highway_a", "path": "segments/highway_a/rlog.zst", "car": "S",
                 "params": {"ForceStops": "1"}, "files": {"TeslaPreApAutoSpeed": "1"}}]}
  name    file name stem of the real golden (letters, digits, _ and - only)
  path    an rlog (.zst, .bz2 or plain); a relative path is relative to the config file
  car     "S" (AP1 Model S), "X" (AP1 Model X) or "PREAP" (Pre-AP Model S)
  params  optional BogPilot params for the run, files optional BogPilot setting files (as the harness scenarios' params / files)

Replay: every modelV2 message is one 20 Hz tick. Before a tick the newest earlier message of each other service is taken (carState,
controlsState, carControl, selfdriveState, vehicleParameters, radarState, radarTracks); a service missing from the log is replaced
by an all-default message and listed under "defaulted" in the result (so a log cut down to a few services still replays, with the
defaults it implies). The planner gets the logged radarState (as the planner golden test pins the synthetic one); with radarTracks
in the log radard also runs on them and its leads are recorded under "radar_replay". The clock the stack reads is the log's own
monotonic time. The logged longitudinalPlan, if present, is recorded under "logged" for comparison only: a replay is not expected
to equal what the car did (different build, different state), it is expected to equal the previous replay of the same build.

  python -m openpilot.selfdrive.controls.tests.golden_real_replay --config cfg.json            # replay, compare with the real goldens
  python -m openpilot.selfdrive.controls.tests.golden_real_replay --config cfg.json --update    # record the real goldens
"""
from __future__ import annotations

import argparse
import bz2
import json
import lzma
import math
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from openpilot.selfdrive.controls.tests import golden_replay_harness as H

CONFIG_ENV = "CTRL_REAL_SEGMENTS"
REAL_DIR = H.FIXTURE_DIR.parent / "golden_replay_real"
SCHEMA = 1
NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
CHANNELS = ("plan", "bp", "radar_replay")
# services the planner / radard read, and the Event field each is logged under
PLANNER_SERVICES = ("carState", "controlsState", "carControl", "selfdriveState", "vehicleParameters", "radarState")
RADARD_SERVICES = ("radarTracks",)


class ConfigError(ValueError):
  pass


@dataclass(frozen=True)
class RealSegment:
  name: str
  path: Path
  car: str
  params: tuple = ()
  files: tuple = ()


def load_config(path) -> list[RealSegment]:
  path = Path(path)
  try:
    raw = json.loads(path.read_text())
  except (OSError, ValueError) as e:
    raise ConfigError(f"cannot read the real segment config {path}: {e}") from e
  segs = raw.get("segments") if isinstance(raw, dict) else None
  if not isinstance(segs, list) or not segs:
    raise ConfigError(f"{path}: expected {{\"segments\": [...]}} with at least one segment")
  out, seen = [], set()
  for i, s in enumerate(segs):
    if not isinstance(s, dict):
      raise ConfigError(f"{path}: segment {i} is not an object")
    unknown = set(s) - {"name", "path", "car", "params", "files"}
    if unknown:
      raise ConfigError(f"{path}: segment {i} has unknown keys {sorted(unknown)}")
    name, car = s.get("name"), s.get("car")
    if not isinstance(name, str) or not NAME_RE.match(name):
      raise ConfigError(f"{path}: segment {i}: 'name' must be letters, digits, _ and - only")
    if name in seen:
      raise ConfigError(f"{path}: duplicate segment name {name!r}")
    seen.add(name)
    if car not in H.CARS:
      raise ConfigError(f"{path}: segment {name}: 'car' must be one of {sorted(H.CARS)}")
    if not isinstance(s.get("path"), str) or not s["path"]:
      raise ConfigError(f"{path}: segment {name}: 'path' is required")
    seg_path = Path(s["path"])
    seg_path = seg_path if seg_path.is_absolute() else path.parent / seg_path
    params, files = s.get("params", {}), s.get("files", {})
    for field, v in (("params", params), ("files", files)):
      if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()):
        raise ConfigError(f"{path}: segment {name}: '{field}' must map names to strings")
    out.append(RealSegment(name, seg_path, car, tuple(params.items()), tuple(files.items())))
  return out


def read_log_bytes(path) -> bytes:
  path = Path(path)
  data = path.read_bytes()
  if path.suffix == ".bz2":
    return bz2.decompress(data)
  if path.suffix == ".zst":
    try:
      import zstandard
      return zstandard.ZstdDecompressor().stream_reader(data).read()
    except ImportError:
      zstd = shutil.which("zstd")
      if zstd is None:
        raise RuntimeError("reading a .zst log needs the zstandard module or the zstd command") from None
      return subprocess.run([zstd, "-dc"], input=data, capture_output=True, check=True).stdout
  return data


def read_events(path):
  """[(service, logMonoTime ns, reader)] in log order, for the services the replay uses (and longitudinalPlan, for comparison)."""
  from openpilot.cereal import log
  want = set(PLANNER_SERVICES) | set(RADARD_SERVICES) | {"modelV2", "longitudinalPlan"}
  out = []
  for ev in log.Event.read_multiple_bytes(read_log_bytes(path)):
    which = ev.which()
    if which in want:
      out.append((which, int(ev.logMonoTime), getattr(ev, which)))
  out.sort(key=lambda e: e[1])
  return out


def _default_message(service):
  import openpilot.cereal.messaging as messaging
  return getattr(messaging.new_message(service), service)


def replay(seg: RealSegment, events=None) -> dict:
  """Open-loop replay of one segment. Returns the record (channels plan, bp, radar_replay, logged; meta)."""
  from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
  events = read_events(seg.path) if events is None else events
  if not any(e[0] == "modelV2" for e in events):
    raise ConfigError(f"{seg.name}: the log has no modelV2 messages")
  present = {e[0] for e in events}
  defaulted = sorted(s for s in PLANNER_SERVICES if s not in present)
  has_tracks = "radarTracks" in present
  first_cs = next((e[2] for e in events if e[0] == "carState"), None)
  v0 = float(first_cs.vEgo) if first_cs is not None else 0.0
  a0 = float(first_cs.aEgo) if first_cs is not None else 0.0
  sc = H.Scenario(f"real_{seg.name}", car=seg.car, params=seg.params, files=seg.files, v0=v0, a0=a0, v_set=v0, seconds=0.0, radar=has_tracks)
  rec = H.Recorder()
  rec.ch.update({"radar_replay": {}, "logged": {}})
  latest, logged = {}, {}
  with H.hermetic(sc.params, sc.files) as env:
    CP = H.car_params(sc)
    rd = H.make_radard(CP, env) if has_tracks else None
    planner = LongitudinalPlanner(CP, init_v=v0, init_a=a0)
    rd_sm = H.SM(['modelV2', 'carState', 'radarTracks'])
    pl_sm = H.SM(['carControl', 'carState', 'controlsState', 'vehicleParameters', 'radarState', 'modelV2', 'selfdriveState'])
    pm = H.FakePM()
    tick = 0
    for which, mono, msg in events:
      if which == "longitudinalPlan":
        if tick > 0:   # the plan the car made for the model tick just before it
          logged[tick - 1] = (float(msg.aTarget), bool(msg.shouldStop))
        continue
      latest[which] = msg
      if which != "modelV2":
        continue
      env.clock.t = mono * 1e-9
      msgs = {s: latest[s] if s in latest else _default_message(s) for s in (*PLANNER_SERVICES, "modelV2")}
      msgs["radarTracks"] = latest.get("radarTracks")
      if rd is not None and msgs["radarTracks"] is not None:
        rd_sm.feed(msgs, mono, tick + 1)
        rd.update(rd_sm, msgs["radarTracks"], traffic_mode=False)
        rec.add("radar_replay", {f"{side}.{k}": val for side in ("leadOne", "leadTwo")
                                 for k, val in H._lead_record(getattr(rd.radar_state, side)).items()})
      pl_sm.feed(msgs, mono, tick + 1)
      planner.update(pl_sm)
      planner.publish(pl_sm, pm)
      planner.publish_bogpilot_plan(pm)
      lp = pm.sent['longitudinalPlan'].longitudinalPlan
      rec.add("plan", {"aTarget": float(lp.aTarget), "shouldStop": bool(lp.shouldStop), "source": H._enum_int(lp.longitudinalPlanSource),
                       "fcw": bool(lp.fcw), "allowThrottle": bool(lp.allowThrottle), "hasLead": bool(lp.hasLead)})
      bp_msg = pm.sent['bogpilotPlan']
      bp = bp_msg.bogpilotPlan.to_dict()
      bp["valid"] = bool(bp_msg.valid)
      rec.add("bp", bp)
      rec.add("inputs", {"v_ego": float(msgs["carState"].vEgo), "mono_ns": mono})
      tick += 1
    left = H._real_clocks_left({"planner": planner, "radard": rd})
    assert not left, f"real clocks still reachable from the stack: {left}"
  if logged:   # NaN / False where the log has no plan for a tick
    rec.ch["logged"] = {"aTarget": [logged.get(i, (math.nan, False))[0] for i in range(tick)],
                        "shouldStop": [logged.get(i, (math.nan, False))[1] for i in range(tick)]}
  meta = {"defaulted": defaulted, "radar_tracks": has_tracks, "logged_plan": bool(logged)}
  return {"schema": SCHEMA, "scenario": sc.name, "segment": seg.name, "car": seg.car, "ticks": tick, "meta": meta, **rec.ch}


def real_golden_path(name):
  return REAL_DIR / f"real_{name}.json.xz"


def save_real_golden(rec):
  REAL_DIR.mkdir(parents=True, exist_ok=True)
  real_golden_path(rec["segment"]).write_bytes(lzma.compress(H.canonical(rec), preset=9 | lzma.PRESET_EXTREME))


def load_real_golden(name):
  return json.loads(lzma.decompress(real_golden_path(name).read_bytes()))


def main(argv=None):
  ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
  ap.add_argument("--config", default=os.environ.get(CONFIG_ENV), help=f"segment config JSON (default: ${CONFIG_ENV})")
  ap.add_argument("--update", action="store_true", help="record the real goldens (git-ignored, local)")
  ap.add_argument("names", nargs="*")
  args = ap.parse_args(argv)
  if not args.config:
    ap.error(f"no config: pass --config or set ${CONFIG_ENV}")
  segs = [s for s in load_config(args.config) if not args.names or s.name in args.names]
  rc = 0
  for seg in segs:
    rec = replay(seg)
    if args.update:
      save_real_golden(rec)
      print(f"{seg.name}: ticks={rec['ticks']} defaulted={rec['meta']['defaulted']} sha256={H.digest(rec)}")
      continue
    if not real_golden_path(seg.name).exists():
      print(f"{seg.name}: no real golden yet (run with --update); replay ticks={rec['ticks']}")
      continue
    diffs = H.diff_channels(load_real_golden(seg.name), rec, CHANNELS)
    rc |= bool(diffs)
    print(f"{seg.name}: {'IDENTICAL' if not diffs else 'DIFFERENT'}", *diffs[:10], sep="\n  " if diffs else " ")
  return rc


if __name__ == "__main__":
  sys.exit(main())
