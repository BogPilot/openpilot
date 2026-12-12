"""BogPilot > Driving Controls > Jetlink Model: the big model Jetlink runs on the attached computer.

Shown only while the Jetlink setting (JetlinkLink) is on. The list is the comma's copy of Jetlink's model index (index.json in
Jetlink's model folder), read when the page opens and after an action, never polled. "Refresh model list" fetches the index
only when tapped. A pick is written to JetlinkBigModel after a confirm, with the car on too (onroad_policy REBOOT class: the
reboot prompt once per visit); the running big model never changes during a drive, so a pick is used from the next time the
computer loads a model, which is the next car start. Default removes the param so Jetlink runs the computer's pick, else its own default. The comma-side download (the fallback when the computer is offline,
see openpilot/jetlink_download.py) is shown here with Cancel / Resume and the cellular switch.

The controller is pure Python (no raylib). The layout factory imports raylib only when the page is built; the comma 4 mirrors
the page through the BogPilot menu's row model.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass

from openpilot.selfdrive.ui.jetlink_ui import short_name as short  # a model's name without the index's build date

PAGE_KEY = "jetlink_model"
PAGE_TITLE = "Jetlink Model"
PARAM = "JetlinkBigModel"
CONTROLS = (PARAM,)
DEFAULT_ID = ""
CATALOG_SELECTOR = 1
VALUE_WIDTH = 600   # the - / + value button: model names are long

NOW_TITLE = "Now"
PICK_TITLE = "Big model"
PICK_DESC = ("Step through Jetlink's models with - and +. A change is confirmed first and is used from the next time the "
             "computer loads a model: with the car on, that is after the car restarts.")
REFRESH_TITLE = "Model list"
REFRESH_LABEL = "REFRESH"
DOWNLOAD_TITLE = "Comma download"
DOWNLOAD_BUTTON_TITLE = "Download"
CELLULAR_TITLE = "Download on cellular"
CANCEL_LABEL = "CANCEL"
RESUME_LABEL = "RESUME"


@dataclass(frozen=True)
class Entry:
  id: str        # the index ref; DEFAULT_ID for Default
  name: str
  oid: str = ""
  size: int = 0


@dataclass(frozen=True)
class Snapshot:
  entries: tuple[Entry, ...]
  pick: str
  offroad: bool
  listed_at: float | None


def default_name(index) -> str:
  if index is None or not index.models:
    return ""
  m = next((m for m in index.models if m.ref == index.default), index.models[0])
  return short(m.name)


def entries(index) -> tuple[Entry, ...]:
  """Default first (its name in brackets when the list knows it), then every model the index lists, in its order."""
  name = default_name(index)
  out = [Entry(DEFAULT_ID, "Default")] if not name else [Entry(DEFAULT_ID, f"Default ({name})")]
  for m in (index.models if index is not None else ()):
    out.append(Entry(m.ref, m.name, m.oid, int(m.size or 0)))
  return tuple(out)


def read_pick(raw) -> str:
  """The ref JetlinkBigModel names, DEFAULT_ID when unset or unreadable."""
  if isinstance(raw, (bytes, bytearray)):
    raw = raw.decode("utf-8", "replace")
  if isinstance(raw, str):
    try:
      raw = json.loads(raw) if raw.strip() else None
    except ValueError:
      return DEFAULT_ID
  if isinstance(raw, dict) and isinstance(raw.get("ref"), str):
    return raw["ref"]
  return DEFAULT_ID


def step_target(snap: Snapshot, direction: int) -> Entry | None:
  """The entry - (direction -1) or + (1) moves to from the pick, None at either end."""
  ids = [e.id for e in snap.entries]
  i = ids.index(snap.pick) if snap.pick in ids else 0
  j = i + direction
  return snap.entries[j] if 0 <= j < len(ids) else None


def shown_name(snap: Snapshot) -> str:
  """The - / + value: the pick's name without its build date ("Default" for Default, the full name is in the row's hint)."""
  for e in snap.entries:
    if e.id == snap.pick:
      return "Default" if e.id == DEFAULT_ID else short(e.name)
  return snap.pick[:10] if snap.pick else "Default"


def download_state(dl: dict | None) -> str:
  """The short state for the Comma download row's title."""
  if not dl:
    return "not needed"
  state = str(dl.get("state") or "")
  if state == "downloading":
    return str(dl.get("msg") or state)
  return state


