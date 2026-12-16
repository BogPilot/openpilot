import numpy as np
import raylib_nb as rl
from openpilot.cereal import log
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.selfdrive.ui import UI_BORDER_SIZE
from openpilot.selfdrive.ui.ui_state import ui_state, UIStatus
from openpilot.selfdrive.ui.onroad.driver_state import DriverStateRenderer
from openpilot.selfdrive.ui.onroad.cameraview import CameraView
from openpilot.system.ui.lib.application import gui_app
from openpilot.common.transformations.camera import DEVICE_CAMERAS, DeviceCameraConfig, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from openpilot.selfdrive.ui.onroad.bogpilot.bogpilot_hud import BogPilotHudRenderer
from openpilot.selfdrive.ui.onroad.bogpilot.bogpilot_model import BogPilotModelRenderer
from openpilot.selfdrive.ui.onroad.bogpilot.hud_compose import HudComposer, make_alert_renderer
from openpilot.selfdrive.ui.onroad.bogpilot.confidence_ball import ConfidenceBallRenderer
from openpilot.selfdrive.ui.bogpilot import camera_view
from openpilot.selfdrive.ui.bogpilot.experimental_flag import experimental_mode

OpState = log.SelfdriveState.OpenpilotState
CALIBRATED = log.ExtrinsicsCalibration.Status.calibrated
NARROW_ROAD_CAM = VisionStreamType.VISION_STREAM_NARROW_ROAD
WIDE_CAM = VisionStreamType.VISION_STREAM_WIDE_ROAD
DEFAULT_DEVICE_CAMERA = DEVICE_CAMERAS["tici", "ar0231"]

BORDER_COLORS = {
  UIStatus.DISENGAGED: rl.Color(0x12, 0x28, 0x39, 0xFF),  # Blue for disengaged state
  UIStatus.OVERRIDE: rl.Color(0x89, 0x92, 0x8D, 0xFF),  # Gray for override state
  UIStatus.ENGAGED: rl.Color(0x16, 0x7F, 0x40, 0xFF),  # Green for engaged state
}

WIDE_CAM_MAX_SPEED = 5.0  # m/s (11 mph)
ROAD_CAM_MIN_SPEED = 10.0  # m/s (22 mph)
INF_POINT = np.array([1000.0, 0.0, 0.0])


