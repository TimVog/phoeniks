"""The about window: what it shows, where its links go, and the license list behind it."""

from __future__ import annotations

import json
import re
import sys
import types
from pathlib import Path

from phoeniks.gui import bridge, licenses, main

ROOT = Path(__file__).resolve().parents[2]
GUI = ROOT / "src" / "phoeniks" / "gui"


ABOUT = (GUI / "static" / "about.html").read_text(encoding="utf-8")
INDEX = (GUI / "static" / "index.html").read_text(encoding="utf-8")
APP_JS = (GUI / "static" / "app.js").read_text(encoding="utf-8")


def test_the_about_answer_names_the_version_and_what_it_is_built_on():
    about = main.about()
    assert about["version"] == main.provenance()["version"]
    assert "commit" not in about, "the version alone is cited, one release a day at most"
    assert about["phoeniks"]["license"] == "GPL-3.0-or-later"
    assert about["phoeniks"]["texts"], "the GPL text travels with the program"
    names = {entry["name"] for entry in about["packages"]}
    assert {"Python", "numpy", "scipy", "sympy", "starlette", "pywebview",
            "plotly.js", "MathJax"} <= names
    assert "phoeniks" not in names, "phoeniks has its own line, above the list"
    # Read from the built manual, which a pip install has without mkdocs-material
    assert "Material for MkDocs" in names
    for name in ("Python", "numpy", "plotly.js", "MathJax", "Material for MkDocs"):
        entry = next(e for e in about["packages"] if e["name"] == name)
        assert entry["version"] and entry["license"] and entry["texts"], name


def test_the_named_scripts_are_the_versions_that_are_fetched():
    """The versions in the list are written by hand, so they are held to where each script's
    version is pinned."""
    sys.path.insert(0, str(ROOT / "standalone" / "tools"))
    import fetch_vendor

    pinned = {entry["name"]: entry["version"] for entry in licenses.SCRIPTS}
    assert pinned["plotly.js"] == fetch_vendor.ASSETS["plotly-basic.min.js"][1]
    loader = (ROOT / "docs" / "javascripts" / "mathjax.js").read_text(encoding="utf-8")
    assert f"pinned to {pinned['MathJax']}" in loader
    for script in licenses.SCRIPTS:
        assert script["file"].is_file(), script["file"]


def test_the_walk_follows_extras_and_skips_what_is_not_installed():
    # pytest comes only with phoeniks's dev extra, and wherever the tests run it is installed
    found = {dist.metadata["Name"].lower() for dist in
             licenses.closure(["phoeniks[dev]", "no-such-package-anywhere"])}
    assert {"phoeniks", "numpy", "pytest"} <= found
    assert "pytest" not in {dist.metadata["Name"].lower() for dist in licenses.closure(["phoeniks"])}


def test_a_packaged_program_reads_the_list_the_build_wrote(tmp_path, monkeypatch):
    written = licenses.write(tmp_path / licenses.BUNDLED_NAME)
    assert json.loads(written.read_text(encoding="utf-8"))["phoeniks"]["name"] == "phoeniks"
    # Collected before the bundle stands in for the program's files, which it holds only the list of
    expected = licenses.collect()["packages"]
    monkeypatch.setattr(licenses.resources, "is_frozen", lambda: True)
    monkeypatch.setattr(licenses.resources, "bundled", lambda *parts: tmp_path.joinpath(*parts))
    licenses.load.cache_clear()
    try:
        assert licenses.load()["packages"] == expected
    finally:
        licenses.load.cache_clear()


def test_every_outside_link_leaves_for_the_system_browser():
    """pywebview hands a link with target="_blank" to the system browser, any other one would
    replace the about page inside its window. And nothing on the page is fetched from the
    network: the program runs offline."""
    anchors = re.findall(r"<a\s[^>]*>", ABOUT)
    assert anchors
    for anchor in anchors:
        href = re.search(r'href="([^"]+)"', anchor).group(1)
        assert href.startswith("https://"), href
        assert 'target="_blank"' in anchor and 'rel="noopener"' in anchor, anchor
    assert 'src="/static/tim_vogel.jpg"' in ABOUT
    for density in re.search(r'srcset="([^"]+)"', ABOUT).group(1).split(","):
        url = density.split()[0]
        assert url.startswith("/static/") and (GUI / url.removeprefix("/")).is_file(), url
    loaded = re.findall(r'(?:src|href)="([^"]+)"', re.sub(r"<a\s[^>]*>", "", ABOUT))
    assert loaded and all(url.startswith("/static/") for url in loaded), loaded
    for link in ("https://orcid.org/0000-0002-0539-4331",
                 "https://www.linkedin.com/in/tim-vogel-965026364/",
                 "https://github.com/TimVog/phoeniks/issues"):
        assert f'href="{link}"' in ABOUT


def test_the_masthead_opens_the_about_window_left_of_the_switch():
    assert INDEX.index('id="about-open"') < INDEX.index('id="theme-toggle"')
    assert re.search(r'\$\("about-open"\)\.addEventListener\("click", openAbout\)', APP_JS)


def test_the_about_window_is_reused_and_opens_only_this_program(monkeypatch):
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
        calls.append(("create", title))
        window = Window()
        fake.windows.append(window)
        return window
    fake.create_window = create_window
    monkeypatch.setitem(sys.modules, "webview", fake)

    page = bridge.Bridge()
    assert not page.open_about("https://example.org/about.html")
    assert page.open_about("http://127.0.0.1:8123/static/about.html?theme=dark")
    assert page.open_about("http://127.0.0.1:8123/static/about.html?theme=light")
    assert calls == [("create", "about phoeniks"),
                     ("load_url", "http://127.0.0.1:8123/static/about.html?theme=light"),
                     ("restore",), ("show",)]
    # The manual keeps its own window
    page.open_manual("http://127.0.0.1:8123/static/manual/app/steps.html#load")
    assert calls[-1] == ("create", "phoeniks manual")
