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
