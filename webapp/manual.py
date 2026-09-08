"""Where the manual lives, and what the program is allowed to link to.

**The program holds a topic, never a URL.** A screen marks an element with a topic name such as
`check.radial_sampling`, this module says which page and anchor that topic is, and the manual
declares the anchor explicitly. Three consequences, and the third is the reason for the
indirection:

- Rewording a heading cannot move a link, because the anchor is declared with `attr_list`
  rather than generated from the heading text.
- Moving a section to a different page is one edit here, not one edit per screen that links
  to it.
- **A link that no longer resolves fails the suite**, `tests/test_manual.py`, rather than
  landing the reader on the top of a page and saying nothing. That is the whole point: the
  interface deletes its own on-screen explanations in favor of this document, so a broken
  link is a lost explanation and not a cosmetic defect.

`TOPICS` is the registry and it is the only place a page name appears. Nothing else in the
package builds a manual path.

**The built site is generated and gitignored.** `mkdocs.yml` writes it into this package's
static tree, so the interface's existing `/static` mount serves it and there is no second
mount and no second server. Build it with

    .venv/bin/mkdocs build

and see `MISSING_NOTE` for what the interface says when nobody has.
"""

from __future__ import annotations

from pathlib import Path

# Where `mkdocs build` puts the site, and where `/static` therefore serves it from.
MANUAL_DIR = Path(__file__).parent / "static" / "manual"
MANUAL_URL = "/static/manual"

# The markdown sources, needed only by the test that checks this registry against them. The
# interface never reads these.
DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"

MISSING_NOTE = (
    "The manual has not been built. Run `mkdocs build` in the project root, or install the "
    "docs dependency group first with `pip install --group docs`."
)

# topic -> "page.html#anchor". Grouped by what the topic belongs to rather than alphabetically,
# because these are read against the screens that link them.
TOPICS: dict[str, str] = {
    # The document itself.
    "manual.start": "index.html#where-to-start",
    "manual.linking": "index.html#how-linking-works",
    "manual.purpose": "index.html#purpose",

    # The live checks, left rail, recomputed as the form is typed.
    "check.radial_sampling": "checks.html#radial-sampling",
    "check.scan_range": "checks.html#scan-range",
    "check.z_sampling": "checks.html#z-sampling",
    "check.aperture": "checks.html#aperture",
    "check.absorption": "checks.html#absorption",
    "check.self_focusing": "checks.html#self-focusing",
    "check.time_sampling": "checks.html#time-sampling",

    # The gates a run reports. `no-threshold` is linked from the group heading, because why a
    # reading ships without a level is a question about the group and not about any one of them.
    "gate.group": "gates.html#no-threshold",
    "gate.points_across_beam": "gates.html#points-across-beam",
    "gate.boundary_loss": "gates.html#boundary-loss",
    "gate.linear_error": "gates.html#linear-error",

    # The derived panel. One topic per line it prints.
    "derived.rayleigh_range": "derived.html#rayleigh-range",
    "derived.zeta_m": "derived.html#zeta-m",
    "derived.dphi0": "derived.html#dphi0",
    "derived.q0": "derived.html#q0",
    "derived.aperture_transmittance": "derived.html#aperture-transmittance",
    "derived.rho_max": "derived.html#rho-max",
    "derived.a_tau": "derived.html#a-tau",
    "derived.averaged_phase": "derived.html#averaged-phase",

    # The steps of each mode.
    "step.sample": "simulate.html#sample",
    "step.beam": "simulate.html#beam",
    "step.scan": "simulate.html#scan",
    "step.regime": "simulate.html#regime",
    "step.run": "simulate.html#run",
    "step.files": "extract.html#files",
    "step.conditions": "extract.html#conditions",
    "step.inspect": "extract.html#inspect",
    "step.fit": "extract.html#fit",
    "step.session": "extract.html#session",

    # Physics a label on a screen cannot carry.
    "concept.thin_sample": "physics.html#thin-sample",
    "concept.weak_phase": "physics.html#weak-phase",
    "concept.regime_map": "physics.html#regime-map",
    "concept.sign_convention": "physics.html#sign-convention",
    "concept.units": "physics.html#units",
    "concept.n2_eff": "physics.html#n2-eff",
    "concept.pulse_shape": "physics.html#pulse-shape",
    "concept.joint_fit": "physics.html#joint-fit",
    "concept.residual_whiteness": "physics.html#residual-whiteness",
}


def url_for(topic: str) -> str | None:
    """The served URL for a topic, or `None` if nothing claims that name.

    `None` rather than a raise: a screen asking for a topic that does not exist should lose its
    link and keep working, and the test is what makes sure that never reaches anyone.
    """
    target = TOPICS.get(topic)
    return None if target is None else f"{MANUAL_URL}/{target}"


def is_built() -> bool:
    """Whether `mkdocs build` has been run into this package."""
    return (MANUAL_DIR / "index.html").is_file()
