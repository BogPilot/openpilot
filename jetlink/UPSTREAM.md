# Jetlink (vendored)

The comma-side Python package of Jetlink, copied from
https://github.com/zoompilot/jetlink at commit 5760e709fe57afedd88711c4698dd639947082f8
(2026-12-11: the v0.11.0 release, tag commit 2a7b0bac, plus one docs-only commit;
jetlink.openpilot API 4, link protocol 3). Copyright (c) 2026 Zeph Leggett, MIT License.
The license text is in LICENSE in this folder and has to stay with the code.

BogPilot changes on top of v0.11.0 (upstream headers and credits are unchanged):

- openpilot/ahead.py: early warp timing probe window fitted to the camera sensor.
- openpilot/link.py: offline alert when the model list is missing, and fallback to
  the model already loaded on the phone.
- openpilot/status.py: index_missing status code for that alert.
- openpilot/warp.py: reset of the swapped state buffers on hand-back.
- openpilot/stock.py: one shared carState reader, so onroad stays within the
  message queue's 15-reader limit.

Every other file is byte-identical to upstream v0.11.0.

Only the jetlink/ package is vendored, which is what a comma needs to run it. The
server, the Mac, iPhone and Android apps, the installer, the docs and Jetlink's own
tests stay upstream. To update, replace this folder from a newer upstream release,
re-apply the BogPilot changes listed above, and run the Jetlink adapter checks
(openpilot/selfdrive/test/test_jetlink_adapter.py).
