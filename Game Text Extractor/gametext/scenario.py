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

from .kag import classify, iter_tags, page_break_tags, parse_tag, segments

_CHJUMP = re.compile(r"ChJump\s*\(\s*'[^']*'\s*,\s*'\*([^']+)'\s*\)")

# Tags that carry information worth keeping alongside the dialogue.
_SPEAKER_TAG = "name"
_VOICE_TAG = "voice"
_LINE_BREAK = "r"
_STOP_TAG = "s"

# Widgets a player can click to move somewhere else. KAG offers several forms
# and games mix them freely: a title screen uses [button], a mid-chapter choice
# uses [link], and some define [exbutton] widgets whose handler calls ChJump.
_NAV_TAGS = frozenset({"button", "link", "exbutton"})

# ``[playse]`` plays any sound; a voice clip is told from a sound effect by
# its filename, which is a short character-and-number code in every game that
# uses this form. Effects have descriptive names and do not match.
_VOICE_FILE = re.compile(r"^[A-Za-z]{1,4}\d{2,6}\.(?:ogg|wav|mp3)$", re.I)

# Games with no ``[name]`` tag write the speaker as plain text just before an
# ``[indent]``, which is what pushes the dialogue itself clear of the name:
#
#     Mariko[indent]"Dinner's ready."[endindent][pc]
#
# A name is short and carries no sentence punctuation, so a line that merely
# happens to be indented is not mistaken for one.
_NAME_MAX = 24
_SENTENCE = re.compile(r"[。、！？…「」,.!?]")


def _is_name(text):
    """True when a run of text before an ``[indent]`` reads as a speaker name."""
    return bool(text) and len(text) <= _NAME_MAX and not _SENTENCE.search(text)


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


class Note:
    """
    An explanatory aside for the transcript itself.

    Used to say plainly where text came from when it was not reached by
    following the game's own flow, so the reader is never misled about
    ordering.
    """

    __slots__ = ("text", "source", "number", "route")

    def __init__(self, text):
        self.text = text
        self.source = None
        self.number = None
        self.route = None


