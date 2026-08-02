#!/usr/bin/env pythonw
"""
Double-click launcher for the Game Text Extractor app.

The .pyw extension tells Windows to run this with pythonw.exe, so the window
opens on its own with no console behind it. All the work lives in gui.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gui import main

if __name__ == "__main__":
    sys.exit(main())
