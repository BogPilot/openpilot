"""End-to-end tests for qcomgpsd silent-modem Tesla car GPS fallback, mapd v2 acceptance, and HUD no-GPS icon."""
from __future__ import annotations

import datetime
import os
import py_compile
import time
from types import SimpleNamespace
from unittest import mock

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.time_helpers import min_date
from openpilot.selfdrive.ui.onroad.bogpilot import bogpilot_hud as HUD
from openpilot.selfdrive.ui.onroad.bogpilot import no_gps_indicator as NG
from openpilot.system.bogpilot.gps_blend_msg import COMMA_MISSING_S, GpsBlendMsg
from openpilot.system.bogpilot.gps_fix import position_usable
from openpilot.system.bogpilot.osm import mapd_v2 as M2
from openpilot.system.qcomgpsd.modemdiag import DIAG_LOG_F, ModemDiag
from openpilot.system.qcomgpsd.qcomgpsd import CarGpsFallback


class _PipeSerial:
  def __init__(self, rfd: int):
    self.fd = rfd

  def read(self, n: int) -> bytes:
    return os.read(self.fd, n)


class _PipeModemDiag(ModemDiag):
  def __init__(self, rfd: int):
    self._rfd = rfd
    super().__init__()

  def open_serial(self):
    return _PipeSerial(self._rfd)


def _car_gps_msg(t_s: float, lat: float = 10.0, lon: float = 20.0,
                 speed: float = 10.0, heading: float = 90.0, acc: float = 2.2):
  m = messaging.new_message("bogpilotCarGps", valid=True)
  m.logMonoTime = int(t_s * 1e9)
  c = m.bogpilotCarGps
  c.latitude = lat
  c.longitude = lon
  c.speed = speed
  c.heading = heading
  c.accuracy = acc
  c.frameNanos = int(t_s * 1e9)
  return m.bogpilotCarGps


class _FakeCarGpsSM:
  def __init__(self):
    self.updated = {"bogpilotCarGps": False}
    self.valid = {"bogpilotCarGps": False}
    self._msg = None

  def push(self, msg, valid: bool = True):
    self._msg = msg
    self.updated["bogpilotCarGps"] = True
    self.valid["bogpilotCarGps"] = valid

  def update(self, _timeout=0):
    pass

  def __getitem__(self, k):
    assert k == "bogpilotCarGps"
    self.updated["bogpilotCarGps"] = False
    return self._msg


class _CapturePM:
  def __init__(self):
    self.sent: list[tuple[str, object]] = []

  def send(self, service: str, msg):
    # Round-trip through Cap'n Proto bytes like real msgq does so readers get a true EventReader.
    raw = msg.to_bytes()
    with log.Event.from_bytes(raw) as evt:
      self.sent.append((service, evt.as_builder().as_reader()))


def test_modemdiag_recv_timeout_and_partial_frame_preservation():
  rfd, wfd = os.pipe()
  try:
    diag = _PipeModemDiag(rfd)
    t0 = time.monotonic()
    op, payload = diag.recv(timeout=0.05)
    dt = time.monotonic() - t0
    assert op is None and payload is None
    assert 0.03 <= dt < 0.5

    # Write first half of an HDLC frame, verify timeout preserves partial bytes without losing them.
    frame = diag.hdlc_encapsulate(bytes([DIAG_LOG_F]) + b"")
    half = len(frame) // 2
    os.write(wfd, frame[:half])
    op, payload = diag.recv(timeout=0.05)
    assert op is None and payload is None
    assert len(diag.pend) == half

    # Write remainder -> next recv decodes complete frame cleanly.
    os.write(wfd, frame[half:])
    op, payload = diag.recv(timeout=0.2)
    assert op == DIAG_LOG_F
    assert payload == b""
  finally:
    os.close(rfd)
    os.close(wfd)


def test_qcomgpsd_cold_start_silent_modem_and_measurement_only_publishes_car_gps():
  now = [100.0]
  sm = _FakeCarGpsSM()
  pm = _CapturePM()
  blender = GpsBlendMsg()
  fb = CarGpsFallback(sm, blender, pm, mono=lambda: now[0])

  # Cold start: 12 s of Tesla CAN GPS at 1 Hz with ZERO modem position reports (silent / measurement-only).
  # CarGpsCheck requires a short startup confirmation window; once fresh, gpsLocation MUST publish immediately.
  for i in range(15):
    now[0] = 100.0 + i
    sm.push(_car_gps_msg(now[0], lat=10.0 + i * 1e-5, lon=20.0))
    car_pos = fb.poll_car()
    fb.maybe_publish_fallback(car_pos)

  assert len(pm.sent) >= 1, "qcomgpsd fallback must publish gpsLocation during cold-start modem silence"
  svc, evt = pm.sent[-1]
  assert svc == "gpsLocation"
  assert evt.valid is True
  g = evt.gpsLocation
  assert g.hasFix is True
  assert g.flags == 1
  assert str(g.source) == "car"
  assert 9.99 < g.latitude < 10.01
  assert 19.99 < g.longitude < 20.01
  assert 0.0 < g.horizontalAccuracy <= 5.0
  assert g.speed == 10.0
  assert g.bearingDeg == 90.0
  assert g.unixTimestampMillis == 0
  assert position_usable(g.hasFix, g.latitude, g.longitude, g.horizontalAccuracy, g.source)

  # Modem wakes up with a valid position report -> fallback must NOT double-publish within COMMA_MISSING_S.
  sent_before = len(pm.sent)
  now[0] += 0.5
  pos_msg = messaging.new_message("gpsLocation", valid=True)
  pos_msg.logMonoTime = int(now[0] * 1e9)
  pos_msg.gpsLocation.latitude = 10.0
  pos_msg.gpsLocation.longitude = 20.0
  pos_msg.gpsLocation.hasFix = True
  pos_msg.gpsLocation.source = log.GpsLocationData.SensorSource.qcomdiag
  pos_msg.gpsLocation.horizontalAccuracy = 0.0
  fb.apply_on_position_report(pos_msg.gpsLocation, now[0])
  pm.send("gpsLocation", pos_msg)
  assert len(pm.sent) == sent_before + 1

  # Next car GPS tick 0.5 s later while modem is alive -> no extra fallback publish.
  now[0] += 0.5
  sm.push(_car_gps_msg(now[0], lat=10.0 + 1e-4, lon=20.0))
  assert fb.maybe_publish_fallback(fb.poll_car()) is False
  assert len(pm.sent) == sent_before + 1

  # Modem goes silent past COMMA_MISSING_S -> fallback seamlessly resumes publishing gpsLocation (source=car).
  now[0] += COMMA_MISSING_S + 0.2
  sm.push(_car_gps_msg(now[0], lat=10.0 + 2e-4, lon=20.0))
  assert fb.maybe_publish_fallback(fb.poll_car()) is True
  assert len(pm.sent) == sent_before + 2
  assert str(pm.sent[-1][1].gpsLocation.source) == "car"


