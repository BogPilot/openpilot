"""Pre-AP card step constants.

The 10 Hz OnroadDistanceButtonPressed snapshot that lived here (07e8bd68f, 92aa9ee1f) is gone: the on-screen personality
button now reaches card as a bogpilotUIEvent message (ui_events.py), so there is no Params read for it at any rate.
"""


# How often card's 10 Hz params thread re-reads the Pre-AP engage-set toggles (PreapEngageSetLimit.refresh).
# Not in the 100 Hz step: that read is a few dozen params and used to land on the engage frame.
PREAP_ENGAGE_SET_REFRESH_S = 1.0
