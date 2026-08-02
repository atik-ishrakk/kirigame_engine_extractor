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
- **Start script** — leave it on `auto` and the script the story begins at is
  worked out for you. Only name one if you already know the game's layout.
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
python extract.py --entry auto         # work out where the story starts
python extract.py --entry boot.ks      # start from a script you name
python verify.py                       # run the structural self-checks
```

`--entry` is a hint, not a requirement. Naming a script that the game does not
have is no longer fatal: the reader says so and works out the starting point
itself. `--entry auto` skips the hint entirely. Each run prints a `Read as` line
telling you which reading order produced the file.

No third-party packages are needed — Python 3.8 or newer only.

## Layout

```
GameTextExtractor.pyw  double-click launcher for the app (no console window)
gui.py              the app window: folder picker, log, options
build_exe.bat       packages the app into a standalone .exe
extract.bat         Command Prompt launcher: finds Python, runs extract.py
extract.py          shared core: load, read, write; also the CLI
verify.py           structural self-checks on the extraction
read_all.py         reads every game folder under one directory, for comparison
gametext/xp3.py     XP3 archive container reader
gametext/kag.py     script decoding and line/tag parsing
gametext/discover.py works out which scripts hold story and where it starts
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

Finding the archives is itself a small problem, because people point at the
folder they downloaded rather than the game folder one or two levels inside it,
so the search widens by a level at a time instead of failing on the first miss.
Archives are read in name order with one exception: anything called `patch*.xp3`
is read last, since patches and fan translations are meant to override the base
archive. Numbers compare numerically, so `patch2` precedes `patch10` and a
plain `patch.xp3` counts as zero rather than sorting past both. Loose `.ks`
files sitting on disk are read after every archive and override them, which is
the order the engine itself resolves.

**Which scripts hold story.** Folder and file names are a poor guide across
games — one ships its story in `scenario/`, another in `script/`, another loose
in the root — so the decision rests on structure instead. Story scripts break
their text into on-screen pages so the player can read it; engine plugins and
configuration barely do, because almost nothing about them is read on screen.

*Which tag* does the paging is itself game-specific, and that matters more than
it sounds. Games rarely call KAG's `[p]` directly — they define a macro over it
and use that everywhere, so one game pages with `[tp]` and another with `[pc]`
while both are `[p]` underneath. So the tag is read from the game's own
`[macro]` definitions rather than assumed, following definitions through each
other so a macro wrapping a macro still resolves. Assuming `[tp]` scores every
one of the second game's story scripts at zero, so none is recognised as story
at all; walking it anyway runs the pages together and yields 1,062 merged blocks
where the game has 5,799 pages.

On the first game the separation is stark: 2,940 page breaks across the 28 story
scripts against 8 in everything else, and none at all in `plugin_ks/`. Selecting
on that rather than on names keeps 4,663 lines of plugin code out of the
transcript while still working on a game laid out differently.

Structure does not quite carry it alone, though, and it is worth saying so
plainly. A small name blocklist sits in front of the scoring for engine files
that do page a little text — `command.ks`, `config.ks`, `history.ks`, a
`plugin/` or `macro/` folder — which is where those 8 stray page breaks come
from. It is a backstop for known engine conventions rather than the primary
test, and a game using different names for the same furniture would fall through
it; the structural score is what keeps that from mattering much.

**Obfuscation and encoding.** In this game the `.ks` scripts are UTF-16LE with
every 16-bit code unit XORed against a constant. The key differs per file, but
each script begins with a byte-order mark, so it falls out of the first code
unit: `key = first_unit XOR 0xFEFF`. All 97 scripts here are obfuscated this way.

Other games are not, and guessing wrong produces mojibake rather than an error,
so `kag.py` does not guess. An explicit byte-order mark is trusted outright.
Without one it decodes the bytes every plausible way — de-XORed UTF-16, plain
UTF-8, CP932 (Shift-JIS), UTF-16LE, EUC-JP — and scores each result on whether it
looks like a KAG script: KAG punctuation present, characters drawn from ASCII,
kana, kanji and full-width ranges rather than control codes, private-use area or
stray surrogates. The highest score wins. Ten encodings are covered by the test
suite, and empty or random bytes are handled without a crash.

**Reading order.** This is the part that takes care. A KiriKiri script is not
read top to bottom — an entry script calls the scenario files in sequence, and
`[jump]`/`[call]` move control around. `scenario.py` follows the same path the
engine does, so lines come out in play order rather than filename order.

Which script the story starts from differs between games, so it is worked out
rather than assumed. `discover.py` looks at every script's structure — does it
page text, does it call or jump to others, is it reached by anything else — and
scores the candidates, preferring an unreached script that reaches the most
story. A named `--entry` is honoured when it exists; when it does not, detection
takes over rather than failing.

The score rewards *unique* text and subtracts repeats, rather than taking the
candidate that yields the most text. A wrapper script that re-enters the story
would otherwise look like the best entry point while actually duplicating it,
and more text is not better text.

That penalty is now a second line of defence rather than the thing doing the
work: the walker refuses to re-enter a label it has already run, so on this game
both `scr.ks` and the `mode_scenario.ks` wrapper that calls into it produce the
same 2,937 pages with nothing repeated. The penalty is kept because it costs
nothing and covers the case where a game duplicates by some route the visited
sets do not catch.

If no flow can be followed at all, every story script is read in natural
filename order instead (so `scene_2` precedes `scene_10`), and the transcript
says so in its header and in a note at the top. Any story script the flow never
reached is appended afterwards under its own heading, so nothing is silently
dropped. The header's "Reading order" line always states which of the three
routes produced the file.

