"""Build hook that writes the version and the commit hash into the package.

An installed phoeniks has no git to ask, so provenance reads both from the generated
src/phoeniks/_version.py. The version itself comes from the git tag through hatch-vcs.
The hash comes from the first source that has it: this project's own git repository,
the .git_archival.txt that git fills in when it creates a release zip, or the
_version.py already shipped inside a source distribution.
"""

import re
import subprocess
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

VERSION_FILE = Path("src/phoeniks/_version.py")
# The GUI's manual, built by "mkdocs build" and gitignored, see [tool.hatch.build] artifacts
MANUAL = Path("src/phoeniks/gui/static/manual/index.html")

TEMPLATE = '''\
# Generated at build time by hatch_build.py. Do not edit and do not track.
__version__ = {version!r}
__commit__ = {commit!r}
'''


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _hash_from_git(root: Path) -> str | None:
    # Only this project's own repository counts, not one that happens to contain it.
    toplevel = _git(root, "rev-parse", "--show-toplevel")
    if toplevel is None or Path(toplevel).resolve() != root.resolve():
        return None
    return _git(root, "rev-parse", "--short", "HEAD")


def _hash_from_archive(root: Path) -> str | None:
    # Outside a git archive the placeholder stays unfilled and does not match.
    archival = root / ".git_archival.txt"
    if not archival.is_file():
        return None
    match = re.search(r"^node:\s*([0-9a-f]{40})\s*$", archival.read_text(), re.MULTILINE)
    return match.group(1)[:7] if match else None


def _hash_from_sdist(root: Path) -> str | None:
    shipped = root / VERSION_FILE
    if not shipped.is_file():
        return None
    match = re.search(r"^__commit__ = '([0-9a-f]{7,40})'$", shipped.read_text(), re.MULTILINE)
    return match.group(1) if match else None


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        commit = _hash_from_git(root) or _hash_from_archive(root) or _hash_from_sdist(root)
        (root / VERSION_FILE).write_text(
            TEMPLATE.format(version=self.metadata.version, commit=commit))
        build_data["artifacts"].append(str(VERSION_FILE))
        # A wheel without the manual builds, for "pip install git+..." from a fresh clone, and
        # its GUI points to the online manual. A release must carry it, so the build says so.
        if self.target_name == "wheel" and version != "editable" and not (root / MANUAL).is_file():
            self.app.display_warning("phoeniks: the wheel has no manual. Run 'mkdocs build' "
                                     "first, a release wheel must carry it.")
