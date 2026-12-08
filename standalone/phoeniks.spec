# PyInstaller build description for phoeniks as one program.
#
#     pyinstaller phoeniks.spec
#     pyinstaller phoeniks.spec -- --onefile
#
# Produces dist/phoeniks/, and dist/phoeniks.app on macOS. With --onefile it produces
# dist/phoeniks-onefile.exe instead, a single-file build kept for measuring its start on
# Windows against the folder build. It is not the build that ships.
#
# **The folder build is the one that ships.** PyInstaller offers a single file, and it is
# tempting because "one executable" sounds like the tidier thing to ship. It is not a
# smaller program. It is this same program carrying a 126 MB archive inside it, which
# it unpacks into a fresh temporary directory on every start. Measured here on macOS,
# with the operating system's first-run checks already warmed:
#
#     this folder build     1 second to first answer, repeatably
#     a single-file build   22 to 45 seconds, on every launch, and not even stable
#
# That wait is paid by the user each time they open the program and none of it is
# work being done. A single thing to download is an installer or an archive wrapped
# around this folder, which is how desktop software is normally delivered anyway, and
# on macOS the .app below is already a folder that the system presents as one item.
#
# Five things here are not defaults and each is here for a reason.
#
# **The data files.** The frontend, its vendored Plotly and Vue, and the example
# traces are read from disk at runtime, so PyInstaller has no way to find them by
# following imports. They are unpacked next to the executable and located through
# `resources.bundled`, never through `__file__`. They live in src/phoeniks/gui.
#
# **The uvicorn imports.** uvicorn chooses its event loop and its HTTP parser at
# runtime by importing a name it has just decided on, which static analysis cannot
# see. Naming them here is what keeps the server from failing to start in the bundle
# while working perfectly from a checkout.
#
# **The excluded toolkits.** pywebview supports several GUI backends and PyInstaller
# will bundle every one it can find installed, so a Qt that happens to be in the
# environment is silently added to the build. On macOS the backend is Cocoa, on
# Windows it is EdgeChromium, and neither needs Qt.
#
# **multiprocessing.** The extraction runs in a spawned child, which in a frozen
# program means the executable re-launching itself. `multiprocessing.freeze_support()`,
# called first thing in run.start, is what makes that work rather than starting a second
# copy of the whole application.
#
# **The splash screen.** On Windows the window needs .NET, and with Python's own start
# the first pixel comes seconds after the double click. The splash is shown by
# PyInstaller's launcher before Python runs, so the click is answered at once, and
# run.py closes it when the window is up. macOS has no splash in PyInstaller and does
# not need one, its window is up in a fraction of a second. The image is drawn here at
# build time, with the line the window starts with.
#
# On Windows the built program also needs the Edge WebView2 runtime, which ships with
# current Windows and otherwise installs from Microsoft. That is a runtime dependency
# of the machine, not something that can be bundled here.

import argparse
import subprocess
import sys
from pathlib import Path

# Options after "--" on the pyinstaller command line
parser = argparse.ArgumentParser()
parser.add_argument("--onefile", action="store_true",
                    help="one executable that unpacks itself on every start")
options = parser.parse_args()

# The program reads its version and commit from phoeniks/_version.py, which only
# "pip install -e ." writes. A git pull since then leaves it naming an older commit, and every
# result the program saves would say so. Built only from the commit it names, and from
# committed library code.
import phoeniks._version as baked

repo = Path(SPECPATH).parent
gui = repo / "src" / "phoeniks" / "gui"
head = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                      capture_output=True, text=True).stdout.strip()
changed = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                          "--untracked-files=no", "--", "src/phoeniks"],
                         capture_output=True, text=True).stdout.strip()
if baked.__commit__ != head:
    raise SystemExit(f"phoeniks/_version.py names {baked.__commit__}, the checkout is at {head}. "
                     "Run 'pip install -e . --no-deps' in the repository first.")
