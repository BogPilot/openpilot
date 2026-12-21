"""BogPilot Log Upload: opt-in, driver-picked upload of cleaned logs to the BogPilot log server.

Off by default. Nothing is uploaded unless the user turns on Developer > BogPilot Log Upload, links the device with a
one-time invite code and presses Upload for a chosen item. Runs only while the car is off (offroad), on Wi-Fi.
Independent of comma connect: its own switch, its own server, never the comma uploader's NoUploads settings or comma pairing.

Layout (see docs/tesla/DIVERGENCES_log_upload.md):
  common.py     paths, settings flag, drive/segment lister, request/status files. No network.
  client.py     the ONLY module of this feature that opens network connections (one allowed HTTPS host).
  scrub.py      on-device PII scrub of rlogs (vendored BogPilot sanitizer) and of error-log text. No network.
  uploaderd.py  the manager process "bogpilot_log_uploadd" (offroad only, nice 19).
"""
