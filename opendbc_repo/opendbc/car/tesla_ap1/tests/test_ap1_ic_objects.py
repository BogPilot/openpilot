"""bogpilot-IC-discovery: 0x309 cluster objects built by openpilot. Display only."""
from types import SimpleNamespace as NS

from opendbc.car.tesla_ap1 import ic_objects as ic


def lead(d, y, v=0.0, tid=1, status=True):
  return NS(status=status, dRel=d, yRel=y, vRel=v, radarTrackId=tid)


def rs(**leads):
  return NS(**{k: leads.get(k) for k in ("leadOne", "leadTwo", "leadLeft", "leadRight")})


def det(tid, t, d, y):
  return NS(trackId=tid, dasType=t, dRel=d, yRel=y, vRel=0.0)


def run(obj, steps, now=10.0, **kw):
  frames = []
  for i in range(steps):
    frames += obj.update(now + i * 0.01, kw.get("radar"), kw.get("radar_t", now + i * 0.01), kw.get("dets"), kw.get("dets_t", now + i * 0.01))
  return frames


def on():
  o = ic.IcObjects()
  o.on = True
  return o


def test_toggle_default_on_and_off_words(tmp_path, monkeypatch):
  monkeypatch.setattr(ic, "_icobjects_path", tmp_path / "ICObjects")
  assert ic.ic_objects_enabled()
  for w in ("0", "false", "off", " OFF\n"):
    assert not ic.ic_objects_enabled(w)
  assert ic.ic_objects_enabled("1")


def test_frame_round_trip_and_empty_slots():
  raws = ic.slot_raws(ic.IcObject("k", ic.TYPE_PEDESTRIAN, 12.0, 3.5, 0.0), 5)
  f = ic.decode_frame(ic.build_frame(ic.MUX_RIGHT, raws))
  assert f["mux"] == ic.MUX_RIGHT and f["obj1"]["Type"] == 5 and f["obj1"]["Id"] == 5
  assert abs(f["obj1"]["Dx"] - 12.0) <= 0.25 and abs(f["obj1"]["Dy"] - 3.5) <= 0.175
  assert f["obj2"]["Dx"] == 127.5 and f["obj2"]["Type"] == 0
  assert len(ic.build_frame(ic.MUX_HEADINGS)) == 8


def test_rate_and_mux_order():
  frames = run(on(), 30, radar=rs(leadOne=lead(30.0, 0.0)))
  assert len(frames) == 10  # every 3rd step of 30 -> about 33 Hz
  assert [ic.decode_frame(d)["mux"] for _, d in frames[:5]] == list(ic.MUX_ORDER)
  assert all(a == ic.DAS_OBJECT for a, _ in frames)


def test_off_or_stale_sends_nothing():
  o = ic.IcObjects()
  assert run(o, 30, radar=rs(leadOne=lead(30.0, 0.0))) == []
  assert run(on(), 30, radar=rs(leadOne=lead(30.0, 0.0)), radar_t=0.0) == []
  assert run(on(), 30, radar=None) == []


def test_vehicle_and_pedestrian_zones_and_sign():
  frames = run(on(), 15, radar=rs(leadOne=lead(30.0, 0.0, tid=4)), dets=[det(7, 5, 12.0, -3.5)])
  by_mux = {ic.decode_frame(d)["mux"]: ic.decode_frame(d) for _, d in frames}
  assert by_mux[ic.MUX_LEAD]["obj1"]["Type"] == ic.TYPE_CAR
  # yRel -3.5 (right of the car) -> DAS Dy +3.5 -> RIGHT slot, pedestrian
  assert by_mux[ic.MUX_RIGHT]["obj1"]["Type"] == ic.TYPE_PEDESTRIAN
  assert by_mux[ic.MUX_LEFT]["obj1"]["Type"] == 0


def test_detector_cars_are_ignored_and_ped_relabels_radar_point():
  dets = [det(1, ic.TYPE_CAR, 50.0, 0.0), det(2, ic.TYPE_PEDESTRIAN, 8.5, 0.3)]
  frames = run(on(), 3, radar=rs(leadOne=lead(8.0, 0.0, tid=9)), dets=dets)
  f = ic.decode_frame(frames[0][1])
  assert f["obj1"]["Type"] == ic.TYPE_PEDESTRIAN and f["obj2"]["Type"] == 0


