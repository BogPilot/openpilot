"""Alpha-only longitudinal + CSC debug telemetry publisher (bp-alpha-csc).

Publishes a compact, versioned JSON payload (~10 Hz) on the existing unused
customReservedRawData0 cereal service (already logged to rlog only with
decimation=-1 in cereal/services.h; no schema or services.h changes).

Payload schema (v=1), UTF-8 compact JSON:
  {
    "v": 1,                     # schema version (int)
    "long": {                   # longitudinal arbitration snapshot
      "src": str,               # winning candidate name ("mpc"|"cruise"|"curve"|"e2e"|"")
      "a_final": float,         # clipped final output_a_target (m/s^2)
      "cand": {                 # per-candidate accel requests (m/s^2, omitted if absent)
        "mpc": float, "cruise": float, "curve": float, "e2e": float
      },
      "a_arb": float,           # raw min(candidates) before lead_cap/shaper/regen
      "a_lead_cap": float,      # after AdaptiveAccelLead cap
      "a_shape": float,         # after stop shaper
      "a_regen": float,         # after comfort regen (pre-clip)
      "settle": float | None,   # stopped-gate settle accel when active
      "stop": bool              # output_should_stop
    },
    "csc": {                    # curve speed controller state
      "en": bool,               # planner.engaged
      "ctrl": bool,             # curve_speed.controlling (HUD indicator)
      "src": str,               # "map" | "vision" | ""
      "d": float | None,        # governing distance to entry (m)
      "vc": float | None,       # governing curve speed (m/s)
      "a": float | None,        # a_curve candidate (m/s^2)
      "raw": float | None,      # unclipped kinematic a_req (m/s^2)
      "floor": float | None,    # effective braking floor (m/s^2)
      "urg": bool,              # AP1 urgent braking active
      "blk": bool,              # turn signal active
      "blk_hold": bool,         # holding vision-only slowdown during blinker
      "why": str                # inactive / release / active reason
    },
    "regen": {                  # comfort regen & regen capacity
      "en": bool,               # comfort_regen.enabled
      "gentle": bool,           # gentle band hysteresis state
      "req": float | None,      # jerk-limited comfort accel request
      "tgt": float | None,      # comfort target accel
      "a_req": float | None,    # raw settle decel demand
      "cap": float | None       # estimated regen braking floor (m/s^2, Pre-AP)
    },
    "shaper": {                 # stop shaper delta
      "active": bool,           # a_shape != a_lead_cap
      "delta": float            # a_shape - a_lead_cap (m/s^2)
    },
    "mapd": {                   # mapd v2 health (NO GPS coords, NO way IDs, NO road names)
      "fresh": bool,            # mapdOut fresh
      "age": float | None,      # seconds since last valid mapdOut
      "gps_age": float | None,  # seconds since last usable GPS fix
      "tile": bool,             # tile_loaded
      "way_sel": str,           # way_selection status ("current"|"fail"|...)
      "hz": float | None,       # estimated mapdOut update rate (Hz)
      "ver": int,               # 2 when mapd v2 active/fresh, else 0
      "err": str                # error tag if reader failed, else ""
    }
  }

Privacy invariant: never includes GPS coordinates, route IDs, dongle IDs, VINs,
road names, or OSM way IDs. Safety invariant: all public entry points catch and
suppress exceptions so debug logging can never affect vehicle control.
"""
from __future__ import annotations

import json
import math
import time
from typing import Any

SCHEMA_VERSION = 1
SERVICE_NAME = "customReservedRawData0"
DEFAULT_PERIOD_S = 0.095  # ~10 Hz when called from 20 Hz plannerd loop


_MPC_SRC_NAMES: dict[int, str] = {
  0: "cruise",
  1: "lead0",
  2: "lead1",
  3: "lead2",
  4: "e2e",
}


def _mpc_src_name(mpc_src: Any) -> str:
  if isinstance(mpc_src, int) and not isinstance(mpc_src, bool):
    return _MPC_SRC_NAMES.get(mpc_src, str(mpc_src))
  raw = getattr(mpc_src, "raw", None)
  if isinstance(raw, int):
    return _MPC_SRC_NAMES.get(raw, str(mpc_src))
  s = str(mpc_src)
  if s.isdigit():
    return _MPC_SRC_NAMES.get(int(s), s)
  return s


def _r(val: Any, ndigits: int = 3) -> float | None:
  if val is None:
    return None
  try:
    f = float(val)
  except (TypeError, ValueError):
    return None
  if not math.isfinite(f):
    return None
  return round(f, ndigits)


def encode_payload(payload: dict[str, Any]) -> bytes:
  """Encode a debug dict to compact UTF-8 JSON bytes."""
  return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def decode_payload(raw: bytes | bytearray | memoryview | str) -> dict[str, Any]:
  """Decode a customReservedRawData0 payload back to a Python dict."""
  if isinstance(raw, memoryview):
    raw = raw.tobytes()
  if isinstance(raw, (bytes, bytearray)):
    text = raw.decode("utf-8")
  else:
    text = str(raw)
  obj = json.loads(text)
  if not isinstance(obj, dict) or obj.get("v") != SCHEMA_VERSION:
    raise ValueError(f"Unsupported alpha-debug payload version: {obj.get('v') if isinstance(obj, dict) else type(obj)}")
  return obj


