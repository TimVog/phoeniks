"""The manual's links, checked in both directions, from the markdown sources.

A topic the app links has to reach a declared anchor, and every topic the app names has to be
registered. The build itself is one more test, skipped where the docs extra is not installed.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from phoeniks.gui import main
from phoeniks.gui.manual import TOPICS

ROOT = Path(__file__).resolve().parents[2]
GUI = ROOT / "src" / "phoeniks" / "gui"
# The markdown sources, read to check the manual registry against them
DOCS_DIR = ROOT / "docs"


# "## Heading { #anchor }", the attr_list spelling
ANCHOR = re.compile(r"\{\s*#([A-Za-z0-9_-]+)\s*\}")
MARKUP_TOPIC = re.compile(r'data-manual="([^"]+)"')
READING_ID = re.compile(r'\bid="([a-z_]+\.[a-z_]+)"')


def declared_anchors() -> dict[str, set[str]]:
    """Every anchor each docs page declares, keyed by the built page path."""
    return {source.relative_to(DOCS_DIR).with_suffix(".html").as_posix():
            set(ANCHOR.findall(source.read_text(encoding="utf-8")))
            for source in sorted(DOCS_DIR.rglob("*.md"))}


def test_every_topic_reaches_a_declared_anchor():
    anchors = declared_anchors()
    broken = []
    for topic, target in TOPICS.items():
        page, _, anchor = target.partition("#")
        if not anchor:
            broken.append(f"{topic} -> {target}: no anchor, it would land on the top of the page")
        elif page not in anchors:
            broken.append(f"{topic} -> {target}: no page {page}")
        elif anchor not in anchors[page]:
            broken.append(f"{topic} -> {target}: {page} declares no anchor {anchor}")
    assert not broken, "topics with no destination:\n  " + "\n  ".join(broken)


def test_anchors_are_unique_within_a_page():
    for source in sorted(DOCS_DIR.rglob("*.md")):
        declared = ANCHOR.findall(source.read_text(encoding="utf-8"))
        twice = {name for name in declared if declared.count(name) > 1}
        assert not twice, f"{source.name} declares {twice} more than once"


def test_the_markup_links_only_registered_topics():
    used = set(MARKUP_TOPIC.findall((GUI / "static" / "index.html").read_text("utf-8")))
    assert used, "the markup names no manual topic"
    assert {f"step.{s}" for s in ("load", "preprocess", "signal", "window", "thickness",
                                  "extract", "save")} <= used, "every step has its mark"
    unknown = sorted(used - set(TOPICS))
    assert not unknown, f"the markup links topics no registry entry claims: {unknown}"


def test_every_reading_has_its_section():
    """A check's mark is "check." plus its reading id, so each reading needs that topic."""
    ids = set(READING_ID.findall((GUI / "readings.py").read_text("utf-8")))
    assert ids, "no reading ids found, the pattern no longer matches readings.py"
    missing = sorted(i for i in ids if f"check.{i}" not in TOPICS)
    assert not missing, f"readings with no manual section: {missing}"
    script = (GUI / "static" / "app.js").read_text("utf-8")
    assert "manualButton(`check.${r.id}`)" in script, "the checks no longer draw their mark"


def test_the_api_hands_over_every_topic():
    reply = main.manual_topics()
    assert set(reply["topics"]) == set(TOPICS)
    assert all(url.startswith("/static/manual/") for url in reply["topics"].values())
    assert reply["note"] == ("" if reply["built"] else main.manual.MISSING_NOTE)


def test_the_manual_window_takes_only_this_program_and_a_hex_ground():
    from phoeniks.gui import bridge
    assert bridge.local_url("http://127.0.0.1:8123/static/manual/app/steps.html#load")
    assert not bridge.local_url("/static/manual/app/steps.html")
    assert not bridge.local_url("https://example.org/")
    assert bridge.hex_triplet("#17181a") == "#17181a"
    assert bridge.hex_triplet("rgb(23, 24, 26)") is None


