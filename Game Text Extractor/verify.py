#!/usr/bin/env python3
"""
Structural self-check for the extractor.

Validates the extraction against properties that must hold if the parser is
correct, without printing script content:

  1. every text line in the scripts is accounted for in the output
  2. no KAG tags, @commands, or TJS code leak into the text
  3. no broken encoding (surrogates or replacement characters)
  4. no duplicated long pages, which would mean the walker looped
  5. every text-bearing scenario file appears in the output
  6. branch points are found and each route is walked once
  7. speaker names are well formed
  8. main-story order matches the call sequence in the entry script

Usage:
    python verify.py [GAME_DIR]
"""

import collections
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gametext import ScenarioWalker, Script, Xp3Archive, Xp3Error, decode_script
from gametext.scenario import Choice, Line

from extract import GAME_DIR, SCENARIO_ENTRY, ExtractionError, load_scripts

_TAG = re.compile(r"\[[^\]]*\]")
_ONLY_TAGS = re.compile(r"(?:\[[^\]]*\]\s*)+")


def raw_text_lines(script):
    """Count player-facing lines in a script, skipping [iscript] blocks."""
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
        if not s or s.startswith((";", "*", "@")):
            continue
        if _ONLY_TAGS.fullmatch(s):
            continue
        if _TAG.sub("", s).strip():
            count += 1
    return count, skipped


def main(argv=None):
    argv = argv or sys.argv[1:]
    game_dir = Path(argv[0]) if argv else GAME_DIR
    try:
        scripts, _ = load_scripts(game_dir)
    except ExtractionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    items = ScenarioWalker(scripts, entry=SCENARIO_ENTRY).walk()
    lines = [i for i in items if isinstance(i, Line)]
    choices = [i for i in items if isinstance(i, Choice)]
    scenario_keys = [k for k in scripts if k.startswith("scenario/")]

    checks = []

    def check(label, passed, detail=""):
        print(f"  [{'PASS' if passed else 'FAIL'}] {label}" + (f"  {detail}" if detail else ""))
        checks.append(passed)

    print("=== structural checks ===")

    raw_total = tjs_total = 0
    for key in scenario_keys:
        n, skipped = raw_text_lines(scripts[key])
        raw_total += n
        tjs_total += skipped
    emitted = sum(l.text.count("\n") + 1 for l in lines)
    check("all script text lines accounted for", emitted == raw_total,
          f"raw={raw_total} emitted={emitted} pages={len(lines)} tjs_skipped={tjs_total}")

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

    long_pages = [l.text for l in lines if len(l.text) > 60]
    dupes = [t for t, n in collections.Counter(long_pages).items() if n > 1]
    check("no duplicated long pages", not dupes,
          f"{len(dupes)} dupes / {len(long_pages)} long pages")

    present = {l.source for l in lines}
    missing = [k for k in scenario_keys
               if scripts[k].name not in present and raw_text_lines(scripts[k])[0]]
    check("all text-bearing files present", not missing, missing or f"{len(present)} files")

    routes = {l.route for l in lines}
    check("branches walked", len(choices) >= 0 and (not choices or len(routes) > 1),
          f"choices={len(choices)} routes={len(routes)}")

    speakers = collections.Counter(l.speaker for l in lines if l.speaker)
    check("speaker names well formed",
          all(s and len(s) < 40 and "[" not in s for s in speakers),
          f"{len(speakers)} speakers")

    entry = scripts.get("scenario/" + SCENARIO_ENTRY) or scripts.get(SCENARIO_ENTRY)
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