def test_stale_detections_dropped():
  frames = run(on(), 3, radar=rs(), dets=[det(2, ic.TYPE_BICYCLE, 10.0, 0.0)], dets_t=0.0)
  assert ic.decode_frame(frames[0][1])["obj1"]["Type"] == 0


def test_stable_ids():
  o = on()
  a = run(o, 15, radar=rs(leadOne=lead(30.0, 0.0, tid=4)))
  b = run(o, 15, now=11.0, radar=rs(leadOne=lead(29.0, 0.0, tid=4), leadTwo=lead(50.0, 0.0, tid=6)))
  id_a = ic.decode_frame(a[0][1])["obj1"]["Id"]
  fb = ic.decode_frame(b[0][1])
  assert fb["obj1"]["Id"] == id_a and fb["obj2"]["Id"] not in (0, id_a)


def test_ids_fit_six_bits():
  ids = ic.StableIds()
  got = [ids.get(f"k{i}") for i in range(ic.ID_MAX)]
  assert sorted(got) == list(range(1, ic.ID_MAX + 1))


def test_out_of_range_not_drawn():
  frames = run(on(), 15, radar=rs(leadOne=lead(200.0, 0.0), leadTwo=lead(20.0, 9.0)))
  for _, d in frames:
    f = ic.decode_frame(d)
    if "obj1" in f:
      assert f["obj1"]["Type"] == 0



def raw_slots(dat):
  word = int.from_bytes(bytes(dat), "little")
  mux = ic._get(word, ic.MUX_FIELD)
  if mux not in (ic.MUX_LEAD, ic.MUX_LEFT, ic.MUX_RIGHT, ic.MUX_CUTIN):
    return mux, []
  slots = [{k: ic._get(word, f) for k, f in ic.OBJ1.items()}]
  if mux != ic.MUX_CUTIN:
    slots.append({k: ic._get(word, f) for k, f in ic.OBJ2.items()})
  return mux, slots


def test_bicycle_sent_as_motorcycle():
  # on its own in the lead lane
  frames = run(on(), 3, radar=rs(), dets=[det(3, ic.TYPE_BICYCLE, 15.0, 0.0)])
  assert ic.decode_frame(frames[0][1])["obj1"]["Type"] == ic.TYPE_MOTORCYCLE
  # sitting on a radar point (relabel)
  frames = run(on(), 3, radar=rs(leadOne=lead(15.0, 0.0, tid=2)), dets=[det(3, ic.TYPE_BICYCLE, 15.5, 0.2)])
  f = ic.decode_frame(frames[0][1])
  assert f["obj1"]["Type"] == ic.TYPE_MOTORCYCLE and f["obj2"]["Type"] == 0
  assert ic.display_type(ic.TYPE_BICYCLE) == ic.TYPE_MOTORCYCLE


def test_types_4_and_6_never_sent():
  for t in range(8):
    assert ic.slot_raws(ic.IcObject("k", t, 20.0, 0.0), 1)["Type"] in ic.DRAWN_TYPES, t
  dets = [det(i, t, 10.0 + 6 * i, y) for i, (t, y) in enumerate(
    [(0, 0.0), (1, 0.0), (2, 3.0), (3, -3.0), (4, 0.5), (5, 3.5), (6, -3.5), (7, 0.0), (4, -3.0), (4, 3.0)])]
  radar = rs(leadOne=lead(12.0, 0.0, tid=1), leadTwo=lead(40.0, 0.0, tid=2),
             leadLeft=lead(25.0, 3.5, tid=3), leadRight=lead(30.0, -3.5, tid=4))
  frames = run(on(), 60, radar=radar, dets=dets)
  seen = set()
  for _, d in frames:
    _, slots = raw_slots(d)
    for sl in slots:
      if sl["Dx"] == 255:
        assert sl["Type"] == 0 and sl["Relevant"] == 0
      else:
        assert sl["Type"] in ic.DRAWN_TYPES, sl
        seen.add(sl["Type"])
  assert ic.TYPE_BICYCLE not in seen and 6 not in seen and ic.TYPE_MOTORCYCLE in seen


