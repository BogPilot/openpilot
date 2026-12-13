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

