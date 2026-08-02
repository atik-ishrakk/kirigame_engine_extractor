"""Reads game text out of a KiriKiri (XP3) game and writes it to a file."""

__version__ = "1.0"

from .kag import Script, decode_script
from .scenario import Choice, Line, ScenarioWalker
from .xp3 import Xp3Archive, Xp3Error

__all__ = [
    "Choice",
    "Line",
    "ScenarioWalker",
    "Script",
    "Xp3Archive",
    "Xp3Error",
    "decode_script",
]
