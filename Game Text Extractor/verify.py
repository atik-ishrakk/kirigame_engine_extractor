#!/usr/bin/env python3
"""
Structural self-check for the extractor.

Validates the extraction against properties that must hold if the parser is
correct, without printing script content:

  1. every text segment the walk could reach is accounted for in the output
  2. no KAG tags, @commands, or TJS code leak into the text
  3. no broken encoding (surrogates or replacement characters)
  4. no source line emitted twice, which would mean the walker looped
  5. every text-bearing scenario file appears in the output
  6. branch points are found and each route is walked once
  7. speaker names are well formed
  8. main-story order matches the call sequence in the entry script

Text is counted in segments rather than lines because a page is built from
segments: ``[r]`` splits one script line into several, and a speaker label
before ``[indent]`` is consumed as the speaker instead of being shown.

Usage:
    python verify.py [GAME_DIR]
"""

import collections
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gametext import ScenarioWalker, Script, Xp3Archive, Xp3Error, decode_script, discover, kag
from gametext.kag import classify, segments
from gametext.scenario import Choice, Line, Note, _is_name as is_name

from extract import GAME_DIR, SCENARIO_ENTRY, ExtractionError, load_scripts, read_story


def raw_text_segments(script):
    """
    Count player-facing text segments in a script, skipping [iscript] blocks.

    Returns ``(segments, tjs_lines_skipped)``.

    The real parser decides what counts as text, rather than a private regex
    here: a second implementation would only drift from the first, and a check
    that disagrees with the parser about the definition is not a check. A name
    label sitting before an ``[indent]`` is excluded because the walker turns
    it into the speaker rather than a line of its own.
    """
    count = 0
    skipped = 0
    in_script = False
    for line in script.lines:
        s = line.strip()
        if in_script:
            if "endscript" in s.lower():
                in_script = False
            else:
                skipped += 1
            continue
        if "[iscript]" in s.lower():
            in_script = True
            continue
        if classify(line)[0] in ("blank", "comment", "label"):
            continue
        parts = list(segments(line))
        for i, (kind, payload) in enumerate(parts):
            if kind != "text":
                continue
            if (
                i + 1 < len(parts)
                and parts[i + 1][0] == "tag"
                and parts[i + 1][1][0].lower() == "indent"
                and is_name(payload)
            ):
                continue        # consumed as the speaker
            count += 1
    return count, skipped


def text_lines(script):
    """
    Whether a script bears any player-facing text at all.

    Delegates to the segment counter so ``[iscript]`` blocks are skipped the
    same way: a gallery script is 385 lines of TJS with no dialogue in it, and
    counting inside those blocks would demand it appear in the transcript.
    """
    return raw_text_segments(script)[0]


