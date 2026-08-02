#!/usr/bin/env python3
"""
Desktop front end for the Game Text Extractor.

Double-click GameTextExtractor.pyw to open it, or run ``python gui.py``.

The extraction itself lives in extract.py; this module only puts a window
around it. The work runs on a background thread so the window stays
responsive, and progress messages come back through a queue that the main
thread drains — tkinter widgets must only be touched from the main thread.
"""

import json
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText
except ImportError:  # depends on how Python was built
    _MISSING_TK = (
        "This app needs tkinter, which is missing from this Python install.\n\n"
        "On Windows, reinstall Python from python.org leaving the default "
        "options ticked.\n\n"
        "In the meantime extract.bat does the same job in a console window."
    )
    # Started from the .pyw there is no console, so a printed message would go
    # unseen and the app would look like it simply failed to open. Ask Windows
    # for a message box instead, which needs nothing beyond the standard lib.
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, _MISSING_TK, "Game Text Extractor", 0x10
            )
        except Exception:
            pass
    raise SystemExit(_MISSING_TK)

from extract import (
    DEFAULT_OUTPUT,
    GAME_DIR,
    PROJECT_DIR,
    ExtractionError,
    extract,
    normalise_path,
)

APP_NAME = "Game Text Extractor"
POLL_MS = 80


def settings_file():
    """
    Per-user file remembering the last folder and options.

    Kept outside the project so it survives rebuilds and stays writable even
    when the app sits somewhere read-only such as Program Files.
    """
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "GameTextExtractor" / "settings.json"
    return Path.home() / ".config" / "game-text-extractor" / "settings.json"


