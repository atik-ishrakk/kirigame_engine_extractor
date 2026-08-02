"""
Works out how to read a game whose layout is not known in advance.

Every KiriKiri game names things differently. One starts its story from
``scr.ks``, the next from ``main.ks``, ``start.ks`` or something with no
recognisable name at all, so hard-coding a filename only ever works for the
game it was written against. Two structural facts hold regardless of naming:

  * Story scripts break their text into on-screen pages. Engine plugins and
    configuration scripts carry plenty of text-looking lines but never page
    them, which tells the two apart reliably. Which tag does the paging is
    itself game-specific — most define a macro over KAG's ``[p]`` and use
    that — so the tag is read from the game's macros rather than assumed.
  * The entry script is the one that reaches the most story text, since its
    job is to call the scenario files in order.

So candidates are ranked cheaply, then each is walked and judged on how much
of the game's story text it actually reaches. Measuring the result beats
guessing from the name: a game that breaks every naming convention still
extracts correctly as long as it plays.
"""

import re

from .kag import page_break_tags

_SPEAKER = re.compile(r"\[name\s|^@name\b", re.MULTILINE)
_VOICE = re.compile(r"\[voice\s|^@voice\b|\[playse\s", re.MULTILINE)
_TRANSFER = re.compile(
    r"(?:\[|@)(?:call|jump)\b[^\]\n]*storage\s*=\s*[\"']?([^\"'\s\]]+)", re.I
)

# Names games commonly use for the script the story starts from. Only a
# tie-breaker: an unrecognised name still wins if it reaches more text.
_LIKELY_ENTRIES = (
    "scr.ks", "main.ks", "start.ks", "story.ks", "scenario.ks",
    "first.ks", "_first.ks", "init.ks", "begin.ks", "game.ks",
)

# Scripts that exist to run the menus and engine, never the story.
_NOT_STORY = re.compile(
    r"(?:^|/)(?:plugin|plugins|plugin_ks|system|macro|macros)/|"
    r"(?:^|/)(?:.*plugin|zoom|snow|fubuki|emotion|command|envinit|"
    r"config|mode_config|mode_title|mode_bgm|mode_omake|about|"
    r"r_click|extra\w*|staffroll|savedata|history|message)\.ks$",
    re.I,
)


def _page_pattern(breaks):
    """A regex matching any of this game's page-break tags."""
    names = "|".join(sorted(map(re.escape, breaks), key=len, reverse=True))
    return re.compile(r"\[(?:%s)[\s\]]|^@(?:%s)\b" % (names, names), re.MULTILINE)


def count_pages(script, breaks=None):
    """
    How many on-screen pages a script produces.

    ``breaks`` is the set of tags that end a page in this game, worked out
    from its macro definitions. Without it only KAG's primitives count, which
    undercounts any game that pages through a macro of its own.
    """
    pattern = _page_pattern(breaks or page_break_tags({}))
    return len(pattern.findall(script.text))


def story_score(script, breaks=None):
    """
    How strongly a script looks like story rather than engine code.

    Page breaks are the dependable marker; speaker and voice tags reinforce
    it. Returns 0 for anything that never pages its text.
    """
    pages = count_pages(script, breaks)
    if not pages:
        return 0
    speakers = len(_SPEAKER.findall(script.text))
    voices = len(_VOICE.findall(script.text))
    return pages * 2 + speakers + voices


def is_story(script, breaks=None):
    """True when a script carries text the player reads during the story."""
    if _NOT_STORY.search(script.name.replace("\\", "/")):
        return False
    return story_score(script, breaks) > 0


def story_scripts(scripts, breaks=None):
    """Every script holding story text, in a stable order."""
    if breaks is None:
        breaks = page_break_tags(scripts)
    return sorted(
        (key for key, script in scripts.items() if is_story(script, breaks)),
        key=_natural_key,
    )


