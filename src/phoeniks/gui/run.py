"""Start phoeniks as a program rather than as a URL.

    phoeniks-gui                  a native window (also python -m phoeniks.gui)
    phoeniks-gui --no-window      serve only, and print the address
    phoeniks-gui --port 8000      a fixed port instead of one the system picks

The window is a pywebview shell around the same server, so there is no second
toolchain and no console window, and it stays pure Python. The `--no-window` path
serves the identical app to a browser, which costs nothing to keep and is how this
runs on a machine with no display, in a test, or over a remote session.

Everything here waits for start() on purpose. The worker process is spawned rather than
forked, and a spawned child re-imports the module that started the program, so anything
at module level there would run again in every worker.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import multiprocessing
import os
import signal
import socket
import sys
import threading
import time
from typing import Any


def say(message: str) -> None:
    """Print, unless there is nowhere to print to.

    A windowed build on Windows has no console attached and `sys.stdout` is None, so
    a bare print raises there. That would turn the headless fallback into a crash on
    the one platform where it is hardest to notice.
    """
    if sys.stdout is not None:
        print(message, flush=True)


def free_port() -> int:
    """A port the system says is free. Better than a fixed one for a desktop app."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class StartError(Exception):
    """A reason the program cannot start, written for the person who started it."""


def port_free(port: int) -> bool:
    """Whether the server could listen on port. With the address reuse uvicorn asks for on
    macOS and Linux, so a port that a phoeniks just closed still counts as free. On Windows
    the same option would let a second program take a port in use, so it stays off there."""
    with socket.socket() as probe:
        if sys.platform != "win32":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def serve(port: int) -> tuple[Any, threading.Thread]:
    """Start the server in the background and return once it is answering.

    The app is imported here rather than named as the string "main:app". A packaged
    build is assembled by following imports, and a module that is only ever named in
    a string is a module that does not make it into the bundle. Importing inside the
    function keeps it out of the worker processes, which re-import this file and have
    no use for the web framework. uvicorn is imported here as well, so the window, which
    waits for nothing else, does not wait for it either.
    """
    # A port the system picked is free. One asked for with --port may not be, and the server
    # would only say so in a console a windowed build does not have.
    if not port_free(port):
        raise StartError(f"port {port} is in use by another program. Start phoeniks without "
                           "--port and it picks a free port itself.")
    import uvicorn

    from .main import app

    class Server(uvicorn.Server):
        """A uvicorn server that can run in a thread.

        Signal handlers can only be installed from the main thread, and the main thread
        here belongs to the window. Suppressing them is the documented way round it, and
        shutdown goes through should_exit instead.
        """

        def install_signal_handlers(self) -> None:
            return

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("the server thread stopped before it was ready")
        time.sleep(0.02)
    return server, thread


def shut_down(server: Any, thread: threading.Thread) -> None:
    """Stop the server and let its shutdown handler take the worker down with it."""
    server.should_exit = True
    thread.join(timeout=10)


def stop_on_signal() -> threading.Event:
    """An event set by SIGINT or SIGTERM, so the shutdown path always runs.

    Relying on KeyboardInterrupt alone is not enough. SIGTERM does not raise one at
    all, and the worker process would be left behind: a daemon child is cleaned up
    when the interpreter exits normally, not when it is killed where it stands.

    Only for the paths that wait on the event, the server alone and the browser. The window's
    toolkit stops on Ctrl+C through Python's own handler, which this one would replace: on Linux
    the window then ignored Ctrl+C.
    """
    stop = threading.Event()

    def handle(_signum, _frame):
        stop.set()

    for received in (signal.SIGINT, signal.SIGTERM):
        signal.signal(received, handle)
    return stop


def desktop_ground() -> str:
    """The page's own ground color (--bg) for the desktop's light or dark appearance. macOS
    reports Dark in AppleInterfaceStyle, also while automatic appearance has switched to it."""
    import subprocess

    try:
        style = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                               capture_output=True, text=True, encoding="utf-8", timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        style = ""
    return "#17181a" if style == "Dark" else "#fbfbfa"


def serve_in_background(port: int) -> tuple[threading.Thread, dict]:
    """serve() in a thread of its own, so the window can come up while the server imports.

    The imports behind the server, numpy, scipy, sympy and the pipeline, take seconds on a slow
    machine, and so does the window's own start. One after the other they add up. The outcome
    dict gets "served" with what serve() returns, or "error" with what stopped it.
    """
    outcome: dict = {}

    def start() -> None:
        try:
            outcome["served"] = serve(port)
        except Exception as exc:
            outcome["error"] = exc

    starter = threading.Thread(target=start, daemon=True)
    starter.start()
    return starter, outcome


