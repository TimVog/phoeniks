"""The native title bar in the theme the page shows.

The pill in the header switches the page between light and dark, and without this the
window's own frame stayed in whatever the system drew: on Windows always light. Each
platform has one documented way to ask for a dark frame, and both keep the native frame
with its snapping, resizing and buttons.

macOS: the application's appearance, Aqua or Dark Aqua, or none to follow the desktop.
It reaches every window the program opens, the manual and the file dialogs included.

Windows: DwmSetWindowAttribute on every top-level window of this process. Dark mode
needs Windows 10 20H1 or later, the caption colour Windows 11, and an older system
keeps its light frame without complaint.

Anything that fails here leaves the frame as it was. A light title bar is not worth an
error.
"""

from __future__ import annotations

import os
import re
import sys

# DWMWINDOWATTRIBUTE values. 19 is the same switch before Windows 10 20H1.
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_WM_NCACTIVATE = 0x0086


def apply(chosen: str, dark: bool, caption: str | None = None, text: str | None = None) -> None:
    """The title bars in the page's theme.

    chosen is the page's choice, "light", "dark" or "auto" while it follows the desktop,
    and dark whether dark is what shows. caption and text are the header's ground and ink
    as #rrggbb, used where the system can colour the bar itself.
    """
    try:
        if sys.platform == "darwin":
            _apply_macos(chosen)
        elif sys.platform.startswith("win"):
            _apply_windows(dark, colorref(caption), colorref(text))
    except Exception:  # noqa: BLE001
        pass


def colorref(value: str | None) -> int | None:
    """#rrggbb as the COLORREF Windows takes, 0x00bbggrr, or None when it is not one."""
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return None
    red, green, blue = (int(value[i:i + 2], 16) for i in (1, 3, 5))
    return (blue << 16) | (green << 8) | red


def _apply_macos(chosen: str) -> None:
    # AppKit only on its main thread, and the bridge calls in on a thread of its own.
    # "auto" hands the choice back to the desktop, so the page's colour scheme query
    # keeps following it.
    from AppKit import NSAppearance, NSApplication
    from PyObjCTools import AppHelper

    name = {"dark": "NSAppearanceNameDarkAqua", "light": "NSAppearanceNameAqua"}.get(chosen)

    def set_appearance():
        appearance = None if name is None else NSAppearance.appearanceNamed_(name)
        NSApplication.sharedApplication().setAppearance_(appearance)

    AppHelper.callAfter(set_appearance)


def _apply_windows(dark: bool, caption: int | None, text: int | None) -> None:
    import ctypes
    from ctypes import wintypes

    user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi

    def attribute(hwnd, name, value) -> bool:
        data = ctypes.c_int(value)
        return dwmapi.DwmSetWindowAttribute(hwnd, name, ctypes.byref(data),
                                            ctypes.sizeof(data)) == 0

    foreground = user32.GetForegroundWindow()
    for hwnd in _own_windows(user32, wintypes):
        if not attribute(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark)):
            attribute(hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, int(dark))
        if caption is not None:
            attribute(hwnd, _DWMWA_CAPTION_COLOR, caption)
        if text is not None:
            attribute(hwnd, _DWMWA_TEXT_COLOR, text)
        # Windows 10 repaints the frame only when its window is activated again, so the
        # bar is told it changed state and back, ending in the state it had
        if user32.IsWindowVisible(hwnd):
            active = hwnd == foreground
            user32.SendMessageW(hwnd, _WM_NCACTIVATE, not active, 0)
            user32.SendMessageW(hwnd, _WM_NCACTIVATE, active, 0)


def _own_windows(user32, wintypes) -> list[int]:
    """The top-level windows of this process: the program's window and the manual's.

    Found through the system rather than through pywebview, whose native handle belongs
    to the window's own thread and is not to be touched from the bridge's.
    """
    import ctypes

    pid = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            found.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    return found