def _natural_key(name):
    """
    Sort names the way a person would, so ``9`` precedes ``10``.

    Scenario files are usually numbered, and plain string ordering would put
    ``10_000.ks`` before ``9_000.ks`` and scramble the story.
    """
    parts = re.split(r"(\d+)", name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _targets(script):
    """Scripts referenced by this one through [call] or [jump]."""
    found = []
    for match in _TRANSFER.finditer(script.text):
        found.append(match.group(1).lower().lstrip("/").replace("\\", "/"))
    return found


def candidates(scripts, preferred=None, breaks=None):
    """
    Rank the scripts that might start the story, best guess first.

    A dispatcher that calls many others and is itself called by nobody is the
    classic shape of an entry script, so those sort to the front.
    """
    if breaks is None:
        breaks = page_break_tags(scripts)
    referenced = set()
    for script in scripts.values():
        for target in _targets(script):
            referenced.add(target)
            referenced.add(target.rsplit("/", 1)[-1])

    ranked = []
    for key, script in scripts.items():
        base = key.rsplit("/", 1)[-1]
        outgoing = len(_targets(script))
        # A script with no outgoing transfers can still be an entry if it
        # holds the story inline, which small games do.
        inline = story_score(script, breaks)
        if not outgoing and not inline:
            continue

        score = outgoing * 10 + min(inline, 200)
        if base not in referenced and key not in referenced:
            score += 500                      # nothing calls it: likely the root
        if base in _LIKELY_ENTRIES:
            score += 300
        if _NOT_STORY.search(key):
            score -= 400
        ranked.append((score, _natural_key(key), key))

    ranked.sort(key=lambda row: (-row[0], row[1]))
    order = [key for _score, _tie, key in ranked]

    # An explicit request always gets tried first.
    if preferred:
        want = preferred.lower().lstrip("/").replace("\\", "/")
        for key in list(order):
            if key == want or key.endswith("/" + want):
                order.remove(key)
                order.insert(0, key)
                break
    return order


def coverage(items):
    """
    Judge a walk by how much distinct story it reaches.

    Reaching *more* text is not the same as reaching it correctly. Some
    scripts are menu shells that re-enter the story through a different
    door, so walking from them replays whole chapters; that shows up as the
    same source line being emitted twice. Unique pages therefore count for
    the score and repeats count against it, which favours the script that
    tells the story once through.

    Returns ``(unique_pages, repeated_pages)``.
    """
    seen = set()
    repeats = 0
    for item in items:
        mark = getattr(item, "source", None), getattr(item, "number", None)
        if mark[0] is None:
            continue
        if mark in seen:
            repeats += 1
        else:
            seen.add(mark)
    return len(seen), repeats


def resolve(scripts, walk, preferred=None, limit=12, progress=None, breaks=None):
    """
    Pick the entry script that tells the most of the story exactly once.

    ``walk`` takes a script key and returns the items a walk from there
    produced. Candidates are tried in ranked order and scored on unique
    coverage less duplication; a candidate that reaches essentially all the
    story without repeating itself ends the search early.

    Returns ``(entry_key, items)``, or ``(None, [])`` if nothing yielded text.
    """
    if breaks is None:
        breaks = page_break_tags(scripts)
    available = sum(
        count_pages(scripts[key], breaks)
        for key in story_scripts(scripts, breaks)
    ) or 1

    best_key, best_items, best_score = None, [], 0
    for key in candidates(scripts, preferred, breaks)[:limit]:
        try:
            items = walk(key)
        except Exception:      # a bad guess must not end the run
            continue
        unique, repeats = coverage(items)
        if not unique:
            continue
        # Duplication is a symptom of entering by the wrong door, so it is
        # penalised rather than rewarded.
        score = unique - repeats
        if progress:
            progress(f"entry candidate {key}: {unique} pages, {repeats} repeated")
        if score > best_score:
            best_key, best_items, best_score = key, items, score
        if best_score >= available * 0.9:
            break               # covers the story cleanly; stop looking
    return best_key, best_items


def sweep(scripts, walk_script, progress=None, breaks=None):
    """
    Read every story script in order when following the game's flow fails.

    Some games start from a script that only exists outside the archives, or
    drive the story from engine code this reader cannot follow. Rather than
    give up, each story script is read in its own right and the results are
    concatenated in natural filename order — which is how scenario files are
    numbered, so it usually matches play order closely.

    ``walk_script`` takes a script key and returns the items from reading
    just that file. Anything already covered is skipped so a script reached
    from another is not repeated.
    """
    items = []
    seen = set()
    for key in story_scripts(scripts, breaks):
        try:
            produced = walk_script(key)
        except Exception:       # skip a script that will not parse
            continue
        fresh = []
        for item in produced:
            mark = getattr(item, "source", None), getattr(item, "number", None)
            if mark[0] is not None:
                if mark in seen:
                    continue
                seen.add(mark)
            fresh.append(item)
        if fresh:
            items.extend(fresh)
            if progress:
                progress(f"swept {key} ({len(fresh)} pages)")
    return items


def unreached(scripts, items, breaks=None):
    """
    Story scripts holding text that the walk never visited.

    Usually these are alternative routes or bonus scenes the flow does not
    reach from the entry script. Listing them lets the caller append their
    text instead of quietly dropping it.
    """
    covered = {getattr(item, "source", None) for item in items}
    missing = []
    for key in story_scripts(scripts, breaks):
        if scripts[key].name not in covered:
            missing.append(key)
    return missing
