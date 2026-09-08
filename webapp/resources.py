"""Where the files that ship with the program actually are.

`Path(__file__).parent` is right when running from a checkout and wrong inside a
bundle. PyInstaller unpacks the data files somewhere of its own choosing and tells
the program where through `sys._MEIPASS`, so any path built from `__file__` points
at nothing once the app is frozen. That failure only appears at packaging time,
which is exactly why it is worth having one function for it from the start.
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """True when running from a packaged executable rather than from source."""
    return getattr(sys, "frozen", False)


def bundled(*parts: str) -> Path:
    """A file that ships with the program, wherever it happens to live.

    Frozen, that is the directory PyInstaller unpacked into. From a checkout, it is
    the directory this module sits in.
    """
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root.joinpath(*parts)
