from openpilot.selfdrive.car.tesla.compat097 import RadarDataView097
"""AP1 Bosch radar (bus 1, tesla_radar_bosch_generated). 32 points, trigger 0x36e."""
from openpilot.selfdrive.car.tesla.compat097 import CANParser
from openpilot.selfdrive.car.tesla.compat097 import Bus, structs
from openpilot.selfdrive.car import carlog
from openpilot.selfdrive.car.interfaces import RadarInterfaceBase
from openpilot.selfdrive.car.tesla.preap import params as preap_params
from openpilot.selfdrive.car.tesla.preap.panda_link import GTW_ECHO_ADDRS, GTW_ECHO_SRC
from openpilot.selfdrive.car.tesla.preap.radar_valid import RadarValidGate
from openpilot.selfdrive.car.tesla.preap_radar_filters import bosch_point_valid
from openpilot.selfdrive.car.tesla.safety_flags import FLAG_TESLA_PREAP_RADAR_EMULATION
from openpilot.selfdrive.car.tesla.values import CANBUS, DBC, is_preap

PREAP_STATUS_S = 5.0

NUM_POINTS = 32
TRIGGER_MSG = 878  # RadarPoint31_B
# Pre-AP retrofit: card calls update() at 100 Hz and the radar cycles at the measured
# 7.4-12.6 Hz, depending on track count.
# - Silent radar (its trigger message has never arrived since card started): harmless, as NAP
#   (opendbc/car/tesla/radar_interface.py:176-177 @ opendbc 508d26fcb returns before any error).
#   It publishes an empty RadarData with no errors at 20 Hz (the RadarInterfaceBase rate), so radard
#   keeps radarState valid on camera leads: no canError, commIssue, radarFault or radarTempUnavailable.
# - After the trigger has arrived, no radar cycle for 0.5 s: advisory, as NAP (radar_interface.py:176-177 @ 508d26fcb: no
#   trigger, nothing published, no error). The tracks are dropped, an empty error-free RadarData goes out at 20 Hz (camera
#   leads) and the radar reads not VALID, so card raises the one warning. Frames coming back recover through the radar-valid
#   gate. A radar parser that goes invalid while frames still arrive sets errors.canError (NAP radar_interface.py:190-191),
#   which selfdrived maps to radarDataInvalid on Pre-AP only after PREAP_PARSER_GRACE_S.
PREAP_MISSING_RADAR_FRAMES = 50
PREAP_MISSING_RADAR_PUBLISH_DIV = 5
# Pre-AP only. CANParser.can_valid (opendbc/can/parser.py:185-199) is false until every checked message has a
# timestamp (MessageState.valid, :92-99). TeslaRadarSguInfo is 10 Hz and the 64 RadarPoint A/B messages are listed
# at 16 Hz, so the first trigger cycle (and the first cycle after a silence) often has can_valid false for one
# published RadarData. 0.25 s is one SGU period plus one slow radar cycle (~0.14 s) with margin, under 1 s.
# After the grace, an invalid parser while frames still arrive still sets canError. The silence path (empty
# error-free RadarData) never sets an error and does not start this grace.
PREAP_PARSER_GRACE_S = 0.25


def get_radar_can_parser(CP):
  if CP.radarUnavailable or Bus.radar not in DBC[CP.carFingerprint]:
    return None
  messages = [('TeslaRadarSguInfo', 10)]
  if is_preap(CP.carFingerprint):
    # 0x501 alert matrix for the Pre-AP radar-valid gate (preap/radar_valid.py), ~1 Hz; never part of can_valid (nan = no alive check)
    messages.append(('TeslaRadarAlertMatrix', float('nan')))
  for i in range(NUM_POINTS):
    messages.extend([(f'RadarPoint{i}_A', 16), (f'RadarPoint{i}_B', 16)])
  # CANBUS.radar is bus 1. 0x32e / 0x33e on this bus are RadarPoint10_A /
  # RadarPoint15_B (8 bytes, measured 7.4-12.6 Hz depending on track count;
  # the parser still lists 16 Hz so the 0.625 s point timeout is unchanged).
  # The same IDs on the chassis bus (bus 0)
  # are 5-byte park-assist frames (front / rear corner ultrasonics at 4 Hz,
  # 255 = no reading). CANParser skips src != self.bus, and the Pre-AP panda
  # has disable_forwarding, so those chassis frames never reach this parser.
  # Never filter by CAN ID alone: that would drop a real radar track.
  return CANParser(DBC[CP.carFingerprint][Bus.radar], messages, CANBUS.radar)