Two details matter for correctness. `[call]` accepts a `target` label, and
honouring it is not optional: the first game's ending calls back into
`mode_scenario.ks`, which itself calls the story entry script. Entering at line
0 instead of the given label re-runs the entire story and roughly triples the
output. Separately, `[iscript]`…`[endscript]` wraps raw engine code that would
otherwise be mistaken for dialogue.

One parsing detail bit here too. A tag's attribute value can itself contain a
closing bracket, because TJS expressions are passed as quoted strings:
`[eval exp="sf[mp.storage]=true"]`. Matching a tag as "everything up to the next
`]`" cuts it short at the inner bracket and leaves `=true"]` behind as apparent
on-screen text, so a tag body is instead a run of quoted strings and ordinary
characters, and only an unquoted `]` closes it. That leak was also enough to make
a pure macro-definition file look like a story script.

**Choices.** Games express a branch in whichever of KAG's several notations the
author preferred, and the same game often mixes them: an `[exbutton]` whose
`onclick` handler calls `ChJump`, a `[button target=*label]` on a title screen,
or a `[link storage="next.ks" target=*label]` mid-chapter. All three are
collected, including the cross-file form. One playthrough can only follow one
branch, so the walker notes the choice, then walks every route and labels the
text with the route it belongs to. Labels are visited at most once, so a shared
ending is not duplicated.

`[s]` stops the engine until the player picks one of the widgets defined just
above it, which makes it a branch point rather than an ending — treating it as a
plain stop cut 443 pages off the middle of one chapter. A conditional
`[jump cond="..."]` does not end its script either, because the condition can be
false; reading on is what covers the other outcome, and that is how two stacked
conditional jumps reach both of their destinations. Getting that wrong left one
of the second game's two endings unread.

**Pages and speakers.** One on-screen page becomes one entry in the transcript,
with its speaker prefixed. Multi-line pages keep their line breaks, matching how
the engine stacks them in the text box.

`[name text="..."]` sets the speaker where a game uses it. Not all do: the
second game here has no `[name]` tags at all and instead writes the speaker as a
short label immediately before an `[indent]`, which is what pushes the dialogue
clear of the name on screen. That convention is recognised too — a run of text
before `[indent]` that is short and carries no sentence punctuation is taken as
the speaker rather than as a line of dialogue. That is what attributes 1,034 of
that game's 5,799 pages to the five characters who speak them, where reading
`[name]` alone would have left every page unattributed. An explicit `[name]`
still wins wherever one is present.

A line is walked in segments rather than classified as either text or markup,
because the two share a line freely: `ここだよ[pc]` is a line of dialogue *and*
the page break that ends it. Handling them separately loses whichever came
second, which in the second game meant every one of its 4,769 page breaks.

## Verification

`verify.py` re-derives the expected results independently and checks eight
properties: all reachable script text is accounted for, no KAG tags or engine
code leak into the text, encoding is intact, no source line is emitted twice
(which would mean the walker looped), every text-bearing story file is
represented, branches are walked, speaker names are well formed, and main-story
order matches the entry script's call sequence.

All eight pass on both games. The first reads 2,937 pages from 28 story scripts,
with 2,939 text segments found in the files it reached and 2,939 accounted for
in the output. The second reads 5,799 pages from 26 story scripts covering all
25 of its chapters, with 11,914 segments reachable and 11,922 emitted — the
extra eight are a CG gallery's pager links, which the menu legitimately re-shows
each time it loops back on itself.

Two of those checks are worth stating precisely, because the loose version of
each reports a failure that is not one. Text is counted in *segments*, not
lines: `[r]` splits one script line into several, and a speaker label before
`[indent]` is consumed rather than shown, so comparing lines against segments
looks like a 2.5× discrepancy on a game that uses either. And a loop is
identified by the same `(file, line)` being emitted twice, not by the same words
appearing twice — the second game's two endings share their opening passage
verbatim, which is the game's own doing and not a fault in reading it.

It checks whatever the extractor actually read rather than an assumed starting
point, and identifies the story files structurally — using the game's own
page-break tags — so the checks stay meaningful on a game with no `scr.ks`. Its
first line reports the entry script used, the reading order, and how many story
scripts were found.

`read_all.py` runs the extractor over every game folder under a directory
(`D:\HGAME` by default) and reports counts for each, which is the quicker way to
check that a change has not regressed one game while fixing another.

Having two games that share almost none of their conventions is what the checks
rest on, and it is worth being clear about which parts of the reader that
actually exercises. Between them the two cover both page-break dialects, a
present and an absent `scr.ks`, `[name]` tags and the indent convention, all
three branch notations, chapter-to-chapter jump chaining, conditional jumps, and
obfuscated as well as plain scripts. The paths they do *not* reach are the
degenerate ones — a game with no followable flow at all, and encodings neither
game uses — which were confirmed by hand rather than by a standing test. Those
are the places to be careful when adapting this to a third game.

The app shares that same core, so the output is identical whichever front end
you use.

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

Point it at another KiriKiri game folder and it should read it as it stands.
Nothing is hardcoded to this title any more: the archives are found however deep
they sit, the encoding is worked out per script, story files are told apart from
engine code by structure, and the starting point is detected when the named one
is absent. There is no need to pass `--entry` unless you already know the
layout and want to override the choice.

Two limits are worth knowing. A game shipping a custom `xp3filter` encrypts its
archives with a scheme unique to that release, and needs a decode step added to
`kag.decode_script` — the byte-order-mark trick only recovers a constant XOR.
And a story whose flow is driven from compiled engine code rather than
`[call]`/`[jump]` cannot be walked; that falls back to filename order, which the
transcript states plainly in its header rather than passing off as play order.
