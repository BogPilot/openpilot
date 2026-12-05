"""Load the comma 3 AGNOS modules by file path.

The flash path must not import the openpilot package tree (cereal, capnp, ...),
so the modules are loaded the same way agnos.py loads them: by file path.
"""
import importlib.util
import os
import sys

COMMA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
  key = "c3_test_" + name
  if key in sys.modules:
    return sys.modules[key]
  spec = importlib.util.spec_from_file_location(key, os.path.join(COMMA_DIR, name + ".py"))
  mod = importlib.util.module_from_spec(spec)
  sys.modules[key] = mod
  spec.loader.exec_module(mod)
  return mod
