"""comma 4 (mici): onroad driver camera shown while reversing.

Reuses the mici cabin camera dialog drawing (camera, face box, driver monitoring icon) without its manual-preview
side effects: no IsDriverViewEnabled write, no selfdriveState publish (so no alert sound), no awareness text, no
pop-on-tap. Shown by bogpilot.reverse_camera's controller from MiciMainLayout, like the comma 3X view in layouts/main.py.
"""
from openpilot.selfdrive.ui.mici.onroad.cabin_camera_dialog import BaseCabinCameraDialog
from openpilot.system.ui.widgets import Widget


class MiciReverseDriverCameraView(BaseCabinCameraDialog):
  def show_event(self):
    Widget.show_event(self)   # deliberately not BaseCabinCameraDialog.show_event (it writes IsDriverViewEnabled and makes a PubMaster)

  def hide_event(self):
    Widget.hide_event(self)

  def _handle_mouse_release(self, _):
    pass  # touches are ignored while the reverse view is up (as on the comma 3X)

  def _render_dm_alerts(self, rect):
    pass  # the preview's awareness text and alert-sound publish are for the manual driver view only

  def _draw_eyes(self, rect, driver_data):
    pass  # the eye/sunglasses icons are sized for the manual preview and would crowd the small screen