def test_a_second_question_mark_brings_the_open_manual_to_the_front(monkeypatch):
    """The window is reused, and a reused window behind the app or in the Dock comes forward:
    the i button answers where it is seen."""
    import sys
    import types

    from phoeniks.gui import bridge
    calls = []

    class Window:
        def load_url(self, url):
            calls.append(("load_url", url))

        def restore(self):
            calls.append(("restore",))

        def show(self):
            calls.append(("show",))

    fake = types.SimpleNamespace(windows=[])

    def create_window(title, url, **options):
        window = Window()
        fake.windows.append(window)
        return window
    fake.create_window = create_window
    monkeypatch.setitem(sys.modules, "webview", fake)

    page = bridge.Bridge()
    assert page.open_manual("http://127.0.0.1:8123/static/manual/app/steps.html#load")
    assert calls == []
    assert page.open_manual("http://127.0.0.1:8123/static/manual/app/checks.html#pulse-width")
    assert calls == [("load_url", "http://127.0.0.1:8123/static/manual/app/checks.html#pulse-width"),
                     ("restore",), ("show",)]


def test_a_manual_opened_later_gets_the_title_bar_in_force(monkeypatch):
    """The title bar follows the page's theme, also on a manual window opened after the switch,
    and colors reach Windows as COLORREF, 0x00bbggrr."""
    import sys
    import types

    from phoeniks.gui import bridge, titlebar
    applied = []
    monkeypatch.setattr(titlebar, "apply", lambda *state: applied.append(state))

    class Event(list):
        def __iadd__(self, handler):
            self.append(handler)
            return self

    class Window:
        def __init__(self):
            self.events = types.SimpleNamespace(shown=Event())

    fake = types.SimpleNamespace(windows=[], create_window=lambda title, url, **options: Window())
    monkeypatch.setitem(sys.modules, "webview", fake)

    page = bridge.Bridge()
    page.title_bar("dark", True, "#1f2124", "rgb(1, 2, 3)")
    assert applied == [("dark", True, "#1f2124", None)]
    page.open_manual("http://127.0.0.1:8123/static/manual/app/steps.html#load")
    for handler in page._manual.events.shown:
        handler()
    assert applied[-1] == ("dark", True, "#1f2124", None)
    assert titlebar.colorref("#1f2124") == 0x24211F
    assert titlebar.colorref("#fff") is None


def test_the_manual_wears_the_app_colours_where_material_sees_them():
    sheet = (DOCS_DIR / "assets" / "phoeniks.css").read_text("utf-8")
    style = (GUI / "static" / "style.css").read_text("utf-8")
    scoped = set(re.findall(r'\[data-md-color-scheme="(\w+)"\]\s*\{', sheet))
    assert scoped == {"default", "slate"}
    for block in re.finditer(r"([^{}]*)\{([^}]*)\}", sheet):
        selector = block.group(1).strip().splitlines()[-1].strip()
        assert not ("--md-" in block.group(2) and selector == ":root"), \
            "material sets its variables on body, a :root value is shadowed"
    mine = set(re.findall(r"#[0-9a-fA-F]{6}", sheet))
    assert mine and not mine - set(re.findall(r"#[0-9a-fA-F]{6}", style)), \
        f"colors the app does not use: {sorted(mine - set(re.findall(r'#[0-9a-fA-F]{6}', style)))}"


