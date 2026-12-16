"""personalityChanged shows its alert on every device, the comma four included (openpilot 1.0 silenced it there; BogPilot
did not): a stalk ring or distance button change is confirmed on screen."""
import ast
import os

EVENTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "events.py")


def test_no_device_override_silences_personality_changed():
  tree = ast.parse(open(EVENTS).read())
  for node in ast.walk(tree):
    if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "update" and getattr(node.func.value, "id", None) == "EVENTS":
      for arg in node.args:
        if isinstance(arg, ast.Dict):
          names = [getattr(k, "attr", None) for k in arg.keys]
          assert "personalityChanged" not in names


def test_personality_changed_has_a_warning_alert():
  from openpilot.selfdrive.selfdrived.events import EVENTS as E, ET
  from openpilot.cereal import log
  assert ET.WARNING in E[log.OnroadEvent.EventName.personalityChanged]
