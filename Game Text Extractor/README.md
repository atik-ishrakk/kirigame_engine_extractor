# Game Text Extractor

Reads the script text out of a KiriKiri (吉里吉里) visual novel and writes it to a
plain text file, ordered the way a player reads it.

## The app

Double-click **`GameTextExtractor.pyw`**.

A window opens with a Browse button for the game folder, a live log of what is
being read, and buttons to open the result when it finishes. It remembers the
folder and options you used last time. The game folder is the one holding the
`.xp3` files, normally the same folder as the game's `.exe`.

Options in the window:

- **Save as** — the output filename, default `game_text.txt`
- **Start script** — the script the story begins at, default `scr.ks`
- **Note the voice clip beside each spoken line** — adds the voice file per line

### Making a standalone .exe

To get a `GameTextExtractor.exe` that runs on a machine with no Python
installed, double-click **`build_exe.bat`** once. It installs PyInstaller if
needed and leaves the app at `dist\GameTextExtractor.exe`.

This step has to run on Windows, because PyInstaller cannot build a Windows
executable from another operating system. The built `.exe` writes its `output`
folder beside itself, so keep it somewhere you can write to.

If the build fails, everything PyInstaller printed is in `build\build.log`, and
the script quotes the lines mentioning a problem before it exits. Two causes
account for most failures: a Python install without tkinter, which the script
now checks for up front, and antivirus software quarantining the new `.exe`
before it can be written — if the build reports success but no file appears,
check your antivirus quarantine.

`build\` and `dist\` are rebuilt from scratch each run, so there is no need to
clear them by hand.

## Command line

Open Command Prompt in this folder and run:

```
extract.bat
```

It asks for the game folder, reads it, and writes the text to
`output\game_text.txt`. Quotes around the path are optional, and you can drag
the game folder onto `extract.bat` in Explorer instead of typing it.

To skip the prompt, pass the folder yourself:

```
extract.bat "C:\Users\mdati\Desktop\Shafe Project\Intimate Relationship with My Mother-in-Law -Carnal Desire Remote Work I Can't Tell My Wife-"
extract.bat "D:\Games\SomeOtherVN"
extract.bat "D:\Games\SomeOtherVN" --voice
```

`extract.bat` finds Python for you, trying `py -3`, then `python`, then
`python3`. If none of them is Python 3.8 or newer it says so and stops. The
`output` folder is created automatically next to the script, so the text file
always lands inside the project no matter which directory you ran from.

Python entry points are there if you prefer them:

```
python extract.py                      # uses the game folder set in extract.py
python extract.py "D:\Games\MyGame"    # any other KiriKiri game folder
python extract.py --voice              # annotate each line with its voice clip
python extract.py --out story.txt      # choose the output filename
python verify.py                       # run the structural self-checks
```

No third-party packages are needed — Python 3.8 or newer only.

## Layout

```
GameTextExtractor.pyw  double-click launcher for the app (no console window)
gui.py              the app window: folder picker, log, options
build_exe.bat       packages the app into a standalone .exe
extract.bat         Command Prompt launcher: finds Python, runs extract.py
extract.py          shared core: load, walk, write; also the CLI
verify.py           structural self-checks on the extraction
gametext/xp3.py     XP3 archive container reader
gametext/kag.py     script decoding and line/tag parsing
gametext/scenario.py walks the story in play order
gametext/writer.py  renders the transcript
output/             generated transcript
```

## How it works

**Container.** Game assets live in `.xp3` archives. Each holds a chunked index
(`File` → `info` + `segm`) naming every stored file and locating its bytes,
which may be split across zlib-compressed segments. `xp3.py` parses that index
and reassembles files. The scripts are in `data.xp3`; the other archives hold
audio, images, and video.

**Obfuscation.** The `.ks` scripts are UTF-16LE with every 16-bit code unit
XORed against a constant. The key differs per file, but each script begins with
a byte-order mark, so it falls out of the first code unit:
`key = first_unit XOR 0xFEFF`. All 97 scripts in this game are obfuscated this
way; `kag.py` also passes through plaintext UTF-16 or UTF-8 scripts unchanged.

**Reading order.** This is the part that takes care. A KiriKiri script is not
read top to bottom — an entry script calls the scenario files in sequence, and
`[jump]`/`[call]` move control around. `scenario.py` follows the same path the
engine does, starting at `scr.ks`, so lines come out in play order rather than
filename order.

Two details matter for correctness. `[call]` accepts a `target` label, and
honouring it is not optional: this game's ending calls back into
`mode_scenario.ks`, which itself calls the story entry script. Entering at line
0 instead of the given label re-runs the entire story and roughly triples the
output. Separately, `[iscript]`…`[endscript]` wraps raw engine code that would
otherwise be mistaken for dialogue.

**Choices.** Branches are drawn as `[exbutton]` widgets whose `onclick` handler
calls `ChJump`. One playthrough can only follow one branch, so the walker notes
the choice, then walks every route and labels the text with the route it belongs
to. Labels are visited at most once, so a shared ending is not duplicated.

**Pages.** `[name text="..."]` sets the speaker for the lines that follow;
`[tp]` ends an on-screen page. One page becomes one entry in the transcript,
with its speaker prefixed. Multi-line pages keep their line breaks, matching how
the engine stacks them in the text box.

## Verification

`verify.py` re-derives the expected results independently and checks eight
properties: every script text line is accounted for, no KAG tags or engine code
leak into the text, encoding is intact, no long page repeats (which would mean
the walker looped), every text-bearing scenario file is represented, branches
are walked, speaker names are well formed, and main-story order matches the
entry script's call sequence. All eight pass on this game: 2,937 pages from 97
scripts, 2,939 source lines in and 2,939 accounted for.

The app shares that same core, so the output is identical whichever front end
you use. The app's own logic — settings round-trip, the worker/queue protocol,
and the rule that widgets are only touched from the main thread — was tested
separately against a stand-in for tkinter.

## Notes on this game's text

The scripts carry English dialogue with Japanese production comments (`;`
lines: background, sound-effect, and voice-direction notes). Comments are
dropped as they are never shown to the player. A handful of lines contain
Japanese punctuation or short Japanese interjections that were left untranslated
in the release; these are preserved verbatim rather than normalised.

The speaker `Manae?s Husband` looks like a decoding fault but is not: the raw
script really contains `[name text="Manae?s Husband"]`, an apostrophe the game's
own localisation lost before release. Text is reproduced as the game stores it,
so flaws like this are passed through rather than silently corrected.

## Adapting to another game

The XP3 reader and script decoder are generic. If a different game's entry
script is not `scr.ks`, pass `--entry`. Games using a different obfuscation
scheme (some ship a custom `xp3filter`) need a new decode step in
`kag.decode_script`; the BOM-recovery trick only works for a constant XOR.
