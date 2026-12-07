"""What the page may ask the operating system for, and nothing else.

An open dialog, a save dialog, a folder picker for the session folder, and the file manager
showing a saved session, and the manual and the about page in windows of their own.
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit


class Bridge:
    """What the page may ask the operating system for, and nothing else.

    Exposed to the page as `window.pywebview.api`. It exists for one thing a local web page
    cannot do for itself: **a real save dialog**. A blob download works in a browser but the
    OS webview opens the file inline instead of offering to save it, which is not what a
    button labeled save should do.

    **It returns the file's name and never its path.** The page has no use for the directory
    a person chose, and the log the page keeps is written to be pasted into a message, so
    letting a full path back into it would undo the scrubbing `jobs.scrub` does on the other
    side.
    """

    def __init__(self) -> None:
        # The manual's window, so a second i button navigates it rather than opening another one
        self._manual = None
        # The about window, reused the same way
        self._about = None
        # The page's theme as title_bar last had it, for a manual window opened later
        self._title_bar = None

    def title_bar(self, chosen: str, dark: bool, caption: str = "", text: str = "") -> None:
        """The windows' title bars in the theme the page shows, see titlebar.apply."""
        from . import titlebar

        self._title_bar = (chosen, bool(dark), hex_triplet(caption), hex_triplet(text))
        titlebar.apply(*self._title_bar)

    def open_manual(self, url: str, background: str = "#ffffff") -> bool:
        """The manual in its own window at url, reused on later calls.

        A second window, so it is read beside the form it explains. webview.windows says
        whether the reader closed it, then a new one opens. A window still open comes to the
        front, out of the Dock when minimized, so an i button never answers behind the app. Text
        can be selected, a reader follows a line with the cursor and copies terms.
        background is the page's ground as
        #rrggbb, so a dark desktop sees no white flash, and dropped when it cannot be read: a
        window that flashes white is better than none.

        Only addresses on this program's own server are opened. False sends the page to its
        browser fallback.
        """
        if not local_url(url):
            return False
        self._manual = self._beside(self._manual, "phoeniks manual", url, background, (900, 980))
        return True

    def open_about(self, url: str, background: str = "#ffffff") -> bool:
        """The about page in its own small window at url, reused like the manual's."""
        if not local_url(url):
            return False
        self._about = self._beside(self._about, "about phoeniks", url, background, (640, 820))
        return True

    def _beside(self, window, title: str, url: str, background: str, size: tuple[int, int]):
        """window brought to the front at url while it is open, else a new one, returned."""
        import webview

        if window is not None and window in webview.windows:
            window.load_url(url)
            window.restore()
            window.show()
            return window
        ground = hex_triplet(background)
        options = {"width": size[0], "height": size[1], "text_select": True}
        if ground is not None:
            options["background_color"] = ground
        window = webview.create_window(title, url, **options)
        if self._title_bar is not None:
            from . import titlebar

            state = self._title_bar
            window.events.shown += lambda: titlebar.apply(*state)
        return window

    def open_text(self) -> dict | None:
        """A file chosen in the OS dialog, as its name and its bytes in base64.

        The bytes rather than text, so the server decodes them with the library's rule and
        the checksum is that of the file. The name only, for the same reason save_text
        returns only a name. A binary file is refused by its start and comes back as the
        reason instead, so it is never read in full and sent through the page.
        """
        import webview

        from . import traces

        window = webview.windows[0]
        chosen = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False)
        if not chosen:
            return None
        path = Path(chosen if isinstance(chosen, str) else chosen[0])
        with path.open("rb") as file:
            head = file.read(traces.HEAD)
        try:
            traces.refuse_binary(head, path.name)
        except ValueError as exc:
            return {"name": path.name, "refused": str(exc)}
        return {"name": path.name, "data": base64.b64encode(path.read_bytes()).decode("ascii")}

    def pick_folder(self) -> str | None:
        """A folder chosen in the OS dialog, as its full path.

        The one dialog that returns a path, because the server has to create the session
        inside it. The page sends it to the server and never writes it to the log.
        """
        import webview

        window = webview.windows[0]
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
        if not chosen:
            return None
        return str(chosen if isinstance(chosen, str) else chosen[0])

    def save_text(self, suggested: str, text: str) -> str | None:
        import webview

        window = webview.windows[0]
        chosen = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=suggested)
        if not chosen:
            return None
        target = Path(chosen if isinstance(chosen, str) else chosen[0])
        target.write_text(text, encoding="utf-8")
        return target.name

    def reveal(self, folder: str, file: str) -> bool:
        """The file manager opened on a saved session, its zip selected.

        folder is the one the session was saved into, or the zip itself, and file the zip's
        name. Only an existing zip is shown. False when there is none to show.
        """
        target = Path(folder)
        archive = target if target.suffix.lower() == ".zip" else target / file
        if archive.suffix.lower() != ".zip" or not archive.is_file():
            return False
        subprocess.Popen(reveal_command(archive, sys.platform))
        return True


def reveal_command(path: Path, platform: str) -> list[str]:
    """The command that shows path in the platform's file manager, selected where it can be.

    Linux has no common way to select a file, so its file manager opens the folder.
    """
    if platform == "darwin":
        return ["open", "-R", str(path)]
    if platform.startswith("win"):
        return ["explorer", f"/select,{path}"]
    return ["xdg-open", str(path.parent)]


def local_url(url: str) -> bool:
    """Whether url is an absolute http address on this machine, where the app serves itself."""
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and parts.hostname in ("127.0.0.1", "localhost")


def hex_triplet(value: str) -> str | None:
    """value if the window layer takes it as a background (#rgb or #rrggbb), else None."""
    if not isinstance(value, str):
        return None
    return value if re.fullmatch(r"#(?:[0-9a-fA-F]{3}){1,2}", value) else None
