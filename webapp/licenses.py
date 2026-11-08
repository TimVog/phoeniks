"""What phoeniks is built on, with each license, for the about window.

The permissive licenses of the libraries inside the program ask for one thing in return: their
notice travels with every copy. A packaged phoeniks is such a copy, so the about window lists
every package in it with its version, its license and the license text itself.

The list is read from the installed package metadata rather than written by hand, starting
from phoeniks and the webapp's requirements and following what each package requires on this
platform. A hand-kept list would fall behind the first time a dependency gained one of its own.
A packaged program carries little of that metadata, so the build writes the list into it, see
phoeniks.spec, and the program reads that copy. From a checkout it is collected on first use.

What is not a Python package is named explicitly: Python itself, and the scripts the pages load
from static/vendor and the manual.
"""

from __future__ import annotations

import json
import re
import sys
import sysconfig
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Any

import resources
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

HERE = Path(__file__).resolve().parent
REQUIREMENTS = HERE / "requirements.txt"
# Written by the build next to the program, read back by load
BUNDLED_NAME = "licenses.json"

# A file in a package's metadata directory that is a license text, by its name
_LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|notice|authors)", re.IGNORECASE)

# Scripts the pages load, with the license file kept beside each copy. The versions are the
# ones pinned where each is fetched, tests/test_about.py holds them to it.
SCRIPTS = (
    {"name": "plotly.js", "version": "3.7.0", "license": "MIT",
     "file": HERE / "static" / "vendor" / "plotly-LICENSE.txt"},
    {"name": "MathJax", "version": "3.2.2", "license": "Apache-2.0",
     "file": HERE.parent / "docs" / "javascripts" / "mathjax-LICENSE.txt"},
)


def roots() -> list[str]:
    """Where the walk starts: phoeniks and every requirement of the webapp."""
    lines = REQUIREMENTS.read_text(encoding="utf-8").splitlines()
    wanted = [line.split("#")[0].strip() for line in lines]
    return ["phoeniks", *(line for line in wanted if line)]


def closure(start: list[str]) -> list[metadata.Distribution]:
    """The installed distributions start needs on this platform, each once, by name.

    Extras count: uvicorn[standard] brings what its standard extra names. A requirement whose
    marker excludes this platform is left out, which is why the list is made on the platform
    the program is built for.
    """
    found: dict[str, tuple[metadata.Distribution, set[str]]] = {}
    pending = [Requirement(text) for text in start]
    while pending:
        requirement = pending.pop()
        key = canonicalize_name(requirement.name)
        known = found.get(key)
        if known is not None and set(requirement.extras) <= known[1]:
            continue
        try:
            dist = known[0] if known else metadata.distribution(requirement.name)
        except metadata.PackageNotFoundError:
            continue  # optional at runtime, and not in this environment, so not in the program
        extras = (known[1] if known else set()) | set(requirement.extras)
        found[key] = (dist, extras)
        environments = [{"extra": extra} for extra in extras] or [{"extra": ""}]
        for text in dist.requires or []:
            needed = Requirement(text)
            if needed.marker is None or any(needed.marker.evaluate(env) for env in environments):
                pending.append(needed)
    return [dist for dist, _ in sorted(found.values(), key=lambda item: item[0].metadata["Name"].lower())]


def license_name(dist: metadata.Distribution) -> str:
    """The license as the package declares it, shortest form first.

    License-Expression is an SPDX name. The older License field sometimes holds the whole
    text instead of a name, so it is used only when it fits on one short line, and the
    trove classifiers stand in otherwise.
    """
    meta = dist.metadata
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    field = (meta.get("License") or "").strip()
    if field and "\n" not in field and len(field) <= 40:
        return field
    classifiers = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or []
                   if c.startswith("License ::") and not c.endswith("OSI Approved")]
    return " / ".join(classifiers) or "see the license text"