def test_empty_slots_are_no_object_value():
  for mux in (ic.MUX_LEAD, ic.MUX_LEFT, ic.MUX_RIGHT, ic.MUX_CUTIN):
    _, slots = raw_slots(ic.build_frame(mux))
    assert slots[0] == {"Type": 0, "Relevant": 0, "Dx": 255, "VxRel": 15, "Dy": 0, "Id": 127}, mux
    if mux != ic.MUX_CUTIN:
      assert slots[1] == {"Type": 0, "Relevant": 0, "Dx": 255, "VxRel": 15, "Dy": 0, "Id": 0}, mux
  # a frame with one object leaves the second slot empty, never type 0 at a real distance
  raws = ic.slot_raws(ic.IcObject("k", ic.TYPE_CAR, 30.0, 0.0), 4)
  _, slots = raw_slots(ic.build_frame(ic.MUX_LEAD, raws))
  assert slots[0]["Type"] == ic.TYPE_CAR and slots[1]["Dx"] == 255 and slots[1]["Type"] == 0
  # a real object never uses the no-object distance
  assert ic.slot_raws(ic.IcObject("k", ic.TYPE_CAR, 500.0, 0.0), 4)["Dx"] == 254


# ---- mux 4 ROAD_SIGN parked test ----
# Bit positions and values copied from the Tesla DBCs (zim Model 3 BO_ 777, zim Model S BO_ 1027,
# Model3CAN, tesla_preap, Tinkla tesla_can_pre1916), decoded here independently of ic_objects.
DBC_SIGN = {"Color": (3, 3), "Id": (6, 8), "StopLineDist": (14, 10), "ControlActive": (24, 1),
            "Source": (25, 2), "Arrow": (27, 3), "Orientation": (30, 2)}


def dbc_decode_sign(dat):
  w = int.from_bytes(bytes(dat), "little")
  out = {k: (w >> st) & ((1 << n) - 1) for k, (st, n) in DBC_SIGN.items()}
  out["mux"] = w & 0x7
  out["unused"] = w >> 32
  return out


def test_mux4_packing_matches_dbc():
  cases = [
    dict(sign_id=0, color=0, dist_m=20.0, control_active=0, source=2, arrow=0, orientation=0),
    dict(sign_id=1, color=4, dist_m=5.0, control_active=1, source=1, arrow=3, orientation=2),
    dict(sign_id=1, color=2, dist_m=-20.0, control_active=0, source=0, arrow=4, orientation=1),
    dict(sign_id=255),
  ]
  for c in cases:
    d = dbc_decode_sign(ic.build_sign_frame(**c))
    assert d["mux"] == 4 and d["unused"] == 0
    assert d["Id"] == c["sign_id"] and d["Color"] == c.get("color", 0)
    assert d["ControlActive"] == c.get("control_active", 0) and d["Source"] == c.get("source", 0)
    assert d["Arrow"] == c.get("arrow", 0) and d["Orientation"] == c.get("orientation", 0)
    if "dist_m" in c:
      assert abs(d["StopLineDist"] * 0.2 - 20.0 - c["dist_m"]) < 1e-9
    else:
      assert d["StopLineDist"] == 1023
    back = ic.decode_frame(ic.build_sign_frame(**c))
    assert back["mux"] == 4 and back["sign"]["Id"] == c["sign_id"]


def test_mux4_empty_frame_is_no_sign():
  f = ic.build_sign_frame()
  d = dbc_decode_sign(f)
  assert d == {"mux": 4, "Color": 0, "Id": 255, "StopLineDist": 1023, "ControlActive": 0,
               "Source": 0, "Arrow": 0, "Orientation": 0, "unused": 0}
  assert f.hex() == ic.SIGN_TEST_STEPS[0][2].hex()
  # the normal builder still refuses mux 4, so driving frames never carry it by accident
  import pytest
  with pytest.raises(ValueError):
    ic.build_frame(4)


