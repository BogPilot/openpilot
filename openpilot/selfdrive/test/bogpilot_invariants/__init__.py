"""BogPilot safety invariant test suite for bp-alpha-csc.

Each test enforces one standing safety or behavior rule. Known regressions on the
base commit carry @pytest.mark.xfail(strict=True, reason=...) so they flip to
required-pass as soon as their fix lands.
"""
