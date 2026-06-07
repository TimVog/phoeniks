"""Runtime provenance for stamping into output files.

The study pipeline imports phoeniks from a live working tree (via a ``.pth``
entry), so ``importlib.metadata.version()`` alone reports the *install-time*
version while ``HEAD`` moves underneath it. To make a regenerated extraction
self-documenting we therefore read the *live* git state of the package's own
checkout, falling back to the installed metadata when phoeniks is a regular
(non-checkout) install -- e.g. ``pip install phoeniks==X.Y.Z`` from PyPI.

``dirty`` counts only *tracked* uncommitted changes (matching ``git describe
--dirty`` semantics); untracked files in the working tree do not flag dirty.
"""

from __future__ import annotations

import subprocess
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from pathlib import Path
from platform import python_version
from typing import Any

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent  # .../src/phoeniks


def _git(*args: str) -> str | None:
    """Run ``git`` against phoeniks' own directory; ``None`` if unavailable."""
    try:
        result = subprocess.run(
            ["git", "-C", str(_PACKAGE_ROOT), *args],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _package_version() -> str:
    """Installed package version, or the in-tree ``__version__`` as fallback."""
    try:
        return _pkg_version("phoeniks")
    except PackageNotFoundError:
        from phoeniks import __version__  # lazy: avoids import cycle at load

        return __version__


def _dependency_versions() -> dict[str, str]:
    """Versions of the numerical dependencies that influence the result."""
    deps: dict[str, str] = {"python": python_version()}
    for name in ("numpy", "scipy"):
        try:
            deps[name] = _pkg_version(name)
        except PackageNotFoundError:
            continue
    return deps


def provenance() -> dict[str, Any]:
    """Return phoeniks' version + git state for stamping into output files.

    Returns a dict with:

    - ``version``      -- installed package version (``importlib.metadata``).
    - ``commit``       -- short git hash if run from a checkout, else ``None``.
    - ``dirty``        -- ``True``/``False`` for tracked uncommitted changes if
      run from a checkout, else ``None``.
    - ``describe``     -- ``git describe --tags --always --dirty`` if available,
      else ``None`` (carries the nearest tag, e.g. ``paper-extraction-2026-02``).
    - ``dependencies`` -- ``{"python": ..., "numpy": ..., "scipy": ...}``.
    - ``summary``      -- one-line human/header string built from the above.

    Examples
    --------
    >>> p = provenance()
    >>> p["summary"]  # doctest: +SKIP
    'phoeniks 1.0.0 (git 9bf5d42, clean)'
    """
    version = _package_version()
    commit = _git("rev-parse", "--short", "HEAD")

    dirty: bool | None = None
    describe: str | None = None
    if commit is not None:
        # --untracked-files=no: only tracked changes count as dirty
        status = _git("status", "--porcelain", "--untracked-files=no")
        dirty = bool(status)
        describe = _git("describe", "--tags", "--always", "--dirty")

    if commit is None:
        summary = f"phoeniks {version} (installed; no git checkout)"
    else:
        summary = (
            f"phoeniks {version} "
            f"(git {commit}, {'dirty' if dirty else 'clean'})"
        )

    return {
        "version": version,
        "commit": commit,
        "dirty": dirty,
        "describe": describe,
        "dependencies": _dependency_versions(),
        "summary": summary,
    }