def plain_page(ground: str, message: str) -> str:
    """A page with one line on the window's own ground, shown while the program starts. The
    line is set like the name in the program's masthead, in the program's own ink."""
    ink = "#e8e8e5" if ground == "#17181a" else "#1b1b1a"
    return ("<!doctype html><html><head><meta charset=\"utf-8\"><style>"
            f"html, body {{ height: 100%; margin: 0; background: {ground}; color: {ink}; }}"
            "body { display: flex; align-items: center; justify-content: center;"
            " font: 600 16.8px system-ui, -apple-system, \"Segoe UI\", sans-serif;"
            " letter-spacing: 0.02em; }"
            f"</style></head><body>{html.escape(message)}</body></html>")


# The window opens at WINDOW, or smaller on a smaller screen, and can be made as small as
# MIN_WINDOW. A 14 inch laptop with 1920 x 1080 pixels at 150 % scaling offers 1280 x 720 in all,
# about 1280 x 640 below its title bar and above its taskbar, and the footer has to fit there.
WINDOW = (1500, 950)
MIN_WINDOW = (1100, 620)


def window_size(screens: list) -> tuple[int, int]:
    """WINDOW, or less on a smaller screen, leaving room for a taskbar or dock and the title
    bar, so the footer is on screen from the start. Never below MIN_WINDOW."""
    if not screens:
        return WINDOW
    screen = screens[0]
    width = min(WINDOW[0], screen.width - 40)
    height = min(WINDOW[1], screen.height - 120)
    return max(width, MIN_WINDOW[0]), max(height, MIN_WINDOW[1])


def splash_is_up() -> bool:
    """Whether the splash screen of a Windows build is showing. Its launcher shows it before
    Python runs. From a checkout, or on macOS, there is none and pyi_splash does not exist."""
    # A macOS build carries pyi_splash without a splash, and importing it there logs a traceback.
    # The launcher sets the variable for a splash, and the first import removes it again.
    if "_PYI_SPLASH_IPC" not in os.environ and "pyi_splash" not in sys.modules:
        return False
    try:
        import pyi_splash
    except ImportError:
        return False
    return pyi_splash.is_alive()


def close_splash() -> None:
    if splash_is_up():
        import pyi_splash
        pyi_splash.close()


# The WebView2 runtime, in its four release channels, as pywebview looks for it
WEBVIEW2_KEYS = ("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
                 "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}", "{65C35B14-6C1D-4122-AC46-7148CC9D6497}")


def webview2_installed() -> bool:
    """Whether Windows has the Edge WebView2 runtime the window draws with.

    The same registry lookup pywebview makes before choosing its engine. Without the runtime it
    falls back to the Internet Explorer engine, which cannot run this program's page, so the
    program goes to the browser instead. Asked here rather than of pywebview, whose Windows
    module loads .NET on import. True on other systems, which have their own webviews.
    """
    if sys.platform != "win32":
        return True
    import platform
    import winreg

    for key in WEBVIEW2_KEYS:
        for hive in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
            node = "" if hive == "HKEY_CURRENT_USER" or platform.machine() == "x86" else "WOW6432Node\\"
            try:
                with winreg.OpenKey(getattr(winreg, hive),
                                    f"SOFTWARE\\{node}Microsoft\\EdgeUpdate\\Clients\\{key}") as found:
                    version, _ = winreg.QueryValueEx(found, "pv")
                if int(str(version).split(".")[0]) >= 86:
                    return True
            except (OSError, ValueError):
                continue
    return False


def browser_note(url: str, missing_webview2: bool) -> str:
    """What the box beside a browser tab says. Worded for the system's own Yes and No."""
    lines = [f"phoeniks is open in your browser at {url}", ""]
    if missing_webview2:
        lines += ["For phoeniks in a window of its own, install the Microsoft Edge WebView2 "
                  "Runtime.", ""]
    return "\n".join([*lines, "Open phoeniks in the browser again? No quits phoeniks."])


def ask_to_open_again(url: str, missing_webview2: bool) -> bool:
    """A Windows message box, the one thing that keeps a windowless program in sight and lets
    it be quit. A plain box needs no toolkit, and its Yes reopens a tab closed by accident."""
    import ctypes

    yes_no, information, foreground, yes = 0x04, 0x40, 0x10000, 6
    answer = ctypes.windll.user32.MessageBoxW(None, browser_note(url, missing_webview2), "phoeniks",
                                              yes_no | information | foreground)
    return answer == yes


# Said in the terminal when Linux has no display to open a window on, over ssh for example
NO_DISPLAY_NOTE = "phoeniks found no display to open its window on, so it runs in the browser."

