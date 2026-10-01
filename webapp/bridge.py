"""What the page may ask the operating system for, and nothing else.

An open dialog, a save dialog and a folder picker for the session folder. A manual window
waits on there being a manual to open.
"""

from __future__ import annotations

import base64
from pathlib import Path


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

    def open_text(self) -> dict | None:
        """A file chosen in the OS dialog, as its name and its bytes in base64.

        The bytes rather than text, so the server decodes them with the library's rule and
        the checksum is that of the file. The name only, for the same reason save_text
        returns only a name.
        """
        import webview

        window = webview.windows[0]
        chosen = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False)
        if not chosen:
            return None
        path = Path(chosen if isinstance(chosen, str) else chosen[0])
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