def test_the_manual_builds(tmp_path):
    pytest.importorskip("mkdocs", reason="the docs extra is not installed")
    pytest.importorskip("material", reason="the docs extra is not installed")
    finished = subprocess.run(
        [sys.executable, "-m", "mkdocs", "build", "--strict", "--site-dir", str(tmp_path)],
        cwd=DOCS_DIR.parent, capture_output=True, text=True, encoding="utf-8",
        # mkdocs writes in the system's code page unless told otherwise, cp1252 on Windows
        env=os.environ | {"PYTHONUTF8": "1"})
    assert finished.returncode == 0, f"mkdocs build failed:\n{finished.stderr[-3000:]}"

    # The manual takes the app's theme by storing it as material's palette choice. Material
    # applies a stored choice at the top of the body, so both scripts have to be on the page.
    page = (tmp_path / "app" / "steps.html").read_text("utf-8")
    assert '__md_get("__palette")' in page, "material no longer applies a stored palette"
    assert '__md_set("__palette"' in page, "the theme override is missing from the page"

    # Nothing the pages load comes from another host: a stylesheet or a font fetched from the
    # network blocks the first paint, and without a connection the window stays blank
    fetched = []
    for built in tmp_path.rglob("*"):
        if built.suffix not in (".html", ".css"):
            continue
        text = built.read_text("utf-8", errors="replace")
        fetched += [f"{built.name}: {m}" for m in re.findall(
            r'<(?:script|img|iframe)[^>]+src="(https?://[^"]+)"', text)]
        fetched += [f"{built.name}: {m}" for m in re.findall(
            r'<link(?![^>]*rel="canonical")[^>]+href="(https?://[^"]+)"', text)]
        fetched += [f"{built.name}: {m}" for m in re.findall(
            r'(?:url\(|@import\s+)["\']?(https?://[^"\')]+)', text)]
    assert not fetched, "the manual loads from the network:\n  " + "\n  ".join(fetched)


def test_the_manual_is_opened_in_the_app_theme():
    """The override stores index 0 for light and 1 for dark, the palette's order in mkdocs.yml,
    and the app sends the theme in force with every link."""
    config = (DOCS_DIR.parent / "mkdocs.yml").read_text("utf-8")
    schemes = re.findall(r"^\s+scheme:\s*(\w+)", config, flags=re.M)
    assert schemes == ["default", "slate"], "light first, then dark, as overrides/main.html assumes"
    script = (GUI / "static" / "app.js").read_text("utf-8")
    assert 'searchParams.set("theme"' in script, "the manual link no longer carries the theme"


def test_every_reference_is_cited_numbered_and_carries_a_doi():
    """Citations are footnotes, [^key] in the text and one definition under References at the
    end of the page, each with a clickable DOI."""
    for source in sorted(DOCS_DIR.rglob("*.md")):
        text = source.read_text("utf-8")
        defined = dict(re.findall(r"^\[\^([\w-]+)\]:\s*(.+)$", text, flags=re.M))
        body = re.sub(r"^\[\^[\w-]+\]:.*$", "", text, flags=re.M)
        cited = set(re.findall(r"\[\^([\w-]+)\]", body))
        name = source.relative_to(DOCS_DIR)
        assert cited == set(defined), \
            f"{name}: cited but undefined {sorted(cited - set(defined))}, " \
            f"defined but uncited {sorted(set(defined) - cited)}"
        if not defined:
            continue
        no_doi = [key for key, entry in defined.items()
                  if not re.search(r"\]\(https://doi\.org/10\.[^)]+\)", entry)]
        assert not no_doi, f"{name}: references without a DOI link {no_doi}"
        # The list is numbered in the order the definitions stand, so they follow first use
        first_use = list(dict.fromkeys(re.findall(r"\[\^([\w-]+)\]", body)))
        assert list(defined) == first_use, f"{name}: references out of the order of first use"
        headings = re.findall(r"^##\s+(.+)$", text, flags=re.M)
        assert headings and headings[-1].startswith("References"), \
            f"{name}: the references are not the page's last section"


def test_links_between_pages_reach_a_declared_anchor():
    """mkdocs checks that a linked page exists, this checks the section on it."""
    anchors = declared_anchors()
    broken = []
    for source in sorted(DOCS_DIR.rglob("*.md")):
        for target, anchor in re.findall(r"\]\(([\w./-]*\.md)#([\w-]+)\)",
                                         source.read_text("utf-8")):
            page = (source.parent / target).resolve().relative_to(DOCS_DIR.resolve())
            if anchor not in anchors.get(page.with_suffix(".html").as_posix(), set()):
                broken.append(f"{source.relative_to(DOCS_DIR)} -> {target}#{anchor}")
    assert not broken, "links to sections that do not exist:\n  " + "\n  ".join(broken)
