"""Experimental Mode as selfdriveState reports it, for the UI.

openpilot 1.0 always drives end to end and moved selfdriveState.experimentalMode (field 10) into a "deprecated" group.
BogPilot's planner and selfdrived still have an Experimental Mode (see SIDE_BY_SIDE_PLANNER.md in the merge plan), so
every UI reader goes through here: it reads the top-level field when the schema has one and the deprecated slot
(the same field number, so the same value on the wire) when it does not. No imports, so headless tests can use it.
"""


def experimental_mode(selfdrive_state) -> bool:
  try:
    return bool(selfdrive_state.experimentalMode)
  except AttributeError:
    return bool(selfdrive_state.deprecated.experimentalMode)
