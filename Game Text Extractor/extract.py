#!/usr/bin/env python3
"""
Read the script text out of a KiriKiri visual novel and write it to a file.

Usage:
    python extract.py                     # use GAME_DIR below
    python extract.py "D:/Games/MyGame"   # use another game folder
    python extract.py --game DIR --out story.txt --voice

The extracted transcript is written into this project's ``output`` folder.
"""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

def _project_dir():
    """
    Where the ``output`` folder belongs.

    Packaged by PyInstaller, ``__file__`` points inside a temporary unpack
    directory that is deleted on exit, so the transcript has to go beside the
    executable instead. Running normally, that is just this file's folder.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


PROJECT_DIR = _project_dir()

# Make the bundled package importable no matter where this is launched from,
# and ahead of the working directory so a stray "gametext" there cannot shadow it.
_SOURCE_DIR = str(Path(__file__).resolve().parent)
if _SOURCE_DIR not in sys.path:
    sys.path.insert(0, _SOURCE_DIR)

from gametext import (
    ScenarioWalker,
    Script,
    Xp3Archive,
    Xp3Error,
    decode_script,
    discover,
    kag,
)
from gametext.kag import iter_tags
from gametext.scenario import Choice, Line, Note
from gametext.writer import write

# The Windows console is not UTF-8 by default, so a title or path holding
# Japanese characters would otherwise abort the run with UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # already fine, or not reconfigurable
        pass

# Default game folder, used when none is given on the command line. The game
# itself lives on the D: drive; this is only a fallback for `python verify.py`.
GAME_DIR = Path(r"D:\HGAME\Intimate Relationship with My Mother-in-Law "
                r"-Carnal Desire Remote Work I Can't Tell My Wife-")

DEFAULT_OUTPUT = "game_text.txt"

# Preferred entry script. Only a hint: when a game does not have it, the
# reader works out where the story starts instead of giving up.
SCENARIO_ENTRY = "scr.ks"


class ExtractionError(Exception):
    """A problem the user can act on, reported without a traceback."""


def normalise_path(raw):
    """
    Tidy up a folder path that came from a command line or a pasted prompt.

    The launcher hands the path straight through, so it can still be wrapped
    in quotes or carry stray spaces. Windows also tolerates trailing
    separators, which are removed so the folder test behaves predictably.
    """
    text = str(raw).strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    # Leave a bare drive root such as C:\ intact.
    while len(text) > 3 and text[-1] in "\\/":
        text = text[:-1].rstrip()
    return text


def _archive_order(path):
    """
    Sort key placing patch archives last.

    Games ship fixes and translations in ``patch.xp3``, ``patch2.xp3`` and so
    on, meant to override the base archive, so reading them last lets the
    later copy of a script win. Numbers compare numerically, and an
    unnumbered ``patch.xp3`` counts as 0 so it does not sort past ``patch10``.
    """
    name = path.name.lower()
    stem = name[:-4] if name.endswith(".xp3") else name
    is_patch = 1 if stem.startswith("patch") else 0
    match = re.match(r"^(.*?)(\d*)$", stem)
    prefix, digits = match.group(1), match.group(2)
    return (is_patch, prefix, int(digits) if digits else 0)


def find_archives(game_dir):
    """
    Locate the game's XP3 archives.

    People point at the folder they downloaded, which often holds the actual
    game folder one or two levels down, so the search widens rather than
    failing on the first miss.
    """
    game_dir = Path(game_dir)
    found = sorted(game_dir.glob("*.xp3"), key=_archive_order)
    if found:
        return found
    for depth in ("*/*.xp3", "*/*/*.xp3", "*/*/*/*.xp3"):
        found = sorted(game_dir.glob(depth), key=_archive_order)
        if found:
            return found
    return []


def find_loose_scripts(game_dir, limit=4000):
    """
    Find ``.ks`` scripts sitting on disk rather than inside an archive.

    Unpacked or patched games often leave scripts loose in a folder, and the
    engine reads those in preference to the archived copies.
    """
    game_dir = Path(game_dir)
    found = []
    for pattern in ("*.ks", "*/*.ks", "*/*/*.ks", "*/*/*/*.ks"):
        for path in game_dir.glob(pattern):
            if path.is_file():
                found.append(path)
                if len(found) >= limit:
                    return found
    return found


def load_scripts(game_dir, progress=None):
    """
    Decode every ``.ks`` script belonging to the game.

    Archives are read first, then any loose scripts on disk override them,
    matching how the engine resolves a patched game.

    Raises ``ExtractionError`` if the folder holds nothing usable.
    """
    game_dir = Path(game_dir)
    archives = find_archives(game_dir)
    loose = find_loose_scripts(game_dir)
    if not archives and not loose:
        raise ExtractionError(
            f"No .xp3 archives or .ks scripts found in {game_dir}\n"
            "       Point this at the game's own folder, the one holding its "
            ".exe and .xp3 files."
        )

    scripts = {}
    used = []
    unreadable = []
    for archive_path in archives:
        try:
            archive = Xp3Archive(archive_path)
        except Xp3Error:
            continue  # placeholder archives (e.g. movie.xp3) are not containers
        except OSError as exc:
            unreadable.append(f"{archive_path.name}: {exc.strerror or exc}")
            continue
        found = 0
        for entry in archive.iter_matching(".ks"):
            try:
                text = decode_script(archive.read(entry))
            except Exception:  # one damaged entry must not sink the whole run
                continue
            scripts[entry.name.lower()] = Script(entry.name, text)
            found += 1
        if found:
            used.append(f"{archive_path.name} ({found} scripts)")
            if progress:
                progress(f"read {archive_path.name} ({found} scripts)")

    # Loose scripts on disk override archived ones, as the engine does.
    loose_found = 0
    for path in loose:
        try:
            text = decode_script(path.read_bytes())
        except Exception:
            continue
        try:
            name = str(path.relative_to(game_dir)).replace("\\", "/")
        except ValueError:
            name = path.name
        scripts[name.lower()] = Script(name, text)
        loose_found += 1
    if loose_found:
        used.append(f"{loose_found} loose .ks scripts on disk")
        if progress:
            progress(f"read {loose_found} loose .ks scripts on disk")

    if not scripts:
        detail = "; ".join(unreadable)
        raise ExtractionError(
            f"Found archives under {game_dir} but no .ks scripts inside them.\n"
            "       The game may store its scripts in a form this tool does not "
            "read yet, such as a custom xp3filter."
            + (f"\n       Unreadable: {detail}" if detail else "")
        )
    return scripts, used


def game_title(scripts):
    """Pull the display title out of ``_first.ks`` if it is there."""
    for script in scripts.values():
        if not script.name.lower().endswith("_first.ks"):
            continue
        for line in script.lines:
            for name, attrs in iter_tags(line):
                if name.lower() == "title" and attrs.get("name"):
                    return attrs["name"]
    return "Extracted game text"


def read_story(scripts, entry=SCENARIO_ENTRY, progress=None):
    """
    Read the game's text, working out how the story is put together.

    Games differ in where the story starts and whether its flow can be
    followed at all, so three strategies are tried in order of fidelity:

      1. walk from ``entry`` when the game really has that script
      2. otherwise work out which script starts the story and walk that
      3. failing both, read every story script in filename order

    Whatever succeeds, any story script the walk never reached is appended
    afterwards, labelled, so no dialogue is silently dropped.

    Returns ``(items, entry_used, method)``.
    """
    def say(message):
        if progress:
            progress(message)

    # Which tags end a page differs per game, so read it from the game's own
    # macro definitions once and let every stage share the answer.
    breaks = kag.page_break_tags(scripts)

    def walk_from(key):
        return ScenarioWalker(scripts, entry=key, breaks=breaks).walk()

    items, used, method = [], None, "walk"

    # Blank, "auto" or "-" all mean: do not assume, work it out.
    entry = (entry or "").strip()
    if entry.lower() in ("", "auto", "-", "none"):
        entry = None

    wanted = ScenarioWalker(scripts, entry=entry)._script(entry) if entry else None
    if wanted is not None:
        say(f"walking the story from {entry}")
        items = walk_from(entry)
        used = entry

    if not any(isinstance(item, Line) for item in items):
        if entry and wanted is None:
            say(f"{entry} is not in this game; looking for the story entry point")
        used, items = discover.resolve(
            scripts, walk_from, preferred=entry, progress=progress, breaks=breaks
        )
        if used:
            say(f"story starts from {used}")
            method = "detected"

    if not any(isinstance(item, Line) for item in items):
        say("could not follow the game's flow; reading every story script in order")
        items = discover.sweep(
            scripts,
            lambda key: ScenarioWalker(scripts, entry=key, breaks=breaks).walk_one(),
            progress=progress,
            breaks=breaks,
        )
        used, method = None, "sweep"
        if items:
            items.insert(0, Note(
                "The game's flow could not be followed, so scripts are listed in "
                "filename order rather than play order."
            ))

    # Sweep already covers everything, so only a walk can leave text behind.
    if method != "sweep" and items:
        missing = discover.unreached(scripts, items, breaks)
        if missing:
            say(f"{len(missing)} story scripts were not reached; appending them")
            extra = discover.sweep(
                {key: scripts[key] for key in missing},
                lambda key: ScenarioWalker(
                    scripts, entry=key, breaks=breaks
                ).walk_one(),
                breaks=breaks,
            )
            if extra:
                walked = sum(1 for item in items if isinstance(item, Line))
                found = sum(1 for item in extra if isinstance(item, Line))
                # Describe the recovered text by how much of the whole it is:
                # a little is probably bonus content, a lot means the story
                # itself was not fully reachable by following the flow.
                if found > walked:
                    note = (
                        "Most of the text below could not be reached by following "
                        "the game's flow, so it is listed in filename order. It is "
                        "still the game's own text, but the order may not match "
                        "play order."
                    )
                else:
                    note = (
                        "Text below was not reached by following the story, so it is "
                        "likely bonus or unused scenes. Order is by filename."
                    )
                items.append(Note(note))
                items.extend(extra)
                method = "partial" if found > walked else method

    return items, used, method


def extract(
    game_dir,
    out_name=DEFAULT_OUTPUT,
    entry=SCENARIO_ENTRY,
    show_voice=False,
    progress=None,
):
    """
    Read the game text and write the transcript. Shared by the CLI and the app.

    ``progress`` is an optional callable taking one message string; the app
    uses it to fill its log while the work runs on a background thread.
    Returns a summary dict. Raises ``ExtractionError`` on anything actionable.
    """
    def say(message):
        if progress:
            progress(message)

    game_dir = Path(normalise_path(game_dir))
    if not game_dir.is_dir():
        raise ExtractionError(
            f"Game folder not found: {game_dir}\n"
            "       Check the path and try again."
        )

    say(f"reading {game_dir.name}")
    scripts, archives = load_scripts(game_dir, progress=progress)

    items, entry_used, method = read_story(scripts, entry=entry, progress=progress)

    lines = [item for item in items if isinstance(item, Line)]
    if not lines:
        raise ExtractionError(
            "No story text found in this game. The scripts were read, but none "
            "of them hold dialogue this reader recognises.\n"
            "       If you know which script the story starts from, pass it as "
            "the start script."
        )

    choices = [item for item in items if isinstance(item, Choice)]
    speakers = Counter(item.speaker for item in lines if item.speaker)
    narration = sum(1 for item in lines if not item.speaker)
    voiced = sum(1 for item in lines if item.voice)

    out_dir = PROJECT_DIR / "output"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExtractionError(
            f"Could not create {out_dir}: {exc.strerror or exc}"
        ) from exc

    # Guard against a filename that would escape the output folder.
    safe_name = Path(str(out_name).strip() or DEFAULT_OUTPUT).name
    out_path = out_dir / safe_name

    reading = {
        "walk": f"followed the game's flow from {entry_used}",
        "detected": f"followed the game's flow from {entry_used} (found automatically)",
        "partial": f"followed the game's flow from {entry_used}, then read the "
                   "scripts it could not reach in filename order",
        "sweep": "scripts read in filename order; the game's flow could not be followed",
    }[method]

    title = game_title(scripts)
    stats = {
        "Source": game_dir.name,
        "Scripts read": len(scripts),
        "Reading order": reading,
        "Text lines": len(lines),
        "Dialogue lines": len(lines) - narration,
        "Narration lines": narration,
        "Voiced lines": voiced,
        "Branch points": len(choices),
        "Speakers": ", ".join(f"{n} ({c})" for n, c in speakers.most_common()),
    }

    say(f"writing {safe_name}")
    try:
        written = write(out_path, items, title, stats, show_voice=show_voice)
    except OSError as exc:
        raise ExtractionError(
            f"Could not write {out_path}: {exc.strerror or exc}. "
            "If the file is open in another program, close it and try again."
        ) from exc

    return {
        "title": title,
        "game_dir": game_dir,
        "out_path": out_path,
        "out_dir": out_dir,
        "archives": archives,
        "scripts": len(scripts),
        "lines": len(lines),
        "speakers": len(speakers),
        "choices": len(choices),
        "written": written,
        "entry": entry_used,
        "method": method,
        "reading": reading,
    }


def run(args):
    """Command-line front end: print what ``extract`` did."""
    print(f"Game folder : {normalise_path(args.game or args.game_opt or GAME_DIR)}")
    result = extract(
        args.game or args.game_opt or GAME_DIR,
        out_name=args.out,
        entry=args.entry,
        show_voice=args.voice,
    )
    for line in result["archives"]:
        print(f"  read      : {line}")
    print(f"\nTitle       : {result['title']}")
    print(f"Read as     : {result['reading']}")
    print(f"Text lines  : {result['lines']}")
    print(f"Speakers    : {result['speakers']}")
    print(f"Written     : {result['out_path']}  ({result['written']} lines)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "game", nargs="?", default=None, help="game folder (contains the .xp3 files)"
    )
    parser.add_argument("--game", dest="game_opt", default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--out", default=DEFAULT_OUTPUT, help=f"output filename (default {DEFAULT_OUTPUT})"
    )
    parser.add_argument(
        "--entry",
        default=SCENARIO_ENTRY,
        help="script the story starts from; use 'auto' to work it out (default: "
             f"try {SCENARIO_ENTRY}, then work it out)",
    )
    parser.add_argument(
        "--voice", action="store_true", help="annotate lines with their voice clip"
    )
    args = parser.parse_args(argv)

    try:
        run(args)
    except ExtractionError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