def build_cereal_message(raw: bytes):
  """Build a real cereal Event carrying raw bytes on customReservedRawData0."""
  import openpilot.cereal.messaging as messaging
  msg = messaging.new_message(None, valid=True)
  msg.customReservedRawData0 = raw
  return msg


class AlphaDebugPublisher:
  """Rate-limited (~10 Hz) publisher of compact longitudinal/CSC debug JSON."""

  def __init__(self, pm: Any = None, mono=time.monotonic, period_s: float = DEFAULT_PERIOD_S):
    self._pm = pm
    self._pm_failed = False
    self._disabled = False
    self._mono = mono
    self._period_s = float(period_s)
    self._last_pub_t: float | None = None
    self._mapd_prev_t: float | None = None
    self._mapd_hz: float | None = None

  def _get_pm(self):
    if self._pm is None and not self._pm_failed:
      try:
        import openpilot.cereal.messaging as messaging
        self._pm = messaging.PubMaster([SERVICE_NAME])
      except Exception:
        self._pm_failed = True
        return None
    return self._pm

  def _mapd_health(self, cs: Any, now: float) -> dict[str, Any]:
    mt = getattr(cs, "_map_tick", None)
    if cs is not None and mt is None:
      # CSC has not created its map reader (toggle off, or CSC paused in Experimental Mode). Never call
      # cs._map_reader() here: it lazily creates the reader, which starts the offline tile load from plannerd.
      return {"fresh": False, "age": None, "gps_age": None, "tile": False,
              "way_sel": "", "hz": None, "ver": 0, "err": ""}
    reader = getattr(mt, "reader", None) if mt is not None else None
    if reader is None and cs is not None:
      map_reader_fn = getattr(cs, "_map_reader", None)
      if callable(map_reader_fn):
        try:
          res = map_reader_fn()
          reader = res[1] if (isinstance(res, tuple) and len(res) == 2) else res
        except Exception:
          reader = None
      if reader is None and mt is not None:
        try:
          from openpilot.system.bogpilot.osm.mapd_v2 import SharedTick, shared_reader
          if isinstance(mt, SharedTick):
            reader = shared_reader()
        except Exception:
          reader = None
    if reader is None:
      return {"fresh": False, "age": None, "gps_age": None, "tile": False,
              "way_sel": "", "hz": None, "ver": 0, "err": ""}
    d = getattr(reader, "data", None)
    last_t = getattr(reader, "_last_t", None)
    gps_t = getattr(reader, "_gps_ok_t", None)
    failed = bool(getattr(reader, "_failed", False))

    if last_t is not None and self._mapd_prev_t is not None and last_t > self._mapd_prev_t:
      dt = last_t - self._mapd_prev_t
      if dt > 1e-3:
        inst_hz = 1.0 / dt
        self._mapd_hz = inst_hz if self._mapd_hz is None else (0.7 * self._mapd_hz + 0.3 * inst_hz)
    if last_t is not None:
      self._mapd_prev_t = last_t

    fresh = bool(getattr(d, "fresh", False)) if d is not None else False
    age = _r(max(0.0, now - last_t)) if last_t is not None else None
    gps_age = _r(max(0.0, now - gps_t)) if gps_t is not None else None
    tile = bool(getattr(d, "tile_loaded", False)) if d is not None else False
    way_sel = str(getattr(d, "way_selection", "") or "") if d is not None else ""
    return {
      "fresh": fresh,
      "age": age,
      "gps_age": gps_age,
      "tile": tile,
      "way_sel": way_sel,
      "hz": _r(self._mapd_hz, 2),
      "ver": 2 if fresh else 0,
      "err": "reader_failed" if failed else "",
    }

  def build_payload(self, planner: Any) -> dict[str, Any]:
    now = float(self._mono())
    arb = getattr(planner, "_last_arb", None)
    cand_map: dict[str, float] = {}
    win_src = ""
    a_arb = a_lead_cap = a_regen_cand = a_comfort_out = settle = None
    blinker = False

    if arb is not None:
      (mpc_src, a_mpc_v, a_settle_v, a_cruise_v, a_curve_v, a_e2e_v,
       a_regen_v, a_lead_cap_v, a_arb_v, a_out_v, blinker_v) = arb
      for name, val in (("mpc", a_mpc_v), ("settle", a_settle_v), ("cruise", a_cruise_v),
                        ("curve", a_curve_v), ("e2e", a_e2e_v), ("regen", a_regen_v), ("lead_cap", a_lead_cap_v)):
        rv = _r(val)
        if rv is not None:
          cand_map[name] = rv
      a_arb = _r(a_arb_v)
      a_lead_cap = _r(a_lead_cap_v)
      a_regen_cand = _r(a_regen_v)
      a_comfort_out = _r(a_out_v)
      settle = _r(a_settle_v)
      blinker = bool(blinker_v)
      if a_curve_v is not None and a_arb_v is not None and abs(float(a_curve_v) - float(a_arb_v)) < 1e-6:
        win_src = "curve"
      elif a_regen_v is not None and a_arb_v is not None and abs(float(a_regen_v) - float(a_arb_v)) < 1e-6:
        win_src = "regen"
      elif a_settle_v is not None and a_arb_v is not None and abs(float(a_settle_v) - float(a_arb_v)) < 1e-6:
        win_src = "settle"
      elif a_lead_cap_v is not None and a_arb_v is not None and abs(float(a_lead_cap_v) - float(a_arb_v)) < 1e-6:
        win_src = "lead_cap"
      else:
        win_src = _mpc_src_name(mpc_src)

    cs = getattr(planner, "curve_speed", None)
    cp = getattr(cs, "planner", None) if cs is not None else None
    csc_src = ""
    if cp is not None:
      if cp.governing_distance is not None:
        csc_src = "map" if cp.governing_is_map else "vision"
      elif getattr(cp, "blinker_hold", False):
        csc_src = "vision"
    why = ""
    if cp is not None and not cp.engaged:
      cp_why = str(getattr(cp, "inactive_reason", "") or "")
      cs_why = str(getattr(cs, "inactive_reason", "") or "")
      why = cs_why if (cp_why == "reset" and cs_why) else (cp_why or cs_why)
    elif cs is not None and not getattr(cs, "controlling", False):
      why = str(getattr(cs, "inactive_reason", "") or "")

    ap1 = getattr(planner, "ap1_plan", None)
    lr = getattr(ap1, "lead_regen", None) if ap1 is not None else None
    pwr = getattr(ap1, "power", None) if ap1 is not None else None
    cr = getattr(planner, "comfort_regen", None)
    preap = bool(getattr(cs, "preap", False)) if cs is not None else False
    regen_cap = _r(getattr(cp, "floor", None)) if (preap and cp is not None) else None

    if ap1 is not None and bool(getattr(ap1, "regen_enabled", False)) and lr is not None:
      regen_block = {
        "mode": "ap1_lead_regen",
        "en": True,
        "active": bool(getattr(lr, "active", False)),
        "src": str(getattr(lr, "source", "") or ""),
        "req": _r(getattr(lr, "last_output", None)),
        "a_req": _r(getattr(lr, "a_req", None)),
        "limit": _r(getattr(lr, "a_limit", None)),
        "p_kw": _r(getattr(ap1, "last_p_kw", None), 1),
        "limited": bool(getattr(pwr, "limited", False)) if pwr is not None else False,
      }
    else:
      regen_block = {
        "mode": "preap_comfort" if (cr is not None and bool(getattr(cr, "enabled", False))) else "off",
        "en": bool(getattr(cr, "enabled", False)) if cr is not None else False,
        "gentle": bool(getattr(cr, "gentle", False)) if cr is not None else False,
        "req": _r(getattr(cr, "request", None)) if cr is not None else None,
        "tgt": _r(getattr(cr, "target", None)) if cr is not None else None,
        "a_req": _r(getattr(cr, "a_req", None)) if cr is not None else None,
        "cap": regen_cap,
      }

    return {
      "v": SCHEMA_VERSION,
      "long": {
        "src": win_src,
        "a_final": _r(getattr(planner, "output_a_target", None)),
        "cand": cand_map,
        "a_arb": a_arb,
        "a_regen": a_regen_cand,
        "a_lead_cap": a_lead_cap,
        "a_comfort": a_comfort_out,
        "settle": settle,
        "stop": bool(getattr(planner, "output_should_stop", False)),
      },
      "csc": {
        "en": bool(getattr(cp, "engaged", False)) if cp is not None else False,
        "ctrl": bool(getattr(cs, "controlling", False)) if cs is not None else False,
        "src": csc_src,
        "d": _r(getattr(cp, "governing_distance", None), 2) if cp is not None else None,
        "vc": _r(getattr(cp, "governing_speed", None), 2) if (cp is not None and getattr(cp, "governing_speed", 0.0)) else None,
        "a": _r(getattr(cs, "a_curve", None)) if cs is not None else None,
        "raw": _r(getattr(cp, "raw", None)) if cp is not None else None,
        "floor": _r(getattr(cp, "floor", None)) if cp is not None else None,
        "urg": bool(getattr(cp, "urgent", False)) if cp is not None else False,
        "blk": blinker,
        "blk_hold": bool(getattr(cp, "blinker_hold", False)) if cp is not None else False,
        "why": why,
      },
      "regen": regen_block,
      "mapd": self._mapd_health(cs, now),
    }

  def maybe_publish(self, planner: Any) -> bool:
    """Publish at ~10 Hz on customReservedRawData0. Never raises; disables itself on first error."""
    if self._disabled:
      return False
    try:
      now = float(self._mono())
      if self._last_pub_t is not None and (now - self._last_pub_t) < self._period_s:
        return False
      pm = self._get_pm()
      if pm is None:
        self._disabled = True
        return False
      raw = encode_payload(self.build_payload(planner))
      msg = build_cereal_message(raw)
      pm.send(SERVICE_NAME, msg)
      self._last_pub_t = now
      return True
    except Exception:
      self._disabled = True
      return False