def license_texts(dist: metadata.Distribution) -> list[dict[str, str]]:
    """The license files in the package's metadata directory, as file name and text."""
    texts = []
    for file in dist.files or []:
        parts = file.parts
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        if not _LICENSE_FILE.match(file.name):
            continue
        text = dist.read_text(str(Path(*parts[1:])))
        if text:
            texts.append({"file": "/".join(parts[1:]), "text": text})
    if not texts:
        # Some older packages put the text in the License field itself
        field = (dist.metadata.get("License") or "").strip()
        if "\n" in field:
            texts.append({"file": "License", "text": field})
    return texts


def python_entry() -> dict[str, Any]:
    """Python itself, which a packaged program carries."""
    # The standard library's directory on macOS and Linux, the installation's root on Windows
    candidates = [Path(sysconfig.get_paths()["stdlib"]) / "LICENSE.txt",
                  Path(sys.base_prefix) / "LICENSE.txt"]
    found = next((path for path in candidates if path.is_file()), None)
    texts = [{"file": found.name, "text": found.read_text(encoding="utf-8")}] if found else []
    return {"name": "Python", "version": sys.version.split()[0], "license": "PSF-2.0",
            "texts": texts}


def tcl_tk_entry() -> dict[str, Any]:
    """Tcl/Tk, which the splash screen of a packaged program carries on Windows and Linux.

    From the Python installation's own copy, where the python.org installer puts it.
    """
    found = sorted(Path(sys.base_prefix).glob("tcl/tcl*/license.terms"))
    texts = [{"file": found[-1].name, "text": found[-1].read_text(encoding="utf-8")}] if found else []
    version = found[-1].parent.name.removeprefix("tcl") if found else ""
    return {"name": "Tcl/Tk", "version": version, "license": "TCL", "texts": texts}


def script_entries() -> list[dict[str, Any]]:
    entries = []
    for script in SCRIPTS:
        path = script["file"]
        texts = ([{"file": path.name, "text": path.read_text(encoding="utf-8")}]
                 if path.is_file() else [])
        entries.append({"name": script["name"], "version": script["version"],
                        "license": script["license"], "texts": texts})
    return entries


def collect(extra: list[str] | None = None, tcl_tk: bool = False) -> dict[str, Any]:
    """phoeniks's own license, and everything it is built on.

    extra names further roots, such as the packaging tool whose launcher the built program
    contains, which the program itself does not require. tcl_tk adds Tcl/Tk, for a build with
    a splash screen.
    """
    own = None
    packages = []
    for dist in closure(roots() + list(extra or [])):
        entry = {"name": dist.metadata["Name"], "version": dist.version,
                 "license": license_name(dist), "texts": license_texts(dist)}
        if canonicalize_name(dist.metadata["Name"]) == "phoeniks":
            own = entry
        else:
            packages.append(entry)
    try:
        manual_theme = metadata.distribution("mkdocs-material")
    except metadata.PackageNotFoundError:
        manual_theme = None
    if manual_theme is not None:
        # The manual's pages carry the theme's scripts and styles
        packages.append({"name": "Material for MkDocs", "version": manual_theme.version,
                         "license": license_name(manual_theme),
                         "texts": license_texts(manual_theme)})
    packages = [python_entry(), *packages, *([tcl_tk_entry()] if tcl_tk else []),
                *script_entries()]
    return {"phoeniks": own, "packages": packages}


def write(path: Path, extra: list[str] | None = None, tcl_tk: bool = False) -> Path:
    """The list as the build puts it into the program."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(collect(extra, tcl_tk), ensure_ascii=False), encoding="utf-8")
    return path


@cache
def load() -> dict[str, Any]:
    """The list the build wrote, in a packaged program, or a fresh one from a checkout."""
    if resources.is_frozen():
        bundled = resources.bundled(BUNDLED_NAME)
        if bundled.is_file():
            return json.loads(bundled.read_text(encoding="utf-8"))
        return {"phoeniks": None, "packages": []}
    return collect()
