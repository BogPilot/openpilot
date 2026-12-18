# Vendored rlog cleaner

`sanitize_rlog.py` and `uds_filter.py` are copied from the BogPilot debug upload site's local tool at version 1.78.3
(the rules the tester upload site uses), so the device removes exactly the same personal data as that tool.

Device adaptations, nothing else changed (the denylists and the self-check are the site's):
- `uds_filter` is imported by package path (`openpilot.system.bogpilot.log_upload.sanitizer.uds_filter`).
- `run_one(..., schema=...)`: the device cleans with its own build's cereal schema instead of probing the bundled
  0.9.7 / 0.11.2 copies.

1.78.x changes over the first copy (1.1.0-uds): CAN rules keep 0x318 with its date/time bits cleared and withhold
0x2B9 only off buses 0 and 2 (so carState stays valid on replay), driverMonitoringState kept, binary param values
kept intact with harvested values overwritten in place, liveLocationKalman / livePose kept with a fixed position,
Wi-Fi network names removed, and the 0.11 CanData busTime write fallback.
