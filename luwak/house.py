"""Recognises house commands. Sending them to Home Assistant is task 5 of the build.

The check exists from the start so that a house command is never treated as a question and sent
to a model. It needs both an action and a thing in the house: "clean the kitchen" is a command,
"clean up the runbook" and "why did Tingu stop docking?" are questions.
"""
from __future__ import annotations

import re

WAKE = re.compile(r"^\s*(?:(?:hey|ok|okay)[\s,]+)?luwak\b[\s,:!.]*", re.I)
_THING = (r"(?:lights?|lamps?|bulbs?|tingu|vacuum|hoover|corridor|pc room|bedroom|living room|foyer|entrance|"
          r"kitchen|dining room|balcony)")
_POLITE = r"^(?:please\s+|(?:can|could|would) you\s+(?:please\s+)?)?"
ORDER = re.compile(_POLITE + r"(?:turn|switch|dim|brighten|set(?!\s+up)|clean|vacuum|mop|dock|send|start|stop|pause|return)\b"
                   r".*\b" + _THING + r"\b", re.I)
SHORT = re.compile(r"^" + r"(?:(?:the|all)\s+)*(?:[\w ]+\s)?lights?\s+(?:on|off)\W*$", re.I)
ASK = re.compile(r"^(?:is|are)\b.*\b" + _THING + r"\b.*\b(?:on|off|docked|cleaning|running)\W*$|"
                 r"^(?:which|what) lights are\b", re.I)


def strip_wake(text: str) -> str:
    return WAKE.sub("", text, count=1).strip()


def is_house(text: str) -> bool:
    return bool(ORDER.match(text) or SHORT.match(text) or ASK.match(text))
