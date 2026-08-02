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

# An attribute value can itself contain a closing bracket, because TJS
# expressions are passed as quoted strings: [eval exp="sf[mp.storage]=true"].
# So a tag body is a run of quoted strings and ordinary characters, and only an
# unquoted ``]`` ends the tag. Matching plain [^\]]* instead would cut the tag
# short at the inner bracket and leave `=true"]` behind as on-screen text.
_TAG_BODY = r"""(?:"[^"]*"|'[^']*'|[^\]"'])*"""

# A line consisting only of one or more [tag] groups is pure markup.
_ONLY_TAGS = re.compile(r"^(?:\[%s\]\s*)+$" % _TAG_BODY)
_TAG = re.compile(r"\[([A-Za-z_][A-Za-z_0-9]*)((?:\s+%s)?)\]" % _TAG_BODY)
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


def _plausibility(text):
    """
    Score how much a decoded string looks like a real KAG script.

    Every decoding attempt produces *some* string, so the only way to tell a
    correct one from mojibake is to ask which result looks like a script:
    KAG markup, readable characters, sane line structure. A wrong guess
    scores near zero because it yields neither markup nor ordinary text.
    """
    if not text:
        return 0.0

    sample = text[:20000]
    score = 0.0

    # Markup is the strongest single signal that this is a KAG script.
    score += 60 * min(sample.count("["), 40)
    score += 60 * min(sample.count("]"), 40)
    score += 40 * min(sample.count("\n"), 60)
    for marker in ("[tp]", "[name", "@", ";", "*"):
        score += 30 * min(sample.count(marker), 20)

    # Characters a script is actually made of, against ones no text contains.
    good = bad = 0
    for char in sample:
        code = ord(char)
        if char in "\n\r\t":
            good += 1
        elif 0x20 <= code <= 0x7E:                    # ASCII
            good += 1
        elif 0x3000 <= code <= 0x30FF:                # Japanese punctuation, kana
            good += 1
        elif 0x4E00 <= code <= 0x9FFF:                # kanji
            good += 1
        elif 0xFF00 <= code <= 0xFF9F:                # full-width forms
            good += 1
        elif code < 0x20 or 0xE000 <= code <= 0xF8FF:  # controls, private use
            bad += 3
        elif 0xD800 <= code <= 0xDFFF:                 # lone surrogates
            bad += 5
        else:
            bad += 1
    total = good + bad or 1
    return score * (good / total) - bad * 10


def _xor_decode(raw):
    """Undo the constant-XOR obfuscation, recovering the key from the BOM."""
    if len(raw) % 2:
        raw = raw[:-1]
    if len(raw) < 2:
        return ""
    units = struct.unpack_from("<%dH" % (len(raw) // 2), raw, 0)
    key = units[0] ^ BOM
    return "".join(chr(unit ^ key) for unit in units[1:])


def decode_script(raw):
    """
    Decode raw ``.ks`` bytes to text.

    Games store scripts in whichever form their author chose: UTF-16 with a
    byte-order mark, UTF-8, Shift-JIS, or UTF-16 obfuscated by XORing every
    code unit against a constant. A declared BOM is trusted outright; with no
    BOM there is nothing to declare the format, so each candidate is decoded
    and the most script-like result wins. Guessing from the first two bytes
    alone would turn a Shift-JIS game into mojibake.
    """
    if not raw:
        return ""

    # An explicit byte-order mark settles it, no guessing needed.
    if raw[:2] == b"\xff\xfe":
        return raw.decode("utf-16-le", "replace").lstrip("﻿")
    if raw[:2] == b"\xfe\xff":
        return raw.decode("utf-16-be", "replace").lstrip("﻿")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace")

    candidates = []

    # Obfuscated UTF-16: only meaningful when the length suits 16-bit units.
    if len(raw) >= 4:
        try:
            candidates.append(_xor_decode(raw))
        except Exception:
            pass

    for encoding in ("utf-8", "cp932", "utf-16-le", "euc-jp"):
        try:
            candidates.append(raw.decode(encoding))
        except (UnicodeDecodeError, LookupError):
            continue

    if not candidates:
        return raw.decode("utf-8", "replace")

    best = max(candidates, key=_plausibility)
    return best.lstrip("﻿")


# KAG's own page-break primitives. ``[p]`` waits for a click and clears the
# text box; ``[l]`` waits without clearing, which still ends a displayed page.
PAGE_PRIMITIVES = frozenset({"p", "l"})

_MACRO_DEF = re.compile(
    r"\[macro\s+[^\]]*name\s*=\s*\"?'?([A-Za-z_]\w*)\"?'?[^\]]*\](.*?)\[endmacro\]",
    re.S | re.I,
)


def macro_bodies(text):
    """
    Map each ``[macro name=x]`` defined in ``text`` to its body.

    Games rarely call KAG's page-break primitives directly. They wrap them in
    a macro and use that everywhere instead, so the tag a script is full of
    means nothing until the definition is read. One game pages with ``[tp]``,
    another with ``[pc]``, and both are just ``[p]`` underneath.
    """
    return {
        match.group(1).lower(): match.group(2)
        for match in _MACRO_DEF.finditer(text or "")
    }


def page_break_tags(scripts):
    """
    Every tag name that ends an on-screen page in this game.

    Starts from KAG's primitives, then adds any macro whose body invokes one,
    following definitions through each other so a macro wrapping a macro is
    still recognised. ``[tp]`` and ``[pc]`` are discovered this way rather
    than assumed, which is what lets one reader handle both dialects.
    """
    bodies = {}
    for script in scripts.values():
        for name, body in macro_bodies(script.text).items():
            bodies.setdefault(name, body)

    invoked = {
        name: {tag.lower() for line in body.split("\n") for tag, _ in iter_tags(line)}
        for name, body in bodies.items()
    }

    breaks = set(PAGE_PRIMITIVES)
    # Each pass can only reveal macros built from ones already known, so
    # repeat until nothing new turns up. Bounded by the number of macros.
    for _ in range(len(invoked) + 1):
        grew = False
        for name, tags in invoked.items():
            if name not in breaks and tags & breaks:
                breaks.add(name)
                grew = True
        if not grew:
            break
    return breaks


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


def segments(line):
    """
    Split a line into ``("text", str)`` and ``("tag", (name, attrs))`` parts,
    in the order the engine encounters them.

    Text and markup share a line freely: ``ここだよ[pc]`` is a line of dialogue
    *and* the page break that ends it. Treating a line as either text or
    markup loses whichever came second — in one game that meant every single
    page break was missed, because all 4,761 of them sat on text lines.
    """
    stripped = line.strip()
    if stripped.startswith("@"):
        parts = stripped[1:].split(None, 1)
        if parts:
            yield "tag", (parts[0], _attrs(parts[1] if len(parts) > 1 else ""))
        return

    position = 0
    for match in _TAG.finditer(line):
        before = line[position:match.start()].strip()
        if before:
            yield "text", before
        yield "tag", (match.group(1), _attrs(match.group(2)))
        position = match.end()
    trailing = line[position:].strip()
    if trailing:
        yield "text", trailing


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
