"""BogPilot safety invariant test suite.

Each test enforces one standing safety or behavior rule. Every invariant is
required to pass; a known regression is marked @pytest.mark.xfail(strict=True,
reason=...) only while its fix is still outstanding.
"""