def test_mux4_rejects_undocumented_values():
  import pytest
  for kw in (dict(sign_id=2), dict(color=5), dict(source=3), dict(arrow=5), dict(orientation=3), dict(control_active=2)):
    with pytest.raises(ValueError):
      ic.build_sign_frame(**kw)


def test_mux4_cycle_covers_every_documented_value():
  seen = {k: set() for k in DBC_SIGN}
  for _, _, f in ic.SIGN_TEST_STEPS:
    d = dbc_decode_sign(f)
    for k in seen:
      seen[k].add(d[k])
  assert seen["Id"] == {0, 1, 255}
  assert seen["Color"] == {0, 1, 2, 3, 4}
  assert seen["ControlActive"] == {0, 1}
  assert seen["Source"] == {0, 1, 2}
  assert seen["Arrow"] == {0, 1, 2, 3, 4}
  assert seen["Orientation"] == {0, 1, 2}
  assert 2.0 <= ic.SIGN_STEP_S <= 3.0


def sign_env(tmp_path, monkeypatch):
  monkeypatch.setattr(ic, "_icsigntest_path", tmp_path / "ICSignTest")
  monkeypatch.setattr(ic, "_icsigntest_log_path", tmp_path / "ICSignTest.log")
  return tmp_path / "ICSignTest", tmp_path / "ICSignTest.log"


def test_sign_test_off_by_default(tmp_path, monkeypatch):
  f, _ = sign_env(tmp_path, monkeypatch)
  assert not ic.ic_sign_test_enabled()
  for w in ("0", "off", "", "yes"):
    f.write_text(w)
    assert not ic.ic_sign_test_enabled(), w
  for w in ("1", "true", "ON\n"):
    f.write_text(w)
    assert ic.ic_sign_test_enabled(), w
  f.unlink()
  t = ic.IcSignTest()
  assert t.update(10.0, True) is None


def run_sign(t, start, seconds, parked=True):
  out = []
  n = int(round(seconds * 100))
  for i in range(n):
    r = t.update(start + i * 0.01, parked)
    if r:
      out += [(start + i * 0.01, d) for _, d in r]
  return out


def test_sign_test_parked_cycle_steps_and_logs(tmp_path, monkeypatch):
  f, log = sign_env(tmp_path, monkeypatch)
  f.write_text("1")
  t = ic.IcSignTest()
  frames = run_sign(t, 100.0, ic.SIGN_STEP_S * len(ic.SIGN_TEST_STEPS))
  assert all(dbc_decode_sign(d)["mux"] == 4 for _, d in frames)
  order = []
  for _, d in frames:
    if not order or order[-1] != d:
      order.append(d)
  assert order == [s[2] for s in ic.SIGN_TEST_STEPS]
  # about 33 Hz
  assert abs(len(frames) - ic.SIGN_STEP_S * len(ic.SIGN_TEST_STEPS) * 100 / 3) <= 2
  lines = log.read_text().splitlines()
  assert "started" in lines[0]
  steps = [ln for ln in lines if " raw_hex=" in ln]
  assert len(steps) == len(ic.SIGN_TEST_STEPS)
  assert "mux4_type=0:STOP_SIGN" in steps[1] and "raw_hex=" in steps[1]


def test_sign_test_only_in_park_and_stops_when_file_removed(tmp_path, monkeypatch):
  f, log = sign_env(tmp_path, monkeypatch)
  f.write_text("1")
  t = ic.IcSignTest()
  assert run_sign(t, 10.0, 1.0, parked=False) == []
  assert t.update(11.0, False) is None
  assert run_sign(t, 12.0, 1.0, parked=True)
  # leaving Park hands back to the normal object frames
  assert t.update(13.1, False) is None
  assert "not in Park" in log.read_text()
  assert run_sign(t, 14.0, 1.0, parked=True)
  f.unlink()
  res = [t.update(15.0 + i * 0.01, True) for i in range(ic.IcSignTest.POLL_FRAMES + 1)]
  assert res[-1] is None