def test_full_stack_qcomgpsd_to_mapd_v2_timed_and_hud_e2e():
  now = [200.0]
  sm = _FakeCarGpsSM()
  pm = _CapturePM()
  blender = GpsBlendMsg()
  fb = CarGpsFallback(sm, blender, pm, mono=lambda: now[0])

  # Warm up CarGpsCheck and emit a real car-sourced gpsLocation Event.
  for i in range(15):
    now[0] = 200.0 + i
    sm.push(_car_gps_msg(now[0], lat=10.0 + i * 1e-5, lon=20.0))
    fb.maybe_publish_fallback(fb.poll_car())
  assert pm.sent
  car_evt = pm.sent[-1][1]
  car_gps = car_evt.gpsLocation

  # 1. timed.py safety: car-only fallback has unixTimestampMillis == 0 (< min_date), so timed never sets system clock.
  gps_time = datetime.datetime.fromtimestamp(car_gps.unixTimestampMillis / 1000.0, datetime.UTC).replace(tzinfo=None)
  assert gps_time < min_date()

  # 2. mapd_v2.py MapdOutReader acceptance on the exact qcomgpsd fallback gpsLocation message.
  assert M2.gps_fix_usable(car_gps)

  # 3. HUD NoGpsIndicator E2E:
  class _SubSM:
    def __init__(self, data, recv_frame, recv_time, valid):
      self.data, self.recv_frame, self.recv_time, self.valid = data, recv_frame, recv_time, valid
    def __getitem__(self, k):
      return self.data[k]

  #    (a) Startup with silent gpsLocation and carGpsOk=True -> icon turns ON and stays ON.
  silent_sm = _SubSM({"gpsLocation": car_gps}, {"gpsLocation": 0}, {"gpsLocation": 0.0}, {"gpsLocation": False})
  fake_ui = SimpleNamespace(gps_service="gpsLocation", started=True, started_frame=5, sm=silent_sm)
  car_ok_psm = _SubSM({"bogpilotCarState": SimpleNamespace(carGpsOk=True)}, {"bogpilotCarState": 10},
                      {"bogpilotCarState": 215.0}, {"bogpilotCarState": True})
  ind = NG.NoGpsIndicator()
  with mock.patch.object(HUD, "ui_state", fake_ui):
    for i in range(60):
      t = 215.0 + i / 10.0
      car_ok_psm.recv_time["bogpilotCarState"] = t
      vis = HUD.update_no_gps(ind, t, car_ok_psm, 214.0)
    assert vis is True, "No-GPS icon must stay ON while gpsLocation is silent even if carGpsOk=True"

    # (b) qcomgpsd fallback publishes car_gps onto gpsLocation -> icon clears after HIDE_AFTER_S (2.0 s).
    for i in range(25):
      t = 221.0 + i / 10.0
      fake_ui.sm = _SubSM({"gpsLocation": car_gps}, {"gpsLocation": 10}, {"gpsLocation": t}, {"gpsLocation": True})
      vis = HUD.update_no_gps(ind, t, car_ok_psm, 214.0)
    assert vis is False, "No-GPS icon must clear once qcomgpsd fallback publishes usable gpsLocation"

    # (c) gpsLocation goes stale while carGpsOk stays True -> icon MUST come back ON.
    fake_ui.sm = _SubSM({"gpsLocation": car_gps}, {"gpsLocation": 10}, {"gpsLocation": 223.4}, {"gpsLocation": True})
    for i in range(1, 100):
      t = 223.4 + i / 10.0
      car_ok_psm.recv_time["bogpilotCarState"] = t
      vis = HUD.update_no_gps(ind, t, car_ok_psm, 214.0)
    assert vis is True, "No-GPS icon must return when gpsLocation goes stale even if carGpsOk=True"


def test_modified_gps_modules_compile_clean():
  base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
  rel_paths = [
    "system/qcomgpsd/modemdiag.py",
    "system/qcomgpsd/qcomgpsd.py",
    "system/ubloxd/ubloxd.py",
    "system/bogpilot/gps_blend_msg.py",
    "system/bogpilot/osm/mapd_v2.py",
    "selfdrive/ui/onroad/bogpilot/no_gps_indicator.py",
    "selfdrive/ui/onroad/bogpilot/bogpilot_hud.py",
  ]
  for rel in rel_paths:
    py_compile.compile(os.path.join(base, rel), doraise=True)
