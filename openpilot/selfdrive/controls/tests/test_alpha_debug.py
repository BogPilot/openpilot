"""Tests for alpha-only longitudinal + CSC debug telemetry (customReservedRawData0)."""
from types import SimpleNamespace
import pytest

from openpilot.selfdrive.controls.lib.alpha_debug import (
  AlphaDebugPublisher,
  SCHEMA_VERSION,
  SERVICE_NAME,
  build_cereal_message,
  decode_payload,
  encode_payload,
)


class FakePM:
  def __init__(self, fail=False):
    self.sent = []
    self.fail = fail

  def send(self, service, msg):
    if self.fail:
      raise RuntimeError("boom")
    self.sent.append((service, msg))


def _fake_planner(*, engaged=True, is_map=True, preap=False, blinker=False):
  cp = SimpleNamespace(
    engaged=engaged,
    urgent=False,
    raw=-0.52,
    floor=-1.20 if not preap else -0.65,
    governing_distance=112.4 if engaged else None,
    governing_speed=9.35 if engaged else 0.0,
    governing_is_map=is_map,
    blinker_hold=False,
    inactive_reason="" if engaged else "below_engage_decel",
  )
  reader = SimpleNamespace(
    data=SimpleNamespace(fresh=True, tile_loaded=True, way_selection="current"),
    _last_t=10.0,
    _gps_ok_t=9.8,
    _gps_pos=("SENTINEL_LAT", "SENTINEL_LON"),  # MUST NEVER leak into payload
    _failed=False,
  )
  cs = SimpleNamespace(
    planner=cp,
    controlling=engaged,
    a_curve=-0.52 if engaged else None,
    inactive_reason="" if engaged else "below_engage_decel",
    preap=preap,
    _map_tick=SimpleNamespace(reader=reader),
  )
  cr = SimpleNamespace(enabled=preap, gentle=True, request=-0.31, target=-0.35, a_req=0.36)
  ap1 = SimpleNamespace(
    regen_enabled=not preap,
    last_p_kw=30.0,
    power=SimpleNamespace(limited=False),
    lead_regen=SimpleNamespace(active=True, source="closing_lead", last_output=-0.35, a_req=0.36, a_limit=0.77),
  )
  return SimpleNamespace(
    output_a_target=-0.52,
    output_should_stop=False,
    _last_arb=("cruise", 0.25, None, 0.40, -0.52, None, -0.35, 0.60, -0.52, -0.52, blinker),
    curve_speed=cs,
    comfort_regen=cr,
    ap1_plan=ap1,
  )


def test_roundtrip_and_rate_limit():
  t = [10.2]
  pm = FakePM()
  pub = AlphaDebugPublisher(pm=pm, mono=lambda: t[0], period_s=0.095)
  planner = _fake_planner()

  assert pub.maybe_publish(planner) is True
  # 50 ms later (20 Hz next tick): rate-limited -> skipped
  t[0] = 10.25
  assert pub.maybe_publish(planner) is False
  # 100 ms later (~10 Hz): published
  t[0] = 10.30
  assert pub.maybe_publish(planner) is True
  assert len(pm.sent) == 2

  svc, msg = pm.sent[0]
  assert svc == SERVICE_NAME
  assert msg.valid is True
  raw = msg.customReservedRawData0
  assert len(raw) < 1024  # compact JSON

  data = decode_payload(raw)
  assert data["v"] == SCHEMA_VERSION
  assert data["long"]["src"] == "curve"
  assert data["long"]["a_final"] == pytest.approx(-0.52)
  assert data["long"]["cand"] == {"mpc": 0.25, "cruise": 0.4, "curve": -0.52, "regen": -0.35, "lead_cap": 0.6}
  assert data["csc"]["en"] is True
  assert data["csc"]["src"] == "map"
  assert data["csc"]["d"] == pytest.approx(112.4)
  assert data["csc"]["vc"] == pytest.approx(9.35)
  assert data["regen"]["mode"] == "ap1_lead_regen" and data["regen"]["active"] is True
  assert data["regen"]["src"] == "closing_lead"
  assert data["regen"]["req"] == pytest.approx(-0.35)
  assert data["mapd"]["fresh"] is True
  assert data["mapd"]["ver"] == 2
  assert data["mapd"]["age"] == pytest.approx(0.2)
  assert data["mapd"]["gps_age"] == pytest.approx(0.4)


