"""BogPilot UI glyphs. openpilot 1.0 builds the font atlas at run time from EXTRA_FONT_CHARS
(system/ui/lib/application.py), which now holds U+2212, so BogPilot values and step buttons use a real minus sign.
openpilot 1.0's own en dash for an empty set speed is unchanged."""
MINUS_SIGN = "\u2212"   # U+2212 MINUS SIGN


def minus_sign(text: str) -> str:
  """text with a leading ASCII hyphen-minus (a negative number) written with the real minus sign."""
  return MINUS_SIGN + text[1:] if text.startswith("-") else text
