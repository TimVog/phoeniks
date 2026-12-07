"""Derive the program's icons from the logo, src/phoeniks/gui/static/logo.svg.

    python standalone/icons/make_icons.py

Run on macOS after the logo changes, then commit what it writes. It needs rsvg-convert
(Homebrew librsvg) and iconutil, which ships with macOS. The results are committed rather
than made at build time because the Windows build has no SVG renderer.

Writes, into src/phoeniks/gui/icons:
    phoeniks.ico     Windows: the executable, and through it the window and the taskbar
    phoeniks.icns    macOS: the application in the Dock and the Finder
    phoeniks.png     Linux: the window and the taskbar, 256 px (GTK reads no .ico with PNG inside)
beside this file:
    splash_logo.png  the logo on the splash screen of the Windows build
and docs/assets/logo.svg, a copy for the manual's favicon, since the manual only reads
files inside docs/.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GUI = ROOT / "src" / "phoeniks" / "gui"
LOGO = GUI / "static" / "logo.svg"
# The icons the program itself uses, from a checkout or a pip install, in the package
ICONS = GUI / "icons"
DOCS_COPY = ROOT / "docs" / "assets" / "logo.svg"

# What Windows asks an icon for, from the small taskbar to large Explorer views
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
# The iconset macOS expects: each size once and once at double resolution
ICNS_SIZES = (16, 32, 128, 256, 512)
SPLASH_SIZE = 96


def render(size: int, out: Path) -> Path:
    subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), str(LOGO), "-o", str(out)],
                   check=True)
    return out


def main() -> None:
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)

        # Each size drawn from the vector, rather than scaled down from the largest
        sizes = [Image.open(render(s, scratch / f"{s}.png")).convert("RGBA") for s in ICO_SIZES]
        sizes[-1].save(ICONS / "phoeniks.ico", sizes=[(s, s) for s in ICO_SIZES],
                       append_images=sizes[:-1])

        iconset = scratch / "phoeniks.iconset"
        iconset.mkdir()
        for s in ICNS_SIZES:
            render(s, iconset / f"icon_{s}x{s}.png")
            render(2 * s, iconset / f"icon_{s}x{s}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "phoeniks.icns")],
                       check=True)

    render(SPLASH_SIZE, HERE / "splash_logo.png")
    render(256, ICONS / "phoeniks.png")
    DOCS_COPY.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(LOGO, DOCS_COPY)
    print("written: phoeniks.ico, phoeniks.icns, phoeniks.png, splash_logo.png, docs/assets/logo.svg")


if __name__ == "__main__":
    main()