if changed:
    raise SystemExit("src/phoeniks has uncommitted changes, which the version would not "
                     "show. Commit them, then run 'pip install -e . --no-deps'.")

datas = [
    (str(gui / "static"), "static"),
    (str(gui / "sample_data"), "sample_data"),
]

# What the program is built on, with every license text, for the about window. Written here
# from the package metadata of the build environment, which the program does not carry. With
# PyInstaller, whose launcher is part of the executable, and Tcl/Tk where the splash needs it.
from phoeniks.gui import licenses

built_on = licenses.write(Path(workpath) / licenses.BUNDLED_NAME, extra=["pyinstaller"],
                          tcl_tk=sys.platform != "darwin")
datas.append((str(built_on), "."))

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

excludes = [
    "PyQt5", "PyQt6", "PySide2", "PySide6",  # pywebview backends we do not use
    "tkinter", "matplotlib",                 # phoeniks draws nothing itself, the page plots
    "IPython", "notebook", "pytest", "pyinstaller",
    "tzdata",       # 600 files of named time zones. Times are UTC or local, both from the OS
]
# The program for Linux runs in the browser (run.main): the system's GTK bindings belong to the
# system's Python, and a bundled WebKit would age without its security fixes
if sys.platform.startswith("linux"):
    excludes += ["gi"]

analysis = Analysis(
    ["phoeniks_gui.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(analysis.pure)

# The program's icon, made from static/logo.svg by icons/make_icons.py. On Windows the
# window and the taskbar take it from the executable.
ICON = str(gui / "icons" / ("phoeniks.icns" if sys.platform == "darwin" else "phoeniks.ico"))

splash = None
if sys.platform != "darwin":
    from PIL import Image, ImageDraw, ImageFont

    def splash_font(size):
        """Segoe UI Semibold where it exists, the font closest to the program's masthead."""
        for name in ("seguisb.ttf", "DejaVuSans-Bold.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default(size)

    splash_image = Path(workpath) / "splash.png"
    splash_image.parent.mkdir(parents=True, exist_ok=True)
    tile = Image.new("RGB", (420, 120), "#fbfbfa")
    logo = Image.open(Path(SPECPATH) / "icons" / "splash_logo.png").convert("RGBA")
    tile.paste(logo, (16, (120 - logo.height) // 2), logo)
    draw = ImageDraw.Draw(tile)
    draw.rectangle((0, 0, 419, 119), outline="#d6d6d2")
    draw.text((132, 60), "phoeniks is starting", fill="#1b1b1a", font=splash_font(22), anchor="lm")
    tile.save(splash_image)
    splash = Splash(str(splash_image), binaries=analysis.binaries, datas=analysis.datas)
with_splash = [splash] if splash else []
splash_binaries = [splash.binaries] if splash else []

if options.onefile:
    # Everything inside the executable, unpacked into a temporary folder on every start
    exe = EXE(
        pyz,
        analysis.scripts,
        *with_splash,
        *splash_binaries,
        analysis.binaries,
        analysis.datas,
        [],
        name="phoeniks-onefile",
        icon=ICON,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        upx=False,
    )
else:
    exe = EXE(
        pyz,
        analysis.scripts,
        *with_splash,
        [],
        exclude_binaries=True,
        name="phoeniks",
        icon=ICON,
        console=False,          # no terminal window standing behind the app
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
    )

    collect = COLLECT(
        exe,
        *splash_binaries,
        analysis.binaries,
        analysis.datas,
        strip=False,
        upx=False,
        name="phoeniks",
    )

# The macOS application bundle, which is the shippable artifact on that platform. An
# .app is itself a directory that the system presents as a single item, which is the
# other half of why a single-file build buys nothing here.
if sys.platform == "darwin" and not options.onefile:
    app = BUNDLE(collect, name="phoeniks.app", icon=str(gui / "icons" / "phoeniks.icns"),
                 bundle_identifier="io.github.timvog.phoeniks")
