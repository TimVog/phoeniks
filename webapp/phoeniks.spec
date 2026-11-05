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
# Four things here are not defaults and each is here for a reason.
#
# **The data files.** The frontend, its vendored Plotly and Vue, and the example
# traces are read from disk at runtime, so PyInstaller has no way to find them by
# following imports. They are unpacked next to the executable and located through
# `resources.bundled`, never through `__file__`.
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
# program means the executable re-launching itself. `multiprocessing.freeze_support()`
# at the very top of run.py is what makes that work rather than starting a second
# copy of the whole application.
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
    ("static", "static"),
    ("sample_data", "sample_data"),
]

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
    "tkinter",                               # matplotlib only ever renders to Agg here
    "IPython", "notebook", "pytest", "pyinstaller",
    "tzdata",       # 600 files of named time zones. Times are UTC or local, both from the OS
]

analysis = Analysis(
    ["run.py"],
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

if options.onefile:
    # Everything inside the executable, unpacked into a temporary folder on every start
    exe = EXE(
        pyz,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name="phoeniks-onefile",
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
        [],
        exclude_binaries=True,
        name="phoeniks",
        console=False,          # no terminal window standing behind the app
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
    )

    collect = COLLECT(
        exe,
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
    app = BUNDLE(collect, name="phoeniks.app",
                 bundle_identifier="io.github.timvog.phoeniks")
