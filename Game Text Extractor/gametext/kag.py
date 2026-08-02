"""
Decoding and parsing of KAG scripts (``.ks``) from the KiriKiri engine.

The scripts in this game are stored as UTF-16LE, then obfuscated by XORing
every 16-bit code unit with a constant key. The key differs per file, but
because every script begins with a byte-order mark (U+FEFF), it can be
recovered from the first code unit:

    key = first_unit XOR 0xFEFF

Once decoded, a script is line-oriented KAG:

    ; comment          production notes, never shown to the player
    *label|            a jump target
    [tag attr="v"]     a command (backgrounds, voices, speaker names, ...)
    plain text         a line of dialogue or narration, shown on screen

``[name text="..."]`` sets the speaker for the lines that follow, and ``[tp]``
ends the current on-screen page.
"""

import re
import struct

BOM = 0xFEFF

# A line consisting only of one or more [tag] groups is pure markup.
_ONLY_TAGS = re.compile(r"^(?:\[[^\]]*\]\s*)+$")
_TAG = re.compile(r"\[([A-Za-z_][A-Za-z_0-9]*)((?:\s+[^\]]*)?)\]")
_LABEL = re.compile(r"^\*([^|\s]+)")

# Attribute values may be double quoted, single quoted, or bare. Bare values
# occur in ``@command`` lines, e.g. ``@image layer=0 page=fore``.
_ATTR = re.compile(
    r"""([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s\]]+))"""
)


def _attrs(text):
    """Parse an attribute list into a dict, whatever the quoting style."""
    found = {}
    for name, dquoted, squoted, bare in _ATTR.findall(text or ""):
        found[name] = dquoted or squoted or bare
    return found


def decode_script(raw):
    """Decode raw ``.ks`` bytes to text, undoing XOR obfuscation if present."""
    if raw[:2] == b"\xff\xfe":  # already plaintext UTF-16LE
        return raw.decode("utf-16-le", "replace").lstrip("﻿")
    if raw[:3] == b"\xef\xbb\xbf":  # plaintext UTF-8
        return raw.decode("utf-8", "replace").lstrip("﻿")

    if len(raw) % 2:
        raw = raw[:-1]
    if len(raw) < 2:
        return ""

    units = struct.unpack_from("<%dH" % (len(raw) // 2), raw, 0)
    key = units[0] ^ BOM
    return "".join(chr(unit ^ key) for unit in units[1:])


def parse_tag(text):
    """Parse a single ``[tag ...]`` string into ``(name, attrs)``."""
    match = _TAG.match(text.strip())
    if not match:
        return None, {}
    return match.group(1), _attrs(match.group(2))


def iter_tags(line):
    """
    Yield ``(name, attrs)`` for every command in ``line``.

    Handles both notations KAG accepts: inline ``[tag ...]`` and a whole-line
    ``@tag ...`` form.
    """
    stripped = line.strip()
    if stripped.startswith("@"):
        parts = stripped[1:].split(None, 1)
        if parts:
            yield parts[0], _attrs(parts[1] if len(parts) > 1 else "")
        return
    for match in _TAG.finditer(line):
        yield match.group(1), _attrs(match.group(2))


def strip_tags(line):
    """Remove any inline tags, leaving only the text the player would read."""
    return _TAG.sub("", line).strip()


def classify(line):
    """
    Classify one raw script line.

    Returns ``(kind, payload)`` where kind is one of:
      ``blank``   nothing on the line
      ``comment`` a ``;`` production note
      ``label``   a ``*name`` jump target (payload is the label name)
      ``tags``    a command line, either ``[tag]`` or ``@tag`` form
      ``text``    on-screen text (payload is the line with tags stripped)
    """
    stripped = line.strip()
    if not stripped:
        return "blank", ""
    if stripped.startswith(";"):
        return "comment", stripped[1:].strip()
    label = _LABEL.match(stripped)
    if label:
        return "label", label.group(1)
    # ``@tag ...`` is the line-oriented equivalent of ``[tag ...]``.
    if stripped.startswith("@"):
        return "tags", stripped
    if _ONLY_TAGS.match(stripped):
        return "tags", stripped
    return "text", strip_tags(stripped)


class Script:
    """A decoded KAG script, addressable by label."""

    def __init__(self, name, text):
        self.name = name
        self.text = text
        self.lines = text.split("\n")
        self.labels = {}
        for number, line in enumerate(self.lines):
            kind, payload = classify(line)
            if kind == "label" and payload not in self.labels:
                self.labels[payload] = number

    def __repr__(self):
        return f"<Script {self.name!r} {len(self.lines)} lines>"