def _radar_view(rd):
  return None if rd is None else RadarDataView097(rd)


class RadarInterface(RadarInterfaceBase):
  def __init__(self, CP):
    super().__init__(CP)
    self.CP = CP
    self.num_points = NUM_POINTS
    self.trigger_msg = TRIGGER_MSG
    self.rcp = get_radar_can_parser(CP)
    self.updated_messages = set()
    self.track_id = 0
    self.preap = is_preap(CP.carFingerprint)
    self.frames_without_radar = 0
    # Pre-AP radar-valid filter (preap/radar_valid.py), advisory only (NAP / Tinkla: radar health is not an engage gate): no radar
    # points reach radard until the radar is VALID (accepted its config and tracks moving objects), and none while a fault (starved /
    # rejected ITC, 0x501 alerts, a frozen table, HWFail, no gateway echo) is active. Speed control then runs on camera leads and
    # card raises the one warning (carState.bogpilot.preapRadarNotReady). Never a no-entry, soft disable or disengage.
    self.preap_gate = None
    # Pre-AP mounting corrections (preap/params.py RADAR_FLIP / RADAR_OFFSET), read once at start. AP1 never reads them.
    self.preap_flip = False
    self.preap_offset = 0.0
    self.preap_radar_valid = True
    self.preap_radar_spoke = False     # the trigger message has arrived at least once since card started
    self.preap_v_ego = 0.0             # card.py sets it each step (for the gate's late label only)
    self._preap_steps = 0
    self._preap_grace_until = None     # Pre-AP first-contact / resume grace end time (CAN seconds), or None
    self._preap_parser_seen_valid = False  # Pre-AP: resume grace only after the parser has been valid again
    if self.preap and self.rcp is not None:
      configs = list(getattr(CP, "safetyConfigs", None) or [])
      param = int(configs[-1].safetyParam) if configs else 0
      self.preap_gate = RadarValidGate(bool(param & FLAG_TESLA_PREAP_RADAR_EMULATION))
      self.preap_radar_valid = False
      self.preap_flip = preap_params.get_bool(preap_params.PreApParamKeys.RADAR_FLIP)
      self.preap_offset = preap_params.radar_offset_m()

  def _preap_status_line(self, now: float, n_points: int) -> None:
    """Log-only radar status line (no UI, no control): every STATUS_S and on every change of echoed / pending / valid / fault."""
    st = self.preap_gate.status()
    # bits and itc_state are part of the key so a change of WHICH 0x501 bit is set, or of the ITC code, is logged at
    # once instead of waiting for the next PREAP_STATUS_S line. Neither carries a VIN or any other identifier.
    key = (st["echoed"], st["pending"], st["valid"], st["fault"], st["late"], st["bits"], st["itc_state"])
    last_t, last_key = getattr(self, "_preap_status", (None, None))
    if last_t is None or key != last_key or now - last_t >= PREAP_STATUS_S:
      carlog.info(f"preap radar: echoed={int(st['echoed'])} pending={int(st['pending'])} valid={int(st['valid'])} "
                  f"fault={st['fault']} bits={st['bits']} late={int(st['late'])} itc={st['itc']}({st['itc_state']}) "
                  f"camera_lead={int(not st['valid'])} points={n_points} faults={st['faults']}")
      self._preap_status = (now, key)

  def _preap_gate_step(self, can_strings, vls) -> float:
    """Feed the gate this step's echoes and 0x501; returns its time (CAN log time, else 10 ms steps)."""
    self._preap_steps += 1
    now = None
    for pkt in can_strings or ():
      if isinstance(pkt, tuple) and len(pkt) == 2:
        nanos, msgs = pkt
        if nanos:
          now = float(nanos) * 1e-9
        if any(src == GTW_ECHO_SRC and addr in GTW_ECHO_ADDRS for addr, _, src in msgs):
          self.preap_gate.on_echo(now if now is not None else self._preap_steps * 0.01)
    now = now if now is not None else self._preap_steps * 0.01
    self.preap_gate.on_ego(now, self.preap_v_ego)
    if 1281 in vls:
      self.preap_gate.on_alert_matrix(now, self.rcp.vl['TeslaRadarAlertMatrix'])
    return now

  def _can_now(self, can_strings) -> float:
    """CAN time in seconds from the last timestamp in this step, else 10 ms steps."""
    now = None
    for pkt in can_strings or ():
      if isinstance(pkt, tuple) and len(pkt) >= 1 and pkt[0]:
        now = float(pkt[0]) * 1e-9
    return now if now is not None else self._preap_steps * 0.01

  def _preap_is_resume(self) -> bool:
    # Resume only after a real silence. The trigger (0x36E) arrives every 70-100 ms
    # (about 16 Hz) while card calls update() at 100 Hz, so frames_without_radar is
    # routinely 5-10 between healthy cycles. Treating any value > 0 as a resume
    # re-armed the 0.25 s grace on almost every cycle, and a dropped SGU (0x301)
    # never raised canError. Use the same threshold as the advisory silence path:
    # PREAP_MISSING_RADAR_FRAMES (50 steps at 100 Hz = 0.5 s). Re-arm only after
    # the parser has been valid again, so a still-invalid parser cannot hide behind
    # a later silence.
    return (self.preap and self.preap_radar_spoke
            and self.frames_without_radar >= PREAP_MISSING_RADAR_FRAMES
            and self._preap_parser_seen_valid)

  def _radar_bus_has_frames(self, can_strings) -> bool:
    """True if this step's CAN packets hold a radar message the parser reads (its bus and one of its addresses).
    Same input forms as CANParser.update. Other traffic on the radar bus (bus 1 carries chassis frames every step) does not count."""
    if not can_strings:
      return False
    if not isinstance(can_strings[0], list | tuple):
      can_strings = [can_strings]
    bus = self.rcp.bus
    addrs = self.rcp.addresses
    for entry in can_strings:
      for address, _, src in entry[1]:
        if src == bus and address in addrs:
          return True
    return False

  def update(self, can_strings):

    if self.rcp is None:
      return _radar_view(super().update(None))

    if self._radar_bus_has_frames(can_strings):
      vls = self.rcp.update(can_strings)
      self.updated_messages.update(vls)
    else:
      # No radar message this step (they come in about 1 step in 3 at 100 Hz): skip the parser. CANParser.update would
      # parse nothing, only clear every vl_all list (777 signals) and move its clock (_last_update_nanos, and last_nonempty_nanos
      # for the other bus 1 traffic). vl and the message timestamps stay as they are. The clock is read only by can_valid /
      # bus_timeout, which run only on trigger steps, right after an update that sets both to that step's time, so canError,
      # radarFault and the point timeouts come out the same and at the same step. Nothing reads this parser's vl_all.
      vls = set()
    gate_now = None
    if self.preap_gate is not None:
      gate_now = self._preap_gate_step(can_strings, vls)
    if self.trigger_msg not in self.updated_messages:
      if self.preap_gate is not None:
        self.preap_radar_valid = self.preap_gate.update(gate_now)
      if self.preap and not self.preap_radar_spoke:
        return _radar_view(super().update(None))      # silent radar: empty, error-free RadarData at 20 Hz (camera leads), as NAP :176-177
      if self.preap:
        self.frames_without_radar += 1
        if self.frames_without_radar >= PREAP_MISSING_RADAR_FRAMES:
          self.preap_radar_valid = False   # the one warning (card), no error: a radar that stops is advisory, as NAP :176-177
          if self.frames_without_radar % PREAP_MISSING_RADAR_PUBLISH_DIV == 0:
            self.pts.clear()               # no stale tracks survive a radar dropout: radard runs on camera leads
            return _radar_view(structs.RadarData.new_message())     # error-free: never canError / radarDataInvalid on the silence path
      return None
    now = gate_now if gate_now is not None else self._can_now(can_strings)
    first_contact = self.preap and not self.preap_radar_spoke
    resume = self._preap_is_resume()
    if first_contact or resume:
      self._preap_grace_until = now + PREAP_PARSER_GRACE_S
      if resume:
        self._preap_parser_seen_valid = False
    self.frames_without_radar = 0
    self.preap_radar_spoke = True

    ret = structs.RadarData.new_message()
    in_grace = self.preap and self._preap_grace_until is not None and now < self._preap_grace_until
    if self.rcp.can_valid:
      self._preap_parser_seen_valid = True
    radar_can_error = False
    if not self.rcp.can_valid:
      # Pre-AP only: skip canError during first-contact / resume grace. After the grace, an invalid
      # parser while frames arrive still sets canError. AP1 is unchanged (no grace). The silence
      # path above never sets an error and does not invalidate radarState.
      if not in_grace:
        radar_can_error = True

    radar_status = self.rcp.vl['TeslaRadarSguInfo']
    if self.preap:
      # Retrofit: only a hardware failure faults (Tinkla: "ignore RADC_SGUFail on PREAP MODEL S due to retrofit"; NAP ignores SGUFail
      # too, opendbc/car/tesla/radar_interface.py:203-210 @ opendbc 508d26fcb). SensorDirty is ignored here, a divergence
      # (docs/tesla/DIVERGENCES.md, radar status faults): NAP sets radarUnavailableTemporary on it (radar_interface.py:215-216 @
      # 508d26fcb) and Tinkla faults on it unless behind the nosecone (selfdrive/car/tesla/radar_interface.py:89-111@501c7de).
      # HWFail faults unless Ignore radar HWFail is on (default off; NAP NAPRadarIgnoreHwFail, radar_interface.py:186-187,211 @
      # 508d26fcb, re-read every cycle). Then it is advisory only: the gate below still sees HWFail (F4), keeps the points out of
      # radard and card raises the one warning.
      fault = radar_status['RADC_HWFail'] and not preap_params.get_bool(preap_params.PreApParamKeys.RADAR_IGNORE_HW_FAIL)
    else:
      fault = radar_status['RADC_HWFail'] or radar_status['RADC_SGUFail'] or radar_status['RADC_SensorDirty']
    if fault:
      pass  # recorded below as the 0.9.7 error name 'fault'

    for i in range(self.num_points):
      msg_a = self.rcp.vl[f'RadarPoint{i}_A']
      msg_b = self.rcp.vl[f'RadarPoint{i}_B']
      if msg_a['Index'] != msg_b['Index2']:
        continue
      if not msg_a['Tracked']:
        if i in self.pts:
          del self.pts[i]
        continue
      if self.preap and not bosch_point_valid(msg_a['LongDist'], msg_a['ProbExist']):
        # Pre-AP: LongDist <= 0 or > 250 m or ProbExist < 50 %. Tinkla selfdrive/car/tesla/radar_interface.py:129-135 @ 501c7de,
        # NAP opendbc/car/tesla/radar_interface.py:105-109 @ cc39c7fa (both on every Bosch car; AP1 keeps every point here).
        if i in self.pts:
          del self.pts[i]
        continue
      if i not in self.pts:
        self.pts[i] = structs.RadarData.RadarPoint.new_message()
        self.pts[i].trackId = self.track_id
        self.track_id += 1
      self.pts[i].dRel = msg_a['LongDist']
      self.pts[i].yRel = msg_a['LatDist']
      if self.preap and (self.preap_flip or self.preap_offset):
        # Pre-AP mounting corrections, Tinkla radar_interface.py:145-151 @501c7de (offset first, then the flip, same order). Both default
        # off: the branch is skipped and yRel is exactly as before. Tinkla also negates yvRel; RadarPoint here only has it in the
        # deprecated group and nothing reads it (this port never fills it in), so there is no lateral speed to flip.
        self.pts[i].yRel += self.preap_offset
        if self.preap_flip:
          self.pts[i].yRel = -self.pts[i].yRel
      self.pts[i].vRel = msg_a['LongSpeed']

    ret.points = list(self.pts.values())
    # Pre-AP: do not feed radard from an untrusted parser during first-contact / resume grace.
    if self.preap and in_grace and not self.rcp.can_valid:
      ret.points = []
    if self.preap_gate is not None:
      self.preap_gate.on_sgu(gate_now, int(radar_status['RADC_SGU_ITC']), bool(radar_status['RADC_SGUFail']),
                             bool(radar_status['RADC_HWFail']), bool(radar_status['RADC_SensorDirty']))
      self.preap_gate.on_points(gate_now, {i: (p.dRel, p.yRel, p.vRel) for i, p in self.pts.items()})
      self.preap_radar_valid = self.preap_gate.update(gate_now)
      self._preap_status_line(gate_now, len(ret.points))
      if not self.preap_radar_valid:
        ret.points = []          # filter only: tracks keep their ids in self.pts; radard runs on camera leads meanwhile
    self.updated_messages.clear()
    # 0.9.7 RadarData.errors is a list of error names (0.11.2: a struct with canError / radarFault flags).
    errors = []
    if radar_can_error:
      errors.append('canError')
    if fault:
      errors.append('fault')
    ret.errors = errors
    return _radar_view(ret)
