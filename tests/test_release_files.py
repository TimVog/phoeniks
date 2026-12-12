"""The files a release names its version in agree, so what is tagged and archived is complete.
The release workflow checks them against the release date, see .github/workflows/release.yml."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_citation_cff_names_the_newest_release_in_the_changelog():
    """Between releases both name the last one, and a release commit renames both at once."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    newest = re.search(r"^## (\d{4}\.\d{1,2}\.\d{1,2})\s*$", changelog, re.M).group(1)
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(rf'^version: "{re.escape(newest)}"\s*$', cff, re.M)
    year, month, day = (int(part) for part in newest.split("."))
    assert re.search(rf'^date-released: "{year:04d}-{month:02d}-{day:02d}"\s*$', cff, re.M)
