"""Jetlink status icon: a jet in a round button, on the comma 3X beside the driver-monitor icon and on the comma 4 above the
no-GPS spot. Hidden while Jetlink is off. Four steps, so the driver can see how far the link has got:
  ENABLED  Jetlink is on in settings but there is no link yet (or it was lost or failed): a slate grey jet, no ring.
  LINKED   the USB link to the Jetlink software on the other side is established and it is getting the big model ready (from
           finding the model through engine ready): a white jet, no ring.
  READY    the big model is ready (waiting for a re-engage to switch to it) or already producing the driving output, with
           openpilot not engaged: a blue jet, no ring.
  DRIVING  the big model is driving with openpilot engaged: a green jet inside a green ring.
In Experimental Mode (selfdriveState.experimentalMode) the two big-model steps have their own look, so Chill and Experimental
read apart at a glance: READY_EXP an orange-yellow jet with no ring (#FFA000), DRIVING_EXP a purple jet inside a
purple ring (the Experimental Mode screen border purple). ENABLED and LINKED are the same in both modes.

Pure logic (no pyray): the painter is redesign.paint_jetlink_icon; the comma 4 spot is c4_layout.jetlink_rect.

Inputs are reads the UI already makes, nothing new is polled:
  - the Jetlink setting: ui_state.jetlink_on, read in the UI's existing params thread with the other settings
  - the link's progress record, ui_state.jetlink_progress: the JetlinkProgress param Jetlink itself publishes for the UI (what its
    join is waiting on, or "ready, re-engage to switch"), read in the same params thread and the same pass as the setting
  - openpilot engaged: ui_state.engaged (selfdriveState.enabled from the same SubMaster, as the status border uses)
  - modelV2.big from the UI's own SubMaster. modeld sets it from the model that produced the frame (the large model only while
    Jetlink is joined and running; False while the link is joining, handed back or dropped)
"""
from __future__ import annotations
from openpilot.selfdrive.ui.bogpilot.experimental_flag import experimental_mode as _ss_experimental

HIDDEN, ENABLED, LINKED, READY, DRIVING = "hidden", "enabled", "linked", "ready", "driving"
READY_EXP, DRIVING_EXP = "ready_exp", "driving_exp"   # READY / DRIVING in Experimental Mode

# What the link's progress record says (JetlinkProgress: {stage, code, ...}, written by Jetlink's join and provisioning run).
# NO_LINK: nothing on the other end yet, or it was just lost: waiting for the host, reconnecting after a lost or lagging link,
#          the comma's own model download, a failed run, or anything this code does not know (never claims a link it cannot see).
# LINK_UP: the link is open and the software is getting its model ready (finding it, uploading, converting, building, loading,
#          warming up, or fetching it itself): the white jet.
# LINK_READY: open and ready, waiting for a window to switch ("re-engage to switch").
NO_LINK, LINK_UP, LINK_READY = 0, 1, 2
READY_CODES = frozenset({"ready_waiting_window"})
LINK_UP_CODES = frozenset({"index_missing", "finding_model", "model_missing", "download", "upload", "patch", "parse", "convert", "compile", "build",
                           "load", "warm", "engine_ready"})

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


def link_level(progress) -> int:
  """NO_LINK, LINK_UP or LINK_READY from Jetlink's progress record (a dict with a 'code', or only a 'stage' for a server's own
  line); anything else is NO_LINK."""
  try:
    key = (progress.get("code") or progress.get("stage")) if isinstance(progress, dict) else None
  except Exception:
    return NO_LINK
  if key in READY_CODES:
    return LINK_READY
  return LINK_UP if key in LINK_UP_CODES else NO_LINK


def icon_state(jetlink_on, big_running, engaged=False, link=NO_LINK, experimental=False) -> str:
  """The step for one frame. The big model producing the frame (modelV2.big) outranks the progress record: it is ready, and
  driving once openpilot is engaged on it. Otherwise the record says how far the link has got. experimental: Experimental
  Mode is on; only the two big-model steps change (READY_EXP, DRIVING_EXP)."""
  if not jetlink_on:
    return HIDDEN
  exp = experimental is True
  if big_running:
    if engaged is True:
      return DRIVING_EXP if exp else DRIVING
    return READY_EXP if exp else READY
  if link == LINK_READY:
    return READY_EXP if exp else READY
  return LINKED if link == LINK_UP else ENABLED


def experimental_mode(ui_state) -> bool:
  """selfdriveState.experimentalMode from the UI's SubMaster (the same source as the steering arc and the purple border).
  Anything odd reads as Chill."""
  try:
    return _ss_experimental(ui_state.sm["selfdriveState"])
  except Exception:
    return False


def openpilot_engaged(ui_state) -> bool:
  """ui_state.engaged (started and selfdriveState.enabled). Anything odd reads as not engaged."""
  try:
    return getattr(ui_state, "engaged", False) is True
  except Exception:
    return False


def read_state(ui_state) -> str:
  """The icon state for this frame from ui_state alone (setting and progress record from its params thread, modelV2 from its
  SubMaster)."""
  try:
    on = getattr(ui_state, "jetlink_on", False) is True
    if not on or not getattr(ui_state, "started", False):
      return HIDDEN
    return icon_state(on, big_model_running(ui_state.sm, ui_state.started_frame), openpilot_engaged(ui_state),
                      link_level(getattr(ui_state, "jetlink_progress", None)), experimental_mode(ui_state))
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
