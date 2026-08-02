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

from gametext import ScenarioWalker, Script, Xp3Archive, Xp3Error, decode_script
from gametext.kag import iter_tags
from gametext.scenario import Choice, Line
from gametext.writer import write

# The Windows console is not UTF-8 by default, so a title or path holding
# Japanese characters would otherwise abort the run with UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):  # already fine, or not reconfigurable
        pass

# Default game folder, used when none is given on the command line.
GAME_DIR = Path(
    r"C:\Users\mdati\Desktop\Shafe Project"
    r"\Intimate Relationship with My Mother-in-Law "
    r"-Carnal Desire Remote Work I Can't Tell My Wife-"
)

DEFAULT_OUTPUT = "game_text.txt"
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


def load_scripts(game_dir, progress=None):
    """
    Decode every ``.ks`` script from the game's XP3 archives.

    Raises ``ExtractionError`` if the folder holds nothing usable.
    """
    archives = sorted(Path(game_dir).glob("*.xp3"))
    if not archives:
        raise ExtractionError(f"No .xp3 archives found in {game_dir}")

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

    if not scripts:
        detail = "; ".join(unreadable)
        raise ExtractionError(
            f"No .ks scripts found in the archives under {game_dir}"
            + (f" ({detail})" if detail else "")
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

    say(f"walking the story from {entry}")
    walker = ScenarioWalker(scripts, entry=entry)
    try:
        items = walker.walk()
    except FileNotFoundError as exc:
        raise ExtractionError(
            f"{exc}. Set the entry script to the one the story starts from."
        ) from exc

    lines = [item for item in items if isinstance(item, Line)]
    if not lines:
        raise ExtractionError(
            f"No text found starting from '{entry}'. "
            "Set the entry script to the one the story starts from."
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

    title = game_title(scripts)
    stats = {
        "Source": game_dir.name,
        "Scripts read": len(scripts),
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
        "--entry", default=SCENARIO_ENTRY, help="script the story starts from"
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
