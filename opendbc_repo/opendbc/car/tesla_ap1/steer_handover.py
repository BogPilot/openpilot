"""AP1 steering handover window, for the steer saturation check only.

After a driver override (hso.Ap1DriverYield: the quiet-hands wait), on engage or any other resume from the measured
wheel (the 30-frame measured-angle soft-start), and while the engage ramp (engage_ramp.Ap1EngageSteerRamp) blends to
the planner angle, CarController deliberately sends an angle that differs from the plan. openpilot's angle saturation
check compares the plan with carOutput, so it counted that deliberate hold as "limited by safety" and could raise
"Turn Exceeds Steering Limit" on an easy corner right after the driver let go.

Ap1SteerHandover is true for those three phases and HANDOVER_TAIL_S after the last of them, so the wheel can settle on
the plan. controlsd skips the saturation count while it is true (carState.bogpilot.ap1SteerHandover). Nothing here
changes what is sent to the car: no CAN, rate limit, angle limit or panda change. A real saturation (the plan stays out
of reach after the window) still counts from the end of the window with the unchanged steerLimitTimer.
"""

AP1_CONTROL_HZ = 100           # CarController step rate (DT_CTRL)
HANDOVER_TAIL_S = 0.5
HANDOVER_TAIL_FRAMES = int(round(HANDOVER_TAIL_S * AP1_CONTROL_HZ))


class Ap1SteerHandover:
  def __init__(self):
    self.active = False
    self.tail = 0

  def update(self, lat_session: bool, driver_yield: bool, soft_start: bool, ramp_active: bool) -> bool:
    """One call per CarController step. lat_session: openpilot steering session (engaged or Always On Lateral)."""
    if not lat_session:
      self.active = False
      self.tail = 0
    elif driver_yield or soft_start or ramp_active:
      self.active = True
      self.tail = HANDOVER_TAIL_FRAMES
    elif self.tail > 0:
      self.tail -= 1
      self.active = True
    else:
      self.active = False
    return self.active
