"""Where the manual lives, and what the program may link to.

The program holds a topic, never a URL. A screen marks an element with a topic name such as
"step.thickness", this module says which page and anchor that topic is, and the manual declares
the anchor itself with attr_list, "## Thickness { #thickness }". So rewording a heading cannot
move a link, moving a section to another page is one edit here, and tests/gui/test_manual.py fails
on a topic whose anchor does not exist.

A check's topic is "check." plus its reading id, so every reading in readings.py has its
section in the manual and the page needs no list of its own.

The built site is generated and gitignored. mkdocs.yml writes it into this package's static
tree, so the existing /static mount serves it. Build it from the repository root with

    mkdocs build
"""

from __future__ import annotations

from . import resources

# Where mkdocs build puts the site, and where /static therefore serves it from.
MANUAL_DIR = resources.bundled("static", "manual")
MANUAL_URL = "/static/manual"

MISSING_NOTE = ("This copy of phoeniks came without its manual, which is online at "
                "https://timvog.github.io/phoeniks. From a checkout, run \"mkdocs build\" in the "
                "repository root, "
                "after \"pip install -e .[docs]\" if mkdocs is missing.")

# topic -> "page.html#anchor", grouped by what links to it
TOPICS: dict[str, str] = {
    "manual.home": "index.html#contents",
    "manual.start": "app/index.html#start",
    "app.checks": "app/index.html#checks",

    # The rail, one per step
    "step.geometry": "app/steps.html#geometry",
    "step.load": "app/steps.html#load",
    "step.preprocess": "app/steps.html#preprocess",
    "step.pulse": "app/steps.html#pulse",
    "step.signal": "app/steps.html#signal",
    "step.window": "app/steps.html#window",
    "step.thickness": "app/steps.html#thickness",
    "step.extract": "app/steps.html#extract",
    "step.save": "app/steps.html#save",

    # A choice inside a step that needs more than its label
    "save.grid": "app/steps.html#save-grid",

    # The thickness tree's columns
    "tree.seed": "app/steps.html#thickness-seed",
    "tree.local": "app/steps.html#thickness-local",
    "tree.median": "app/steps.html#thickness-median",
    "tree.gates": "app/steps.html#quasi-space-gates",

    # The readings, "check." plus the reading id
    "check.preprocess.noise": "app/checks.html#preprocess-noise",
    "check.preprocess.sampling": "app/checks.html#preprocess-sampling",
    "check.preprocess.grid": "app/checks.html#preprocess-grid",
    "check.pulse.width": "app/checks.html#pulse-width",
    "check.pulse.broadening": "app/checks.html#pulse-broadening",
    "check.pulse.echo": "app/checks.html#pulse-echo",
    "check.pulse.clearance": "app/checks.html#pulse-clearance",
    "check.echo.resolution": "app/checks.html#echo-resolution",
    "check.echo.count": "app/checks.html#echo-count",
    "check.echo.separation": "app/checks.html#echo-separation",
    "check.echo.index": "app/checks.html#echo-index",
    "check.echo.estimate": "app/checks.html#echo-estimate",
    "check.window.main_pulse": "app/checks.html#window-main-pulse",
    "check.window.echoes": "app/checks.html#window-echoes",
    "check.window.rolloff": "app/checks.html#window-rolloff",
    "check.band.extent": "app/checks.html#band-extent",
    "check.thickness.spectrum": "app/checks.html#thickness-spectrum",
    "check.thickness.spread": "app/checks.html#thickness-spread",
    "check.extract.bounds": "app/checks.html#extract-bounds",
    "check.optimize.converged": "app/checks.html#optimize-converged",
    "check.optimize.rail": "app/checks.html#optimize-rail",
    "check.alpha.thin": "app/checks.html#alpha-thin",
    "check.alpha.negative": "app/checks.html#alpha-negative",

    # Physics a label cannot carry
    "concept.sign_convention": "theory/model.html#sign-convention",
    "concept.transfer_function": "theory/model.html#transfer-function",
    "concept.fabry_perot": "theory/model.html#fabry-perot",
    "concept.optical_constants": "theory/model.html#optical-constants",
    "concept.frequency_by_frequency": "theory/model.html#frequency-by-frequency",
    "concept.thickness_degeneracy": "theory/model.html#thickness-degeneracy",
    "concept.quasi_space": "theory/model.html#quasi-space",
    "concept.total_variation": "theory/model.html#total-variation",
    "concept.offset_exponential": "theory/model.html#offset-exponential",
    "concept.qs_scheller": "theory/model.html#qs-scheller",
    "concept.median": "theory/model.html#median",
}


def url_for(topic: str) -> str | None:
    """The served URL for a topic, or None if nothing claims that name. A screen asking for an
    unknown topic loses its link and keeps working, the test keeps that from shipping."""
    target = TOPICS.get(topic)
    return None if target is None else f"{MANUAL_URL}/{target}"


def is_built() -> bool:
    """Whether mkdocs build has been run into this package."""
    return (MANUAL_DIR / "index.html").is_file()