class PickerController:
  """Reads the index and the pick, writes the pick. `offroad()` is the write gate (False on any doubt); the page passes
  onroad_policy.editor("jetlink_model"), which is open with the car on too. `on_change` runs after a pick was written."""

  def __init__(self, params, offroad, index_path=None, catalog=None, on_change=None):
    self.params = params
    self.offroad = offroad
    self.on_change = on_change
    self._index_path = index_path
    self._catalog = catalog
    self.busy = False
    self.list_note = ""

  def index_path(self):
    if self._index_path is None:
      from openpilot import jetlink_adapter
      self._index_path = jetlink_adapter.adapter().model_root() / "jetlink" / "index.json"
    return self._index_path

  def index(self):
    from jetlink.registry.index import parse_index
    try:
      with open(self.index_path()) as f:
        return parse_index(json.load(f))
    except Exception:
      return None

  def snapshot(self) -> Snapshot:
    index = self.index()
    try:
      at = self.index_path().stat().st_mtime if index is not None else None
    except Exception:
      at = None
    try:
      raw = self.params.get(PARAM)
    except Exception:
      raw = None
    return Snapshot(entries(index), read_pick(raw), self._offroad(), at)

  def _offroad(self) -> bool:
    try:
      return self.offroad() is True
    except Exception:
      return False

  def select(self, entry: Entry) -> bool:
    """Write the pick (Default removes it). Refused when the write gate is closed."""
    if not self._offroad():
      return False
    if entry.id == DEFAULT_ID:
      self.params.remove(PARAM)
    else:
      value = {"displayName": entry.name, "ref": entry.id}
      if entry.oid:
        value["sha256"] = entry.oid
      self.params.put(PARAM, value)
    if self.on_change is not None:
      try:
        self.on_change()
      except Exception:
        pass
    return True

  def refresh_list(self) -> bool:
    """Fetch Jetlink's model index (network; only on a tap). True when a new list was kept."""
    self.busy, self.list_note = True, "fetching the model list"
    try:
      fetch = self._catalog
      if fetch is None:
        from openpilot import jetlink_adapter
        fetch = jetlink_adapter.hooks().big_catalog
      catalog = fetch(CATALOG_SELECTOR)
      n = len((catalog or {}).get("bundles") or [])
      self.list_note = f"{n} models" if n else "the model list could not be fetched"
      return bool(n)
    except Exception:
      self.list_note = "the model list could not be fetched"
      return False
    finally:
      self.busy = False

  def set_paused(self, paused: bool) -> None:
    from openpilot.jetlink_download import PAUSED_KEY
    self.params.put_bool(PAUSED_KEY, bool(paused))

  def paused(self) -> bool:
    from openpilot.jetlink_download import PAUSED_KEY
    try:
      return bool(self.params.get_bool(PAUSED_KEY))
    except Exception:
      return False


def list_text(snap: Snapshot, note: str) -> str:
  if note:
    return note
  n = len(snap.entries) - 1
  if snap.listed_at is None:
    return "no list yet: tap Refresh, or turn on the computer"
  return f"{n} models, list from " + time.strftime("%b %d %H:%M", time.localtime(snap.listed_at))


def download_text(dl: dict | None) -> str:
  if not dl:
    return "not needed"
  name = dl.get("name") or ""
  msg = str(dl.get("msg") or dl.get("state") or "")
  return f"{name}: {msg}" if name else msg


def pill_visible() -> bool:
  from openpilot import jetlink_adapter
  try:
    return jetlink_adapter.link_on_cached()
  except Exception:
    return False