def load_settings():
    """Read saved settings, falling back to defaults if anything is off."""
    defaults = {
        "game_dir": str(GAME_DIR),
        "out_name": DEFAULT_OUTPUT,
        # "auto" means: work out where the story starts. Naming a script here
        # only helps when you already know the game's layout.
        "entry": "auto",
        "show_voice": False,
    }
    try:
        with open(settings_file(), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        if isinstance(saved, dict):
            for key in defaults:
                if key in saved and isinstance(saved[key], type(defaults[key])):
                    defaults[key] = saved[key]
    except (OSError, ValueError):
        pass  # first run, or the file is unreadable; defaults are fine
    return defaults


def save_settings(values):
    """Best-effort save. Never let a settings problem interrupt the app."""
    try:
        path = settings_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(values, handle, indent=2)
    except OSError:
        pass


def reveal(target):
    """Open a file or folder in the desktop's file manager."""
    target = Path(target)
    if sys.platform == "win32":
        os.startfile(str(target))  # noqa: S606 - path is ours, not user input
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


class ExtractorApp:
    """The application window."""

    def __init__(self, root):
        self.root = root
        self.messages = queue.Queue()
        self.worker = None
        self.result = None

        saved = load_settings()
        self.game_dir = tk.StringVar(value=saved["game_dir"])
        self.out_name = tk.StringVar(value=saved["out_name"])
        self.entry_script = tk.StringVar(value=saved["entry"])
        self.show_voice = tk.BooleanVar(value=saved["show_voice"])
        self.status = tk.StringVar(value="Choose the game folder, then press Extract.")

        root.title(APP_NAME)
        root.minsize(680, 520)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        self._build(root)
        self._refresh_output_buttons()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(POLL_MS, self._drain)

    # ---------------------------------------------------------------- layout

    def _build(self, root):
        frame = ttk.Frame(root, padding=12)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(frame, text="Game folder").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.folder_entry = ttk.Entry(frame, textvariable=self.game_dir)
        self.folder_entry.grid(row=0, column=1, sticky="ew", padx=(8, 8), pady=(0, 4))
        self.browse_button = ttk.Button(frame, text="Browse...", command=self.browse)
        self.browse_button.grid(row=0, column=2, sticky="ew", pady=(0, 4))

        ttk.Label(
            frame,
            text="The folder holding the game's .xp3 files, usually next to its .exe.",
            foreground="#666666",
        ).grid(row=1, column=1, columnspan=2, sticky="w", padx=(8, 0), pady=(0, 10))

        options = ttk.LabelFrame(frame, text="Options", padding=10)
        options.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        options.columnconfigure(1, weight=1)
        options.columnconfigure(3, weight=1)

        ttk.Label(options, text="Save as").grid(row=0, column=0, sticky="w")
        ttk.Entry(options, textvariable=self.out_name, width=24).grid(
            row=0, column=1, sticky="ew", padx=(8, 16)
        )
        ttk.Label(options, text="Start script").grid(row=0, column=2, sticky="w")
        ttk.Entry(options, textvariable=self.entry_script, width=14).grid(
            row=0, column=3, sticky="ew", padx=(8, 0)
        )
        ttk.Label(
            options,
            text='Leave "Start script" as auto unless you know which script the '
                 "story begins at.",
            foreground="#666666",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Checkbutton(
            options,
            text="Note the voice clip beside each spoken line",
            variable=self.show_voice,
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        actions = ttk.Frame(frame)
        actions.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        actions.columnconfigure(3, weight=1)

        self.run_button = ttk.Button(actions, text="Extract text", command=self.start)
        self.run_button.grid(row=0, column=0)
        self.open_folder_button = ttk.Button(
            actions, text="Open output folder", command=self.open_folder
        )
        self.open_folder_button.grid(row=0, column=1, padx=(8, 0))
        self.open_file_button = ttk.Button(
            actions, text="Open text file", command=self.open_file
        )
        self.open_file_button.grid(row=0, column=2, padx=(8, 0))

        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(0, 8))

        self.log = ScrolledText(
            frame, height=16, wrap="word", state="disabled", font=("Consolas", 9)
        )
        self.log.grid(row=5, column=0, columnspan=3, sticky="nsew")

        ttk.Label(frame, textvariable=self.status, foreground="#333333").grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

    # --------------------------------------------------------------- actions

    def browse(self):
        current = normalise_path(self.game_dir.get())
        start = current if Path(current).is_dir() else str(Path.home())
        chosen = filedialog.askdirectory(
            title="Select the game folder (the one with the .xp3 files)",
            initialdir=start,
        )
        if chosen:
            self.game_dir.set(os.path.normpath(chosen))

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        folder = normalise_path(self.game_dir.get())
        if not folder:
            messagebox.showwarning(APP_NAME, "Choose the game folder first.")
            return

        self._remember()
        self._clear_log()
        self._set_running(True)
        self.status.set("Working...")
        self.say(f"game folder: {folder}")

        self.worker = threading.Thread(
            target=self._work,
            args=(
                folder,
                self.out_name.get(),
                self.entry_script.get(),
                bool(self.show_voice.get()),
            ),
            daemon=True,
        )
        self.worker.start()

    def _work(self, folder, out_name, entry, show_voice):
        """Runs on the worker thread. Talks to the window only via the queue."""
        try:
            result = extract(
                folder,
                out_name=out_name or DEFAULT_OUTPUT,
                # A blank field means "work it out", not "use scr.ks".
                entry=entry,
                show_voice=show_voice,
                progress=lambda msg: self.messages.put(("log", msg)),
            )
            self.messages.put(("done", result))
        except ExtractionError as exc:
            self.messages.put(("error", str(exc)))
        except Exception as exc:  # a bug here should still reach the user
            self.messages.put(("error", f"Unexpected problem: {exc}"))

    def _drain(self):
        """Move queued worker messages onto the window. Main thread only."""
        try:
            while True:
                kind, payload = self.messages.get_nowait()
                if kind == "log":
                    self.say(payload)
                elif kind == "done":
                    self._finish(payload)
                elif kind == "error":
                    self._fail(payload)
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._drain)

    def _finish(self, result):
        self.result = result
        self._set_running(False)
        self.say("")
        self.say(f"title        : {result['title']}")
        self.say(f"scripts read : {result['scripts']}")
        self.say(f"read as      : {result['reading']}")
        self.say(f"text lines   : {result['lines']}")
        self.say(f"speakers     : {result['speakers']}")
        self.say(f"branches     : {result['choices']}")
        self.say(f"written      : {result['out_path']}")
        self.status.set(f"Done — {result['lines']} lines written to {result['out_path'].name}")
        self._refresh_output_buttons()

    def _fail(self, message):
        self._set_running(False)
        self.say("")
        self.say(f"ERROR: {message}")
        self.status.set("Extraction failed.")
        messagebox.showerror(APP_NAME, message)

    def open_folder(self):
        target = self.result["out_dir"] if self.result else PROJECT_DIR / "output"
        if not Path(target).is_dir():
            messagebox.showinfo(APP_NAME, "Nothing extracted yet.")
            return
        reveal(target)

    def open_file(self):
        target = self.result["out_path"] if self.result else self._existing_output()
        if not target or not Path(target).is_file():
            messagebox.showinfo(APP_NAME, "Nothing extracted yet.")
            return
        reveal(target)

    def on_close(self):
        self._remember()
        self.root.destroy()

    # ---------------------------------------------------------------- helpers

    def say(self, message):
        stamp = datetime.now().strftime("%H:%M:%S")
        text = f"[{stamp}] {message}" if message else ""
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _set_running(self, running):
        state = "disabled" if running else "normal"
        self.run_button.configure(state=state)
        self.browse_button.configure(state=state)
        if running:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _existing_output(self):
        candidate = PROJECT_DIR / "output" / (self.out_name.get().strip() or DEFAULT_OUTPUT)
        return candidate if candidate.is_file() else None

    def _refresh_output_buttons(self):
        has_folder = (PROJECT_DIR / "output").is_dir()
        has_file = self.result is not None or self._existing_output() is not None
        self.open_folder_button.configure(state="normal" if has_folder else "disabled")
        self.open_file_button.configure(state="normal" if has_file else "disabled")

    def _remember(self):
        save_settings(
            {
                "game_dir": self.game_dir.get(),
                "out_name": self.out_name.get(),
                "entry": self.entry_script.get(),
                "show_voice": bool(self.show_voice.get()),
            }
        )


def main():
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.2)  # sharper text on high-DPI displays
    except tk.TclError:
        pass
    ExtractorApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
