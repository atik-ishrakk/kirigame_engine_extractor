"""
Walks the scenario the way the engine does, so extracted text comes out in
the order a player actually reads it.

Execution starts at ``scr.ks``, which calls each scenario file in sequence.
Two constructs alter the flow:

  ``[call storage="x.ks"]``   run another script, then continue here
  ``[jump target="*label"]``  continue at a label

Player choices are drawn as ``[exbutton]`` widgets whose ``onclick`` handler
calls ``ChJump('', '*label')``. A single playthrough can only follow one of
them, so the walker records the choice, then walks every branch in turn and
tags the resulting text with the route it belongs to. Nothing is visited
twice, which keeps shared endings from being duplicated.
"""

import re
from collections import OrderedDict

from .kag import classify, iter_tags, parse_tag

_CHJUMP = re.compile(r"ChJump\s*\(\s*'[^']*'\s*,\s*'\*([^']+)'\s*\)")

# Tags that carry information worth keeping alongside the dialogue.
_SPEAKER_TAG = "name"
_VOICE_TAG = "voice"
_PAGE_BREAK = "tp"


class Line:
    """One unit of text as the player encounters it."""

    __slots__ = ("speaker", "text", "voice", "source", "number", "route")

    def __init__(self, speaker, text, voice, source, number, route):
        self.speaker = speaker
        self.text = text
        self.voice = voice
        self.source = source
        self.number = number
        self.route = route

    def __repr__(self):
        who = self.speaker or "—"
        return f"<Line {who}: {self.text[:40]!r}>"


class Choice:
    """A branch point presented to the player."""

    __slots__ = ("targets", "source", "number", "route")

    def __init__(self, targets, source, number, route):
        self.targets = targets
        self.source = source
        self.number = number
        self.route = route


class ScenarioWalker:
    """Produces ``Line`` and ``Choice`` items in play order."""

    def __init__(self, scripts, entry="scr.ks"):
        self.scripts = scripts          # name (lowercased) -> Script
        self.entry = entry
        self.items = []
        self._visited_labels = set()
        self._route = None

    # -- script lookup ----------------------------------------------------

    def _script(self, name):
        key = name.lower().lstrip("/")
        if key in self.scripts:
            return self.scripts[key]
        for candidate, script in self.scripts.items():
            if candidate.endswith("/" + key):
                return script
        return None

    # -- main entry -------------------------------------------------------

    def walk(self):
        root = self._script(self.entry)
        if root is None:
            raise FileNotFoundError(f"entry script not found: {self.entry}")
        self._run(root, 0, depth=0)
        return self.items

    # -- execution --------------------------------------------------------

    def _run(self, script, start, depth):
        """Execute ``script`` from line ``start`` until it returns or ends."""
        if depth > 32:  # guards against a pathological call cycle
            return

        speaker = None
        voice = None
        pending = []
        number = start
        in_script_block = False

        while number < len(script.lines):
            raw = script.lines[number]
            kind, payload = classify(raw)
            number += 1

            # [iscript]...[endscript] wraps raw TJS code, not player-facing text.
            if in_script_block:
                if "endscript" in raw.lower():
                    in_script_block = False
                continue
            if kind == "tags" and "iscript" in payload.lower():
                in_script_block = True
                continue

            if kind in ("blank", "comment", "label"):
                continue

            if kind == "text":
                if payload:
                    pending.append((payload, number))
                continue

            # kind == "tags": markup may emit, branch, or transfer control.
            for name, attrs in iter_tags(payload):
                lowered = name.lower()

                if lowered == _SPEAKER_TAG:
                    speaker = attrs.get("text") or None
                elif lowered == _VOICE_TAG:
                    voice = attrs.get("file") or None
                elif lowered == _PAGE_BREAK:
                    self._flush(pending, speaker, voice, script.name)
                    pending = []
                    voice = None
                elif lowered == "call":
                    self._flush(pending, speaker, voice, script.name)
                    pending = []
                    voice = None
                    self._call(script, attrs, depth)
                elif lowered == "return":
                    self._flush(pending, speaker, voice, script.name)
                    return
                elif lowered == "jump":
                    self._flush(pending, speaker, voice, script.name)
                    pending = []
                    target = attrs.get("target", "")
                    storage = attrs.get("storage")
                    dest = self._script(storage) if storage else script
                    label = target.lstrip("*")
                    if dest is not None and label in dest.labels:
                        if label in self._visited_labels:
                            return
                        self._visited_labels.add(label)
                        self._run(dest, dest.labels[label] + 1, depth + 1)
                    return

            # A choice is a run of [exbutton] tags ending in [wait_button].
            if "wait_button" in payload:
                self._branch(script, number, depth)
                return

        self._flush(pending, speaker, voice, script.name)

    def _call(self, script, attrs, depth):
        """
        Handle ``[call]``.

        ``storage`` selects the script (the current one if absent) and
        ``target`` an entry label within it. Honouring ``target`` matters:
        the ending calls back into ``mode_scenario.ks`` at a setup label,
        and entering at line 0 instead would re-run the whole story.
        """
        storage = attrs.get("storage")
        target = attrs.get("target", "").lstrip("*")

        callee = self._script(storage) if storage else script
        if callee is None:
            return

        if target:
            if target in self._visited_labels or target not in callee.labels:
                return
            self._visited_labels.add(target)
            self._run(callee, callee.labels[target] + 1, depth + 1)
        else:
            self._run(callee, 0, depth + 1)

    def _branch(self, script, number, depth):
        """Collect the choice that precedes ``number`` and walk each route."""
        targets = OrderedDict()
        for back in range(max(0, number - 30), number):
            for match in _CHJUMP.finditer(script.lines[back]):
                label = match.group(1)
                targets.setdefault(label, back)

        if not targets:
            return

        self.items.append(Choice(list(targets), script.name, number, self._route))

        outer = self._route
        for label in targets:
            if label in self._visited_labels or label not in script.labels:
                continue
            self._visited_labels.add(label)
            self._route = label
            self._run(script, script.labels[label] + 1, depth + 1)
        self._route = outer

    def _flush(self, pending, speaker, voice, source):
        """
        Emit one on-screen page as a single item.

        A page can hold several script lines; the engine shows them stacked in
        the text box, so they are joined with a newline rather than a space.
        """
        if not pending:
            return
        text = "\n".join(part for part, _ in pending)
        self.items.append(
            Line(speaker, text, voice, source, pending[0][1], self._route)
        )