def main(argv=None):
    argv = argv or sys.argv[1:]
    game_dir = Path(argv[0]) if argv else GAME_DIR
    try:
        scripts, _ = load_scripts(game_dir)
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    # Verify whatever the extractor actually read, not an assumed entry point,
    # so these checks are meaningful on a game that has no scr.ks.
    items, entry_used, method = read_story(scripts, entry=SCENARIO_ENTRY)
    lines = [i for i in items if isinstance(i, Line)]
    choices = [i for i in items if isinstance(i, Choice)]

    # Story files, identified by structure rather than by folder name. The
    # page-break tags have to come from this game's own macros, or a game that
    # pages through a macro would look as though it had no story at all.
    breaks = kag.page_break_tags(scripts)
    scenario_keys = discover.story_scripts(scripts, breaks)
    print(f"entry: {entry_used or '(none)'}   read as: {method}   "
          f"story scripts: {len(scenario_keys)}")

    checks = []

    def check(label, passed, detail=""):
        print(f"  [{'PASS' if passed else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))
        checks.append(passed)

    print("=== structural checks ===")

    # Compare like with like. A page is built from text *segments*, not whole
    # script lines: [r] splits one line into several, and a name label before
    # [indent] is consumed as the speaker instead of being emitted. Counting
    # lines against segments would look like a 2.5x discrepancy on a game that
    # uses either, so both sides count segments and speaker labels are excluded.
    raw_total = tjs_total = 0
    for key in scenario_keys:
        n, skipped = raw_text_segments(scripts[key])
        raw_total += n
        tjs_total += skipped
    emitted = sum(l.text.count("\n") + 1 for l in lines)
    # Only files the walk reached can contribute, and a menu that loops back on
    # itself re-shows its own buttons, so emitting a little more is expected.
    reached = {l.source for l in lines}
    reachable = sum(
        raw_text_segments(scripts[k])[0]
        for k in scenario_keys if scripts[k].name in reached
    )
    check("all script text accounted for", emitted >= reachable,
          f"reachable={reachable} emitted={emitted} in_all_story_files={raw_total} "
          f"pages={len(lines)} tjs_skipped={tjs_total}")

    residue = collections.Counter()
    for l in lines:
        if re.search(r"\[[A-Za-z_][A-Za-z_0-9]*(\s|\])", l.text):
            residue["kag_tag"] += 1
        if l.text.strip().startswith("@") and re.match(r"@[A-Za-z_]", l.text.strip()):
            residue["at_command"] += 1
        if re.search(r"\b(System\.(inform|exit)|tf\.|sf\.)\b", l.text):
            residue["tjs_code"] += 1
        if re.search(r"ChJump|storage=|layer=|visible=", l.text):
            residue["attr_leak"] += 1
    check("no markup residue in text", not residue, dict(residue) or "clean")

    bad = sum(1 for l in lines
              if "�" in l.text or any(0xD800 <= ord(c) <= 0xDFFF for c in l.text))
    check("encoding intact", bad == 0, f"bad={bad}")

    # A looping walker shows up as the same *source line* emitted twice. Equal
    # text from two different places is not a fault: alternative endings share
    # their opening passage verbatim, and a menu re-shows its own buttons each
    # time round. So identity is the (file, line) it came from, not the words.
    marks = collections.Counter(
        (l.source, l.number) for l in lines if len(l.text) > 60
    )
    relooped = {mark: n for mark, n in marks.items() if n > 1}
    same_text = sum(
        1 for _, n in collections.Counter(
            l.text for l in lines if len(l.text) > 60
        ).items() if n > 1
    )
    check("no source line emitted twice", not relooped,
          f"{len(relooped)} re-emitted of {len(marks)} long pages; "
          f"{same_text} texts shared between different lines (expected)")

    present = {l.source for l in lines}
    missing = [k for k in scenario_keys
               if scripts[k].name not in present and text_lines(scripts[k])]
    check("all text-bearing files present", not missing, missing or f"{len(present)} files")

    routes = {l.route for l in lines}
    check("branches walked", len(choices) >= 0 and (not choices or len(routes) > 1),
          f"choices={len(choices)} routes={len(routes)}")

    speakers = collections.Counter(l.speaker for l in lines if l.speaker)
    check("speaker names well formed",
          all(s and len(s) < 40 and "[" not in s for s in speakers),
          f"{len(speakers)} speakers")

    entry = None
    if entry_used:
        want = entry_used.lower().lstrip("/")
        entry = scripts.get(want) or next(
            (s for k, s in scripts.items() if k.endswith("/" + want)), None
        )
    order_ok = True
    if entry:
        call_order = [os.path.basename(m.group(1)).lower() for m in
                      re.finditer(r'\[call\s+storage="([^"]+)"\]', entry.text)]
        seen = []
        for l in lines:
            if l.route is not None:
                continue
            base = os.path.basename(l.source).lower()
            if not seen or seen[-1] != base:
                seen.append(base)
        order_ok = seen == [c for c in call_order if c in set(seen)]
    check("main-story order matches entry script", order_ok)

    passed = sum(checks)
    print(f"\n=== {passed}/{len(checks)} checks passed ===")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