class ScenarioWalker:
    """Produces ``Line`` and ``Choice`` items in play order."""

    def __init__(self, scripts, entry="scr.ks", breaks=None):
        self.scripts = scripts          # name (lowercased) -> Script
        self.entry = entry
        self.items = []
        self.visited_scripts = set()
        # Which tags end a page is a property of the game, not of KAG, so it
        # is worked out once from the macro definitions and reused.
        self.breaks = breaks if breaks is not None else page_break_tags(scripts)
        self._visited_labels = set()
        self._visited_jumps = set()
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

    def walk_one(self):
        """
        Read just the entry script, without following it into others.

        The fallback sweep uses this to read each story file on its own when
        the game's control flow cannot be followed from any entry point.
        """
        root = self._script(self.entry)
        if root is None:
            raise FileNotFoundError(f"script not found: {self.entry}")
        self._run(root, 0, depth=0, follow=False)
        return self.items

    # -- execution --------------------------------------------------------

    def _run(self, script, start, depth, follow=True):
        """Execute ``script`` from line ``start`` until it returns or ends."""
        # Cycles are already prevented by the visited sets; this only catches a
        # pathological [call] loop. It has to be generous because chaining is a
        # normal way to structure a game: one here jumps chapter to chapter for
        # 25 files, and each hop costs a level.
        if depth > 120:
            return

        self.visited_scripts.add(script.name)
        speaker = None      # from [name]; KAG keeps it until it is changed
        inline = None       # from the indent convention; belongs to one page
        voice = None
        pending = []
        number = start
        in_script_block = False

        while number < len(script.lines):
            raw = script.lines[number]
            line_number = number
            number += 1

            # [iscript]...[endscript] wraps raw TJS code, not player-facing text.
            if in_script_block:
                if "endscript" in raw.lower():
                    in_script_block = False
                continue
            if "iscript" in raw.lower():
                # Guard: only a pure-tag line whose first tag is [iscript]
                # qualifies; raw.lower() in a text line is a false positive.
                first, first_attrs = next(iter_tags(raw), (None, None))
                if first and first.lower() == "iscript":
                    in_script_block = True
                    continue

            kind, _ = classify(raw)
            if kind in ("blank", "comment", "label"):
                continue

            # Walk the line in the order the engine encounters each part.
            # Text and markup share a line freely, and a page break commonly
            # sits at the end of the very sentence it ends, so the two cannot
            # be handled separately without losing one of them.
            parts = list(segments(raw))
            for i, (seg_type, seg_payload) in enumerate(parts):
                if seg_type == "text":
                    # Games without ``[name]`` tags write the speaker as a
                    # short label immediately before ``[indent]``:
                    #     Mariko[indent]"Thanks."[endindent]
                    # Detect this by looking ahead one segment.
                    if (
                        i + 1 < len(parts)
                        and parts[i + 1][0] == "tag"
                        and parts[i + 1][1][0].lower() == "indent"
                        and _is_name(seg_payload)
                    ):
                        # Anything already buffered belongs to whoever was
                        # speaking before, so flush it before adopting the new
                        # name. Attributing it to the upcoming speaker would
                        # put narration in their mouth.
                        self._flush(pending, speaker or inline, voice, script.name)
                        pending = []
                        # The name itself is markup, not a line of dialogue.
                        inline = seg_payload
                        continue

                    pending.append((seg_payload, line_number))
                    continue

                name, attrs = seg_payload
                lowered = name.lower()

                if lowered == _SPEAKER_TAG:
                    speaker = attrs.get("text") or None
                elif lowered == _VOICE_TAG:
                    voice = attrs.get("file") or None
                elif lowered == "playse" and self._is_voice(attrs):
                    voice = attrs.get("storage") or None
                elif lowered in self.breaks:
                    self._flush(pending, speaker or inline, voice, script.name)
                    pending = []
                    voice = None
                    inline = None
                elif lowered == "call":
                    self._flush(pending, speaker or inline, voice, script.name)
                    pending = []
                    voice = None
                    if follow:
                        self._call(script, attrs, depth)
                elif lowered == "return":
                    self._flush(pending, speaker or inline, voice, script.name)
                    pending = []
                    if not follow:
                        continue   # sweeping: read the whole file regardless
                    return
                elif lowered == "jump":
                    self._flush(pending, speaker or inline, voice, script.name)
                    pending = []
                    if not follow:
                        continue
                    transferred = self._jump(script, attrs, depth)
                    # A plain jump ends this script: control does not come
                    # back, unlike [call]. A conditional one only *might*
                    # fire, so reading on is what covers the other outcome —
                    # that is how two stacked [jump cond=...] lines reach both
                    # of their destinations.
                    if "cond" not in attrs:
                        return
                    if transferred:
                        # The destination ran to its own end; anything after
                        # this line belongs to the condition being false.
                        speaker = inline = voice = None
                elif lowered == _STOP_TAG:
                    # [s] halts the engine until the player picks one of the
                    # widgets defined just above it, so it is a branch point,
                    # not an ending. Treating it as a plain stop would cut a
                    # chapter off at its mid-point choice.
                    self._flush(pending, speaker or inline, voice, script.name)
                    pending = []
                    if not follow:
                        continue
                    self._branch(script, number, depth)
                    return

            # A choice is a run of [exbutton] tags ending in [wait_button].
            if "wait_button" in raw and follow:
                self._branch(script, number, depth)
                return

        self._flush(pending, speaker or inline, voice, script.name)

    @staticmethod
    def _is_voice(attrs):
        """
        True when a ``[playse]`` is playing a voice clip rather than an effect.

        Games without ``[voice]`` tags play dialogue audio through the same
        sound command as everything else. The filename separates them: voice
        clips are numbered per line, effects are named for what they are.
        """
        storage = attrs.get("storage") or ""
        return bool(_VOICE_FILE.match(storage.rsplit("/", 1)[-1]))

    def _jump(self, script, attrs, depth):
        """
        Handle ``[jump]``. Returns True when control was transferred.

        Cross-file jumps are how some games chain their chapters, and a game
        whose last chapter jumps back to its title screen forms a cycle, so
        each destination is taken at most once.
        """
        storage = attrs.get("storage")
        dest = self._script(storage) if storage else script
        if dest is None:
            return False

        label = attrs.get("target", "").lstrip("*")
        if label:
            if label not in dest.labels or label in self._visited_labels:
                return False
            self._visited_labels.add(label)
            self._run(dest, dest.labels[label] + 1, depth + 1)
            return True

        # A jump naming only a storage restarts that script from the top.
        if not storage:
            return False
        mark = (dest.name, None)
        if mark in self._visited_jumps:
            return False
        self._visited_jumps.add(mark)
        self._run(dest, 0, depth + 1)
        return True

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
        """
        Collect the choice that precedes ``number`` and walk each route.

        A route is named by a label, a script, or both. Games express the same
        idea in several notations — ``[button target=*label]`` on a title
        screen, ``[link storage="next.ks" target=*label]`` mid-chapter, or an
        ``[exbutton]`` whose ``onclick`` calls ``ChJump('', '*label')`` — so all
        of them are gathered rather than just the one form.
        """
        targets = OrderedDict()
        for back in range(max(0, number - 30), number):
            line = script.lines[back]

            # An [exbutton] carries its destination inside a TJS handler.
            for match in _CHJUMP.finditer(line):
                targets.setdefault((None, match.group(1)), back)

            for name, attrs in iter_tags(line):
                if name.lower() not in _NAV_TAGS:
                    continue
                label = (attrs.get("target") or "").lstrip("*") or None
                storage = attrs.get("storage") or None
                # [button exp="kag.close()"] and friends go nowhere.
                if label or storage:
                    targets.setdefault((storage, label), back)

        if not targets:
            return

        self.items.append(
            Choice([self._route_name(*key) for key in targets],
                   script.name, number, self._route)
        )

        outer = self._route
        for storage, label in targets:
            dest = self._script(storage) if storage else script
            if dest is None:
                continue
            if label:
                if label in self._visited_labels or label not in dest.labels:
                    continue
                self._visited_labels.add(label)
                self._route = label
                self._run(dest, dest.labels[label] + 1, depth + 1)
            else:
                mark = (dest.name, None)
                if mark in self._visited_jumps:
                    continue
                self._visited_jumps.add(mark)
                self._route = self._route_name(storage, None)
                self._run(dest, 0, depth + 1)
        self._route = outer

    @staticmethod
    def _route_name(storage, label):
        """A readable name for a route, which may live in another script."""
        if storage and label:
            return f"{storage}:{label}"
        return label or storage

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