# Said in the terminal when Linux has no WebKitGTK for pywebview to draw with
LINUX_NOTE = ("phoeniks found no WebKitGTK to draw a window of its own with. On Ubuntu or Debian "
              "it comes with\n    sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 "
              "gir1.2-webkit2-4.1\nand a virtual environment of the system's Python sees it when "
              "made with --system-site-packages.")


def linux_window_missing() -> str:
    """Why Linux cannot show a window, as the note to say, or "" where it can.

    pywebview installs there without a toolkit, since GTK's Python bindings compile against the
    system's libraries and would break a plain pip install. Asked before the window is made, so
    the program goes to the browser instead of failing inside webview.start.
    """
    if not sys.platform.startswith("linux"):
        return ""
    # Without a display the toolkit imports and then fails to open the window
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return NO_DISPLAY_NOTE
    import logging

    from webview.guilib import initialize

    # A missing toolkit is the expected case here, so pywebview's tracebacks for it stay quiet
    logger = logging.getLogger("pywebview")
    level = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        initialize()
    except Exception:
        return LINUX_NOTE
    finally:
        logger.setLevel(level)
    return ""


def in_browser(url: str, starter: threading.Thread, outcome: dict, missing_webview2: bool,
               stop: threading.Event, note: str = "") -> None:
    """The program in the default browser, for --browser, for Windows without WebView2 and for
    Linux without WebKitGTK.

    Opened once the server answers. On Windows a message box stands in for the window: Yes
    opens the tab again, No quits. Elsewhere the page offers to quit, for a program started by
    double-click, and a terminal, where there is one, says note first and Ctrl+C quits too.
    """
    import webbrowser

    starter.join()
    close_splash()
    if "error" in outcome:
        raise outcome["error"]
    if sys.platform != "win32":
        from .main import allow_quit

        allow_quit(stop.set)
    webbrowser.open(url)
    if sys.platform == "win32":
        while ask_to_open_again(url, missing_webview2):
            webbrowser.open(url)
        return
    if note:
        say(note)
    say(f"phoeniks is open in your browser at {url}, press Ctrl+C to stop")
    thread = outcome["served"][1]
    while thread.is_alive() and not stop.is_set():
        stop.wait(0.5)


def program_icon() -> str | None:
    """The icon for the Dock or the taskbar when running from a checkout, where they would
    show the Python interpreter's. A build carries its own, in the executable or the app, and
    has no icons folder beside it, so there this is None."""
    # GTK on Linux reads no .ico whose images are PNG, so it gets a PNG of its own
    name = {"darwin": "phoeniks.icns", "win32": "phoeniks.ico"}.get(sys.platform, "phoeniks.png")
    from . import resources

    icon = resources.bundled("icons", name)
    return str(icon) if icon.is_file() else None