class AugmentedRoadView(CameraView):
  def __init__(self, stream_type: VisionStreamType = VisionStreamType.VISION_STREAM_NARROW_ROAD):
    super().__init__("camerad", stream_type)
    self._set_placeholder_color(BORDER_COLORS[UIStatus.DISENGAGED])

    self.device_camera: DeviceCameraConfig | None = None
    self.view_from_calib = view_frame_from_device_frame.copy()
    self.view_from_wide_calib = view_frame_from_device_frame.copy()

    self._matrix_cache_key = (0, 0.0, 0.0, stream_type)
    self._cached_matrix: np.ndarray | None = None
    self._content_rect = rl.Rectangle()

    self.model_renderer = BogPilotModelRenderer()
    self._hud_renderer = BogPilotHudRenderer()
    self.alert_renderer = make_alert_renderer()   # stock AlertRenderer unless the redesign banner module is present
    self.driver_state_renderer = DriverStateRenderer()
    self._hud_compose = HudComposer(self.model_renderer, self._hud_renderer, self.alert_renderer, self.driver_state_renderer)
    # BogPilot 0.9.7 confidence ball (Appearance > Confidence Ball). Not a Widget: it never receives touch input.
    self._confidence_ball = ConfidenceBallRenderer()
    self._hud_compose.extra_keepouts = self._confidence_ball.keepouts   # lead boxes / labels stay out of the ball strip

  def _render(self, rect):
    # Only render when system is started to avoid invalid data access
    if not ui_state.started:
      return

    self._switch_stream_if_needed(ui_state.sm)

    # Update calibration before rendering
    self._update_calibration()

    # Create inner content area with border padding
    self._content_rect = rl.Rectangle(
      rect.x + UI_BORDER_SIZE,
      rect.y + UI_BORDER_SIZE,
      rect.width - 2 * UI_BORDER_SIZE,
      rect.height - 2 * UI_BORDER_SIZE,
    )

    # Alert last: arm the frame so the composer leaves the alert (and, with RedesignUI off, the stock driver monitor
    # after it) to render_tail(), drawn after the status border and the confidence ball. A full-screen alert (or any
    # error asking) keeps the plain order: alert inside the content scissor, then the border, and no ball.
    self._hud_compose.begin_frame(defer_alert=True)
    full_alert = self._hud_compose.full_alert_pending()

    try:
      # Enable scissor mode to clip all rendering within content rectangle boundaries
      # This creates a rendering viewport that prevents graphics from drawing outside the border
      rl.begin_scissor_mode(
        int(self._content_rect.x),
        int(self._content_rect.y),
        int(self._content_rect.width),
        int(self._content_rect.height)
      )
      try:
        # Render the base camera view
        super()._render(self._content_rect)

        # Draw all UI overlays. RedesignUI off: stock model -> hud -> (alert -> driver_state in the tail).
        # RedesignUI on: model -> lead lock-on -> hud -> labels/personality -> driver monitor -> (alert in the tail).
        self._hud_compose.render(self._content_rect)

        # Custom UI extension point - add custom overlays here
        # Use self._content_rect for positioning within camera bounds
      finally:
        try:
          if full_alert:
            self._hud_compose.render_tail(self._content_rect)
        finally:
          # End clipping region (always, even if a renderer raised)
          rl.end_scissor_mode()

      # Draw colored border based on driving state
      self._draw_border(rect)

      # Confidence ball: rides the left (default) or right edge strip over the border, display only, no input
      if full_alert:
        self._confidence_ball.hide()
      else:
        self._confidence_ball.render(rect, ui_state.started, ui_state.status.name, ui_state.sm, self._flame_sides())
    finally:
      if not full_alert:
        # The deferred tail, last in the frame: alert (stock driver monitor first with RedesignUI on, after it with
        # RedesignUI off). Runs even if anything above raised; exactly one alert per frame (hud_compose counters).
        rl.begin_scissor_mode(
          int(self._content_rect.x),
          int(self._content_rect.y),
          int(self._content_rect.width),
          int(self._content_rect.height)
        )
        try:
          self._hud_compose.render_tail(self._content_rect)
        finally:
          rl.end_scissor_mode()

  def _flame_sides(self):
    """(left, right): a 'Bog to the Future' flame track is burning on that side. The ball then rides the other edge."""
    try:
      trigger = self.model_renderer._flames.trigger
      return bool(trigger.active(0)), bool(trigger.active(1))
    except Exception:
      return False, False

  def _handle_mouse_press(self, mouse_pos):
    # BogPilot: the driving-personality button consumes its own press (no sidebar toggle).
    # A brief release still cycles personalities via handle_press; a 1 s hold toggles Traffic Mode.
    if self._hud_compose.handle_button_press(mouse_pos):
      return
    if not self._hud_renderer.user_interacting() and self._click_callback is not None:
      self._click_callback()

  def _handle_mouse_release(self, mouse_pos):
    if self._hud_compose.handle_button_release(mouse_pos):
      return
    # We only call click callback on press if not interacting with HUD
    pass

  def _draw_border(self, rect: rl.Rectangle):
    rl.draw_rectangle_lines_ex(rect, UI_BORDER_SIZE, rl.BLACK)
    border_roundness = 0.12
    border_color = self._hud_compose.border_color(BORDER_COLORS.get(ui_state.status, BORDER_COLORS[UIStatus.DISENGAGED]))
    border_rect = rl.Rectangle(rect.x + UI_BORDER_SIZE, rect.y + UI_BORDER_SIZE,
                               rect.width - 2 * UI_BORDER_SIZE, rect.height - 2 * UI_BORDER_SIZE)
    rl.draw_rectangle_rounded_lines_ex(border_rect, border_roundness, 10, UI_BORDER_SIZE, border_color)
    # BogPilot: blind-spot side -> that physical half of the border red (daily paintTurnSignalBorder colour,
    # steady). bsm_border() returns None while an LKAS-fault flash / full / critical alert owns the border.
    sides = self._hud_compose.bsm_border()
    if sides:
      half = rect.width / 2
      for i, on in enumerate(sides):
        if on:
          rl.begin_scissor_mode(int(rect.x + i * half), int(rect.y), int(half + (rect.width - 2 * half)), int(rect.height))
          try:
            rl.draw_rectangle_rounded_lines_ex(border_rect, border_roundness, 10, UI_BORDER_SIZE, rl.Color(*self._hud_compose.BSM_BORDER_RGBA))
          finally:
            rl.end_scissor_mode()

  def _camera_view_store(self):
    store = getattr(self, "_cv_store", None)
    if store is None:
      try:
        from openpilot.common.bogpilot_store import ParamStore
        store = self._cv_store = ParamStore(cache_ttl=2.0)
      except Exception:
        return None
    return store

  def _switch_stream_if_needed(self, sm):
    # BogPilot Camera View (Settings > Visuals): Standard / Wide hold one stream; Auto is the upstream 0.11.2 switching below
    view = camera_view.selected_view(self._camera_view_store())
    if view in (camera_view.STANDARD, camera_view.WIDE):
      target = WIDE_CAM if view == camera_view.WIDE and WIDE_CAM in self.available_streams else NARROW_ROAD_CAM
      if self.stream_type != target:
        self.switch_stream(target)
      return
    if experimental_mode(sm['selfdriveState']) and WIDE_CAM in self.available_streams:
      v_ego = sm['carState'].vEgo
      if v_ego < WIDE_CAM_MAX_SPEED:
        target = WIDE_CAM
      elif v_ego > ROAD_CAM_MIN_SPEED:
        target = NARROW_ROAD_CAM
      else:
        # Hysteresis zone - keep current stream
        target = self.stream_type
    else:
      target = NARROW_ROAD_CAM

    if self.stream_type != target:
      self.switch_stream(target)

  def _update_calibration(self):
    # Update device camera if not already set
    sm = ui_state.sm
    if not self.device_camera and sm.seen['narrowRoadCameraState'] and sm.seen['deviceState']:
      self.device_camera = DEVICE_CAMERAS[(str(sm['deviceState'].deviceType), str(sm['narrowRoadCameraState'].sensor))]

    # Check if camera calibration data is available and valid
    if not (sm.updated["extrinsicsCalibration"] and sm.valid['extrinsicsCalibration']):
      return

    calib = sm['extrinsicsCalibration']
    if len(calib.rpyCalib) != 3 or calib.calStatus != CALIBRATED:
      return

    # Update view_from_calib matrix
    device_from_calib = rot_from_euler(calib.rpyCalib)
    self.view_from_calib = view_frame_from_device_frame @ device_from_calib

    # Update wide calibration if available
    if hasattr(calib, 'wideFromDeviceEuler') and len(calib.wideFromDeviceEuler) == 3:
      wide_from_device = rot_from_euler(calib.wideFromDeviceEuler)
      self.view_from_wide_calib = view_frame_from_device_frame @ wide_from_device @ device_from_calib

  def _calc_frame_matrix(self, rect: rl.Rectangle) -> np.ndarray:
    # Check if we can use cached matrix
    cache_key = (
      ui_state.sm.recv_frame['extrinsicsCalibration'],
      self._content_rect.width,
      self._content_rect.height,
      self.stream_type
    )
    if cache_key == self._matrix_cache_key and self._cached_matrix is not None:
      return self._cached_matrix

    # Get camera configuration
    device_camera = self.device_camera or DEFAULT_DEVICE_CAMERA
    is_wide_camera = self.stream_type == WIDE_CAM
    intrinsic = device_camera.wide_road.intrinsics if is_wide_camera else device_camera.narrow_road.intrinsics
    calibration = self.view_from_wide_calib if is_wide_camera else self.view_from_calib
    zoom = 2.0 if is_wide_camera else 1.1

    # Calculate transforms for vanishing point
    calib_transform = intrinsic @ calibration
    kep = calib_transform @ INF_POINT

    # Calculate center points and dimensions
    x, y = self._content_rect.x, self._content_rect.y
    w, h = self._content_rect.width, self._content_rect.height
    cx, cy = intrinsic[0, 2], intrinsic[1, 2]

    # Ensure zoom views the whole area
    zoom = max(zoom, w / (2 * cx), h / (2 * cy))

    # Calculate max allowed offsets with margins
    margin = 5
    max_x_offset = max(0.0, cx * zoom - w / 2 - margin)
    max_y_offset = max(0.0, cy * zoom - h / 2 - margin)

    # Calculate and clamp offsets to prevent out-of-bounds issues
    try:
      if abs(kep[2]) > 1e-6:
        x_offset = np.clip((kep[0] / kep[2] - cx) * zoom, -max_x_offset, max_x_offset)
        y_offset = np.clip((kep[1] / kep[2] - cy) * zoom, -max_y_offset, max_y_offset)
      else:
        x_offset, y_offset = 0, 0
    except (ZeroDivisionError, OverflowError):
      x_offset, y_offset = 0, 0

    # Cache the computed transformation matrix to avoid recalculations
    self._matrix_cache_key = cache_key
    self._cached_matrix = np.array([
      [zoom * 2 * cx / w, 0, -x_offset / w * 2],
      [0, zoom * 2 * cy / h, -y_offset / h * 2],
      [0, 0, 1.0]
    ])

    video_transform = np.array([
      [zoom, 0.0, (w / 2 + x - x_offset) - (cx * zoom)],
      [0.0, zoom, (h / 2 + y - y_offset) - (cy * zoom)],
      [0.0, 0.0, 1.0]
    ])
    self.model_renderer.set_transform(video_transform @ calib_transform)

    return self._cached_matrix


if __name__ == "__main__":
  gui_app.init_window("OnRoad Camera View")
  road_camera_view = AugmentedRoadView(NARROW_ROAD_CAM)
  gui_app.push_widget(road_camera_view)
  print("***press space to switch camera view***")
  try:
    for _ in gui_app.render():
      ui_state.update()
      if rl.is_key_released(rl.KeyboardKey.KEY_SPACE):
        if WIDE_CAM in road_camera_view.available_streams:
          stream = NARROW_ROAD_CAM if road_camera_view.stream_type == WIDE_CAM else WIDE_CAM
          road_camera_view.switch_stream(stream)
  finally:
    road_camera_view.close()
