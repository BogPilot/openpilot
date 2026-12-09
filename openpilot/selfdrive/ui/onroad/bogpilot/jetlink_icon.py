"""Jetlink status icon: a jet in a round button, on the comma 3X beside the driver-monitor icon and on the comma 4 above the
no-GPS spot. Hidden while Jetlink is off. ENABLED (dark jet, white outline) while Jetlink is on and the small model is driving.
LINK ACTIVE (mint jet) while the big model is the one producing the driving output. ACTIVE ENGAGED (the mint jet, with a white
border round the button) while the big model is driving and openpilot is engaged.

Pure logic (no pyray): the painter is redesign.paint_jetlink_icon; the comma 4 spot is c4_layout.jetlink_rect.

Inputs are reads the UI already makes, nothing new is polled:
  - the Jetlink setting: ui_state.jetlink_on, read in the UI's existing params thread with the other settings
  - openpilot engaged: ui_state.engaged (selfdriveState.enabled from the same SubMaster, as the status border uses)
  - modelV2.big from the UI's own SubMaster. modeld sets it from the model that produced the frame (the large model only while
    Jetlink is joined and running; False while the link is joining, handed back or dropped)
"""
from __future__ import annotations

HIDDEN, ENABLED, ACTIVE, ACTIVE_ENGAGED = "hidden", "enabled", "active", "active_engaged"

GAP_MARGIN = 8
D_3X = 124            # style.REC_DIAMETER: the same round button size as the record and no-GPS buttons (times the cluster scale)
GAP_3X = 6            # + LABEL_CLEAR_MARGIN (8) = 14 px at full scale: the gap the personality button keeps from the DM icon
GLYPH_FRAC_3X = 0.60  # glyph size inside the disc (comma 4 uses a larger share, c4_layout.JETLINK_GLYPH_FRAC)


def big_model_running(sm, started_frame) -> bool:
  """modelV2.big on a fresh, valid modelV2 of this drive. Anything else (no message yet, stale, an error) is False."""
  try:
    return bool(sm.recv_frame["modelV2"] > started_frame and sm.alive["modelV2"] and sm.valid["modelV2"] and sm["modelV2"].big)
  except (KeyError, AttributeError, TypeError):
    return False


def icon_state(jetlink_on, big_running, engaged=False) -> str:
  if not jetlink_on:
    return HIDDEN
  if not big_running:
    return ENABLED
  return ACTIVE_ENGAGED if engaged is True else ACTIVE


def openpilot_engaged(ui_state) -> bool:
  """ui_state.engaged (started and selfdriveState.enabled). Anything odd reads as not engaged."""
  try:
    return getattr(ui_state, "engaged", False) is True
  except Exception:
    return False


def read_state(ui_state) -> str:
  """The icon state for this frame from ui_state alone (setting from its params thread, modelV2 from its SubMaster)."""
  try:
    on = getattr(ui_state, "jetlink_on", False) is True
    if not on or not getattr(ui_state, "started", False):
      return HIDDEN
    return icon_state(on, big_model_running(ui_state.sm, ui_state.started_frame), openpilot_engaged(ui_state))
  except Exception:
    return HIDDEN


def rect_beside_dm(dm_x, dm_y, dm_w, dm_h, rhd, scale=1.0):
  """(x, y, w, h) of the icon beside the driver-monitor icon rect, on the DM's row and mirrored for a right-hand drive car.
  With the personality button on the DM rect is already shifted toward the centre, so the icon follows it."""
  d = D_3X * scale
  gap = GAP_3X * scale + GAP_MARGIN
  cy = dm_y + dm_h / 2
  x = dm_x - gap - d if rhd else dm_x + dm_w + gap
  return (x, cy - d / 2, d, d)
