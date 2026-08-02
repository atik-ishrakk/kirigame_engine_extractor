"""Reads game text out of a KiriKiri (XP3) game and writes it to a file."""

__version__ = "1.0"

from . import discover, kag
from .kag import Script, decode_script, page_break_tags
from .scenario import Choice, Line, Note, ScenarioWalker
from .xp3 import Xp3Archive, Xp3Error

__all__ = [
    "Choice",
    "Line",
    "Note",
    "ScenarioWalker",
    "Script",
    "Xp3Archive",
    "Xp3Error",
    "decode_script",
    "discover",
    "kag",
    "page_break_tags",
]
