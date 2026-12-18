"""BogPilot 0.9.7 compatibility: 0.11.2 moved panda safety under opendbc.safety.
On 0.9.7 the safety code lives in panda/board/safety, so this package only hosts the
test shims used by the ported legacy Tesla safety tests."""
DLC_TO_LEN = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]
LEN_TO_DLC = {length: dlc for (dlc, length) in enumerate(DLC_TO_LEN)}
