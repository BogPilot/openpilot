# bogpilot OSM Map Data (mapd)

Map data for the Speed Limit Controller (Map Data source) and for Curve Speed Control. **On a device, the `bogpilot_mapd`
process runs** when the Speed Limit Controller is on (its default), or Curve Speed Control and Map Curve Speed are both
on (also their defaults), and at least one map region is selected
(`MapsSelected`, picked on the Maps page under BogPilot > Navigation > Maps). It then installs the pinned,
sha256-verified mapd binary if it is missing and runs it (`supervisor.py`, `ACTIVATION_POLICY = "default_on"`).
mapd v2 is the engine in use; the planner reads its map speed limits and curve data through `consumer.py`. The curve
lookahead follows only the current road (`junction_next_way.py`). Offline tile parsing and that junction correction run
in a separate non-real-time worker process (`tile_worker.py`), not in the planner. The Tesla GPS is the primary position
when fresh; the comma GPS is a sanity check and the fallback (`../car_gps_blend.py`). With no
region selected, the process does not start. The older `Phase3MapDataEnabled` marker is only needed by the earlier
"adoption" mode, which is not the default.

The table below lists the original modules; later modules in this folder (`mapd_v2.py`, `cell_fetch.py`,
`consumer.py`, `map_data_controller.py` and others) add mapd v2, the planner inputs and the Maps page.

| module | role |
|---|---|
| `mapd_manifest.json` | pins mapd v1.12.0 (what 0.9.7 ran): sha256, size, source tag/commit, MIT |
| `installer.py` | hash-verified install of that binary (0.9.7 downloaded "latest" and ran it) |
| `storage.py` | `/data/media/0/osm` layout, size, free-space reserve, guarded remove/reset |
| `regions.py` | nation/state catalog (mapd bounding boxes + 0.9.7 grouping), `MapsSelected`, 2x2-degree cell/size estimate |
| `downloads.py` | 0.9.7 schedule (Manually/Weekly Sunday/Monthly 1st), start/cancel/progress/completion |
| `gps_feed.py` | gpsLocation -> `LastGPSPosition` JSON for mapd (0.9.7 used liveLocationKalman, absent in 0.11.2) |
| `map_data.py` | validated reader of `MapSpeedLimit`/`NextMapSpeedLimit` + 0.9.7 lookahead swap |
| `memparams.py` | mapd's `/dev/shm/params/d` files (fixed key set) |
| `supervisor.py` | process entry: runs the verified binary with backoff and feeds GPS |

Licenses: mapd and the region boxes are MIT (Copyright 2023 Jacob Pfeifer, see `LICENSE.mapd`); the region grouping is from
BogPilot (MIT). Map data is OpenStreetMap-derived (ODbL): the UI must show "(c) OpenStreetMap contributors".
`catalog/*.json` are byte-copies from mapd tag v1.12.0.
