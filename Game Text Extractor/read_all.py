#!/usr/bin/env python3
"""
Read every game in a folder and report what came out. Counts only, no text.

Useful for checking a change against more than one game at once, since the
whole point of the reader is that it should not be tuned to a single title.

Usage:
    python read_all.py                 # each game folder under D:\\HGAME
    python read_all.py "D:/Games"      # somewhere else
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract import ExtractionError, extract, find_archives, load_scripts
from gametext import discover, kag

DEFAULT_ROOT = Path(r"D:\HGAME")


def game_folders(root):
    """Folders under ``root`` that look like a game, plus ``root`` itself."""
    root = Path(root)
    if find_archives(root) and not any(
        find_archives(child) for child in root.iterdir() if child.is_dir()
    ):
        return [root]
    return sorted(
        (child for child in root.iterdir()
         if child.is_dir() and find_archives(child)),
        key=lambda p: p.name.lower(),
    )


def main(argv=None):
    argv = argv or sys.argv[1:]
    root = Path(argv[0]) if argv else DEFAULT_ROOT
    if not root.is_dir():
        print(f"Not a folder: {root}")
        return 1

    folders = game_folders(root)
    if not folders:
        print(f"No games with .xp3 archives found under {root}")
        return 1

    failures = 0
    for path in folders:
        # Keep the heading short; some of these folder names are very long.
        print(f"\n=== {path.name[:60]}")
        try:
            result = extract(path, out_name=f"{path.name[:40].strip()}.txt")
        except ExtractionError as exc:
            print(f"  FAILED: {str(exc).splitlines()[0]}")
            failures += 1
            continue
        except Exception as exc:
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            failures += 1
            continue

        for key in ("entry", "method", "scripts", "lines", "speakers",
                    "choices", "written"):
            print(f"  {key:9}: {result[key]}")

        # How much of the game's own story text the run accounted for. Over
        # 100% is normal: a page can hold several lines, and a speaker label
        # is not itself a page.
        scripts, _ = load_scripts(path)
        breaks = kag.page_break_tags(scripts)
        story = discover.story_scripts(scripts, breaks)
        pages = sum(discover.count_pages(scripts[k], breaks) for k in story)
        print(f"  {'coverage':9}: {result['lines']} lines / {pages} page tags "
              f"across {len(story)} story scripts")

    print(f"\n{len(folders) - failures}/{len(folders)} games read")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