def test_privacy_never_leaks_gps_or_ids():
  pm = FakePM()
  pub = AlphaDebugPublisher(pm=pm, mono=lambda: 10.2)
  planner = _fake_planner()
  raw = encode_payload(pub.build_payload(planner)).decode("utf-8")
  for forbidden in ("sentinel_lat", "sentinel_lon", "latitude", "longitude", "route", "dongle", "vin", "way_id"):
    assert forbidden not in raw.lower()


def test_failures_never_raise_and_disable_permanently():
  pm = FakePM(fail=True)
  pub = AlphaDebugPublisher(pm=pm, mono=lambda: 10.2)
  assert pub.maybe_publish(_fake_planner()) is False
  assert pub._disabled is True
  # Even if pm recovers later, publisher stays disabled rather than retrying forever
  pm.fail = False
  assert pub.maybe_publish(_fake_planner()) is False
  assert len(pm.sent) == 0


def test_decode_rejects_bad_version():
  with pytest.raises(ValueError):
    decode_payload(b'{"v":999}')


def test_real_cereal_message_roundtrip():
  import openpilot.cereal.messaging as messaging
  pub = AlphaDebugPublisher(pm=FakePM(), mono=lambda: 10.2)
  raw = encode_payload(pub.build_payload(_fake_planner()))
  msg = build_cereal_message(raw)
  wire = msg.to_bytes()
  evt = messaging.log_from_bytes(wire)
  assert evt.valid is True
  assert evt.which() == SERVICE_NAME
  decoded = decode_payload(evt.customReservedRawData0)
  assert decoded["v"] == SCHEMA_VERSION
  assert decoded["long"]["src"] == "curve"


def test_mpc_src_enum_int_maps_to_readable_names():
  pub = AlphaDebugPublisher(pm=FakePM(), mono=lambda: 10.2)
  for code, expected in ((0, "cruise"), (1, "lead0"), (2, "lead1"), (3, "lead2"), (4, "e2e")):
    pl = _fake_planner()
    pl._last_arb = (code, 0.2, None, 0.8, None, None, None, None, 0.2, 0.2, False)
    payload = pub.build_payload(pl)
    assert payload["long"]["src"] == expected


def test_mapd_health_falls_back_to_map_reader_for_shared_tick():
  from types import SimpleNamespace
  pub = AlphaDebugPublisher(pm=FakePM(), mono=lambda: 100.0)
  reader = SimpleNamespace(
    data=SimpleNamespace(fresh=True, tile_loaded=True, way_selection="current", version=2, error=""),
    _last_t=99.8,
    _gps_ok_t=99.7,
    _hz=1.0,
  )
  pl = _fake_planner()
  # Simulate SharedTick (no .reader attribute), exposing reader via cs._map_reader()
  pl.curve_speed._map_tick = SimpleNamespace()
  pl.curve_speed._map_reader = lambda: (reader.data, reader)
  payload = pub.build_payload(pl)
  assert payload["mapd"]["fresh"] is True
  assert payload["mapd"]["tile"] is True
  assert payload["mapd"]["way_sel"] == "current"


def test_inactive_reason_prefers_cs_over_cp_reset():
  pub = AlphaDebugPublisher(pm=FakePM(), mono=lambda: 100.0)
  pl = _fake_planner(engaged=False)
  pl.curve_speed.planner.inactive_reason = "reset"
  pl.curve_speed.inactive_reason = "experimental_disabled"
  payload = pub.build_payload(pl)
  assert payload["csc"]["why"] == "experimental_disabled"



def _idle_mapd():
  return {"fresh": False, "age": None, "gps_age": None, "tile": False,
          "way_sel": "", "hz": None, "ver": 0, "err": ""}


class _CountingCurveSpeed:
  """curve_speed stand-in whose _map_reader records calls (the real one lazily creates the tile reader)."""
  def __init__(self, why):
    self._map_tick = None
    self.inactive_reason = why
    self.calls = 0
    self.planner = None
    self.controlling = False
    self.a_curve = None

  def _map_reader(self):
    self.calls += 1
    self._map_tick = SimpleNamespace()
    raise AssertionError("debug readout must not create the map reader")


def test_debug_health_never_starts_map_reader_when_csc_paused_or_off():
  for why in ("experimental_disabled", "toggle_off"):
    pub = AlphaDebugPublisher(pm=FakePM(), mono=lambda: 100.0)
    pl = _fake_planner(engaged=False)
    cs = _CountingCurveSpeed(why)
    pl.curve_speed = cs
    for _ in range(5):
      payload = pub.build_payload(pl)
      assert payload["mapd"] == _idle_mapd()
      assert payload["csc"]["why"] == why
    assert cs.calls == 0
    assert cs._map_tick is None
