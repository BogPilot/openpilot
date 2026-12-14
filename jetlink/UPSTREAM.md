# Jetlink (vendored)

The comma-side Python package of Jetlink, copied unmodified from
https://github.com/zoompilot/jetlink at commit 5760e709fe57afedd88711c4698dd639947082f8
(2026-12-11: the v0.11.0 release, tag commit 2a7b0bac, plus one docs-only commit, so jetlink/ is
exactly v0.11.0; jetlink.openpilot API 4). Copyright (c) 2026 Zeph Leggett, MIT License.
The license text is in LICENSE in this folder and has to stay with the code.

Only the jetlink/ package is vendored, which is what a comma needs to run it. The
server, the Mac, iPhone and Android apps, the installer, the docs and Jetlink's own
tests stay upstream. To update, replace this folder from a newer upstream release and
run the Jetlink adapter checks (openpilot/selfdrive/test/test_jetlink_adapter.py).
