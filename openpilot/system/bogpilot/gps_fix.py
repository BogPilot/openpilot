"""Usable-GPS-fix test shared by the mapd position feed (osm/gps_feed.py, which the Mapbox filler also uses) and the
no-GPS icon (selfdrive/ui/onroad/bogpilot/no_gps_indicator.py), so the two cannot drift apart.

A fix is usable with the fix flag set, a finite position that is not 0/0, and a horizontal accuracy within
MAX_HORIZONTAL_ACCURACY_M. One exception: qcomgpsd (the comma 3X modem receiver, stock 0.11.2) never fills
horizontalAccuracy, so every fix it sends carries 0.0. On a qcomdiag fix 0.0 means "not reported", and the fix is judged
on its fix flag and position alone (qcomgpsd already sends hasFix false for a report whose vertical value is clipped at
500). A u-blox fix (ubloxd) reports a real accuracy, so 0.0 or anything over the limit is still refused there.

Pure (math only): the UI and the osm package both import it.
"""
from __future__ import annotations

import math

MAX_HORIZONTAL_ACCURACY_M = 30.0
GPS_STALE_S = 3.0            # shared freshness window for gps_feed, mapd v2 MapdOutReader, and no-GPS icon
QCOM_SOURCE = "qcomdiag"     # GpsLocationData.SensorSource of qcomgpsd's gpsLocation


def _finite(x):
  try:
    x = float(x)
  except (TypeError, ValueError):
    return None
  return x if math.isfinite(x) else None


def accuracy_not_reported(h_acc, source) -> bool:
  """True for a qcomdiag fix whose horizontalAccuracy is the unset 0.0."""
  return str(source) == QCOM_SOURCE and _finite(h_acc) == 0.0


def position_usable(has_fix, lat, lon, h_acc, source=None) -> bool:
  if not has_fix:
    return False
  lat, lon, acc = _finite(lat), _finite(lon), _finite(h_acc)
  if lat is None or lon is None or acc is None:
    return False
  if abs(lat) > 90.0 or abs(lon) > 180.0 or (lat == 0.0 and lon == 0.0):
    return False
  if accuracy_not_reported(acc, source):
    return True
  return 0.0 < acc <= MAX_HORIZONTAL_ACCURACY_M