def create_jetlink_model_layout(controller=None):
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui import jetlink_ui
  from openpilot.selfdrive.ui.bogpilot import onroad_policy
  from openpilot.selfdrive.ui.bogpilot.gated_actions import MINUS, PLUS, gated_value_step_item
  from openpilot.selfdrive.ui.bogpilot.nesting import indent_under
  from openpilot.selfdrive.ui.bogpilot.toggle_help import attach_help
  from openpilot.jetlink_download import CELLULAR_KEY
  from openpilot.system.ui.lib.application import gui_app
  from openpilot.system.ui.lib.multilang import tr
  from openpilot.system.ui.widgets import DialogResult, Widget
  from openpilot.system.ui.widgets.confirm_dialog import ConfirmDialog
  from openpilot.system.ui.widgets.list_view import button_item, text_item, toggle_item
  from openpilot.system.ui.widgets.scroller_tici import Scroller

  params = Params()
  if controller is None:
    controller = PickerController(params, onroad_policy.editor(PAGE_KEY), on_change=lambda: onroad_policy.changed(PAGE_KEY))

  class JetlinkModelLayout(Widget):
    def __init__(self):
      super().__init__()
      self.controller = controller
      self.snap = controller.snapshot()
      gate = lambda: bool(controller._offroad() and not controller.busy)

      self.now = text_item(lambda: tr(NOW_TITLE), lambda: jetlink_ui.model_value())
      attach_help(self.now, "jetlink_model.now")
      self.pick = gated_value_step_item(lambda: tr(PICK_TITLE), lambda: tr(PICK_DESC), lambda: shown_name(self.snap),
                                        on_minus=lambda: self._step(-1), on_plus=lambda: self._step(1), minus=MINUS, plus=PLUS,
                                        selected_index=1, button_widths=[150, VALUE_WIDTH, 150],
                                        enabled=lambda: gate() and len(self.snap.entries) > 1,
                                        default_text=lambda: self.snap.entries[0].name,
                                        is_default=lambda: self.snap.pick == DEFAULT_ID, translate=tr)
      attach_help(self.pick, "jetlink_model.pick")
      self.refresh = button_item(lambda: tr(REFRESH_TITLE), lambda: tr(REFRESH_LABEL),
                                 lambda: list_text(self.snap, controller.list_note), callback=self._refresh,
                                 enabled=lambda: not controller.busy)
      attach_help(self.refresh, "jetlink_model.refresh")
      self.download_state = text_item(lambda: tr(DOWNLOAD_TITLE), lambda: tr(download_state(jetlink_ui.download())),
                                      lambda: download_text(jetlink_ui.download()))
      attach_help(self.download_state, "jetlink_model.download")
      self.download = button_item(lambda: tr(DOWNLOAD_BUTTON_TITLE), lambda: tr(RESUME_LABEL if controller.paused() else CANCEL_LABEL),
                                  callback=self._toggle_download)
      attach_help(self.download, "jetlink_model.cancel")
      self.cellular = toggle_item(lambda: tr(CELLULAR_TITLE), "", params.get_bool(CELLULAR_KEY),
                                  callback=lambda on: params.put_bool(CELLULAR_KEY, bool(on)))
      attach_help(self.cellular, CELLULAR_KEY)
      indent_under(self.download_state, self.download, self.cellular)
      self.scroller = Scroller([self.now, self.pick, self.refresh, self.download_state, self.download, self.cellular], line_separator=True, spacing=0)

    def _reread(self):
      self.snap = self.controller.snapshot()

    def _step(self, direction):
      self._reread()
      target = step_target(self.snap, direction)
      if target is None or not self.controller._offroad():
        return

      def on_result(result):
        if result == DialogResult.CONFIRM:
          self.controller.select(target)
        self._reread()

      prompt = (f"Use {target.name} on the computer? It is used from the next time the computer loads a model; "
                "if it is not there yet it is downloaded first, with the car off. With the car on it is used after the car restarts.")
      gui_app.push_widget(ConfirmDialog(tr(prompt), tr("Confirm"), callback=on_result))

    def _refresh(self):
      if self.controller.busy:
        return

      def work():
        self.controller.refresh_list()
        self._reread()

      threading.Thread(target=work, name="jetlink-model-list", daemon=True).start()

    def _toggle_download(self):
      self.controller.set_paused(not self.controller.paused())

    def show_event(self):
      super().show_event()
      self._reread()
      self.scroller.show_event()

    def _render(self, rect):
      self.scroller.render(rect)

  return JetlinkModelLayout()
