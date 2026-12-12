# Jetlink (vendored)

The comma-side Python package of Jetlink, copied unmodified from
https://github.com/zoompilot/jetlink at commit d194cb694ab3cb95ef292f64c51272fc666acf77
(v0.10.4 plus later fixes, 2026-12-03). Copyright (c) 2026 Zeph Leggett, MIT License.
The license text is in LICENSE in this folder and has to stay with the code.

Only the jetlink/ package is vendored, which is what a comma needs to run it. The
server, the Mac, iPhone and Android apps, the installer, the docs and Jetlink's own
tests stay upstream. To update, replace this folder from a newer upstream release and
run the Jetlink adapter checks (openpilot/selfdrive/test/test_jetlink_adapter.py).