def unblock_window_toolkit() -> None:
    """Remove the downloaded-from-the-internet mark from the bundled .NET assemblies.

    Windows marks a downloaded zip, and Explorer passes the mark on to every file it
    extracts. On Windows the window runs through .NET Framework, which refuses to load an
    assembly that carries the mark, so a build that was downloaded and unpacked stopped at
    the window with "Failed to resolve Python.Runtime.Loader.Initialize". The mark is an
    alternate data stream named Zone.Identifier beside each file, and deleting it is what
    "Unblock" in the file's properties does. Runs before pywebview is imported, and leaves
    a file it cannot change as it is.
    """
    from . import resources

    if sys.platform != "win32" or not resources.is_frozen():
        return
    for folder in ("pythonnet", "clr_loader", "webview"):
        for assembly in resources.bundled(folder).rglob("*.dll"):
            with contextlib.suppress(OSError):
                os.remove(f"{assembly}:Zone.Identifier")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run phoeniks.")
    parser.add_argument("--no-window", action="store_true",
                        help="serve to a browser instead of opening a window")
    parser.add_argument("--port", type=int, default=None,
                        help="port to serve on (default: one the system picks)")
    parser.add_argument("--browser", action="store_true",
                        help="open in the default browser instead of a window of its own")
    args = parser.parse_args()

    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}"

    if args.no_window:
        stop = stop_on_signal()
        close_splash()
        try:
            server, thread = serve(port)
        except StartError as failure:
            raise SystemExit(f"phoeniks could not start: {failure}") from None
        try:
            say(f"phoeniks is at {url}, press Ctrl+C to stop")
            while thread.is_alive() and not stop.is_set():
                stop.wait(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            shut_down(server, thread)
        return

    starter, outcome = serve_in_background(port)
    try:
        missing_webview2 = not webview2_installed()
        # The portable program for Linux brings no window toolkit: the system's GTK bindings
        # belong to the system's Python, and a bundled WebKit would age without its security
        # fixes. So it runs in the browser.
        from . import resources

        portable_linux = sys.platform.startswith("linux") and resources.is_frozen()
        if args.browser or missing_webview2 or portable_linux:
            in_browser(url, starter, outcome, missing_webview2, stop_on_signal())
            return
        unblock_window_toolkit()
        try:
            import webview
        except ImportError as missing:
            # In a packaged build pywebview is not optional, it is bundled, so a
            # missing one means the bundle is broken rather than the machine.
            if resources.is_frozen():
                raise SystemExit(
                    "This build is missing its window toolkit, which means the "
                    "package was not assembled correctly.\n"
                    f"As a way out, run it with --no-window and open {url}."
                ) from missing
            # Without the window toolkit the same pages open in the browser
            import webbrowser

            starter.join()
            if "error" in outcome:
                raise outcome["error"] from None
            thread = outcome["served"][1]
            say(f"pywebview is not installed, so phoeniks opens in your browser at {url}.\n"
                "Install it with 'pip install pywebview' for a window of its own.\n"
                "Press Ctrl+C to stop.")
            stop = stop_on_signal()
            from .main import allow_quit

            allow_quit(stop.set)
            webbrowser.open(url)
            while thread.is_alive() and not stop.is_set():
                stop.wait(0.5)
            return

        note = linux_window_missing()
        if note:
            in_browser(url, starter, outcome, False, stop_on_signal(), note=note)
            return

        # The bridge is what the page may ask the operating system for. It exists
        # for one thing a local page cannot do for itself: a real save dialog. The
        # OS webview opens a blob URL inline instead of offering to save it.
        from .bridge import Bridge

        # Without a splash the window is up at once with one line on the desktop's ground, so
        # the double click shows it was heard, and a dark desktop never sees a white webview.
        # With one, the splash is that answer, and the window stays hidden until the program
        # has loaded, so the start is announced once.
        ground = desktop_ground()
        splash = splash_is_up()
        try:
            width, height = window_size(webview.screens)
        except Exception:  # a screen that cannot be asked keeps the usual size
            width, height = WINDOW
        window = webview.create_window("phoeniks", html=plain_page(ground, "phoeniks is starting"),
                                       width=width, height=height, min_size=MIN_WINDOW,
                                       js_api=Bridge(), background_color=ground, hidden=splash,
                                       text_select=True)
        revealed = threading.Event()
        program_requested = threading.Event()

        def reveal() -> None:
            """Show the window and close the splash, once. A reload fires loaded again, and
            show() would pull the program over the manual."""
            if revealed.is_set():
                return
            revealed.set()
            if splash:
                window.show()
            close_splash()

        if splash:
            # The program, not the start line, ends the splash. A start that never finishes
            # still gets its window in the end.
            window.events.loaded += lambda *_: program_requested.is_set() and reveal()
            fallback = threading.Timer(60.0, reveal)
            fallback.daemon = True
            fallback.start()
        else:
            window.events.shown += lambda *_: reveal()

        def open_program() -> None:
            starter.join()
            program_requested.set()
            if "served" in outcome:
                window.load_url(url)
            else:
                error = outcome["error"]
                # A failure written for the person goes out as it is, any other names its type
                said = str(error) if isinstance(error, StartError) else f"{type(error).__name__}: {error}"
                window.load_html(plain_page(ground, f"phoeniks could not start: {said}"))

        def close_the_rest(*_) -> None:
            """The manual and the about window belong to the program, which ends with its own
            window. webview.start returns only when the last window closes, so an open manual
            kept the program running."""
            for other in list(webview.windows):
                if other is not window:
                    other.destroy()

        window.events.closed += close_the_rest

        if sys.platform == "darwin":
            # Every window stands on its own, so the manual opens beside the app also while
            # the app is in full screen
            from AppKit import NSWindow
            NSWindow.setAllowsAutomaticWindowTabbing_(False)
        webview.start(open_program, icon=program_icon())  # returns when the window is closed
    except KeyboardInterrupt:
        pass
    finally:
        close_splash()
        starter.join()
        if "served" in outcome:
            shut_down(*outcome["served"])


def give_output_somewhere() -> None:
    """Point missing output streams at the null device.

    A windowed build on Windows has no console, so sys.stdout and sys.stderr are None.
    uvicorn's log formatter asks them whether they are a terminal and fails on None, and the
    server never starts. Before the worker processes, which re-launch this file, and before
    anything else that writes.
    """
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            # Open for as long as the program runs, so no with block
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def start() -> None:
    """The program, as the phoeniks-gui command, python -m phoeniks.gui and the packaged
    build start it."""
    give_output_somewhere()
    # The worker processes are this program started again, and its launcher would show each of
    # them the splash screen once more. The workers inherit this and go without.
    os.environ["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] = "1"
    # Needed once this is packaged into an executable, and harmless before then.
    multiprocessing.freeze_support()
    main()
