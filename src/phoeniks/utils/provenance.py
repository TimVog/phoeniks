"""Runtime provenance for stamping into output files.

Which code produced a result is read from one of two sources, chosen by how phoeniks
is installed, never as a fallback for the other:

- A development checkout (the package sits in its own git repository, as with an
  editable install) asks git, because the code can change after installation.
- Any other install (a wheel, a release zip, a frozen executable) reads the version
  and commit hash that the build wrote into phoeniks/_version.py. It never calls git,
  so an unrelated repository around the install cannot report its own hash.

The version is a UTC release date such as 2026.9.30. Commits after a release read as
2026.9.30.post3. Only tracked changes under src/phoeniks count as dirty.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from platform import python_version
from typing import Any

_PACKAGE_DIR = Path(__file__).resolve().parent.parent  # .../src/phoeniks
_REPO_ROOT = _PACKAGE_DIR.parent.parent  # the checkout root, if this is one


def _git(*args: str) -> str | None:
    """Run git in the checkout root, None if git is missing or fails."""
    try:
        # Without a window: on Windows a console program started from a windowed one would
        # flash a console window
        result = subprocess.run(["git", "-C", str(_REPO_ROOT), *args],
                                capture_output=True, text=True, encoding="utf-8", timeout=5,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _in_checkout() -> bool:
    # A frozen executable is never a checkout, even when it was built inside one
    if getattr(sys, "frozen", False):
        return False
    toplevel = _git("rev-parse", "--show-toplevel")
    return toplevel is not None and Path(toplevel).resolve() == _REPO_ROOT


def _version_from_git() -> str:
    # Same rule as the build: the last date-shaped tag, plus .postN for N commits since.
    described = _git("describe", "--tags", "--long", "--match", "20[0-9][0-9].*")
    if described is not None:
        tag, count, _ = described.rsplit("-", 2)
        return tag if count == "0" else f"{tag}.post{count}"
    return f"0.0.post{_git('rev-list', '--count', 'HEAD') or 0}"


def _from_git() -> tuple[str, str | None, bool]:
    commit = _git("rev-parse", "--short", "HEAD")
    changes = _git("status", "--porcelain", "--untracked-files=no", "--", str(_PACKAGE_DIR))
    return _version_from_git(), commit, bool(changes)


def _from_build() -> tuple[str, str | None, bool]:
    try:
        from .._version import __commit__, __version__
    except ImportError:
        return "unknown", None, False
    return __version__, __commit__, "+dirty" in __version__


def _dependency_versions() -> dict[str, str]:
    """Versions of the numerical dependencies that influence the result."""
    import numpy
    import scipy
    import sympy

    return {"python": python_version(), "numpy": numpy.__version__,
            "scipy": scipy.__version__, "sympy": sympy.__version__}


def package_version() -> str:
    """The version of the running phoeniks, as provenance() reports it."""
    return _from_git()[0] if _in_checkout() else _from_build()[0]


def provenance() -> dict[str, Any]:
    """Return phoeniks' version and commit for stamping into output files.

    Returns a dict with:

    - version: release date such as 2026.9.30, with .postN after a release.
    - commit: short git hash, None if it cannot be determined.
    - dirty: True if tracked files under src/phoeniks differ from the commit.
    - source: "git" in a development checkout, "build" in any other install.
    - dependencies: {"python": ..., "numpy": ..., "scipy": ..., "sympy": ...}.
    - summary: one line for file headers, e.g. "phoeniks 2026.9.30 (1a2b3c4-dirty)".
    """
    source = "git" if _in_checkout() else "build"
    version, commit, dirty = _from_git() if source == "git" else _from_build()
    summary = f"phoeniks {version} ({commit or 'unknown'}{'-dirty' if dirty else ''})"
    return {
        "version": version,
        "commit": commit,
        "dirty": dirty,
        "source": source,
        "dependencies": _dependency_versions(),
        "summary": summary,
    }
