"""provenance(): which source it reads, and that it never raises."""

import re
import subprocess
import sys
import types

import pytest

import phoeniks
from phoeniks.utils import provenance as prov

VERSION = re.compile(r"^\d{4}\.\d{1,2}\.\d{1,2}(\.post\d+)?$|^0\.0\.post\d+$")


def test_a_checkout_reads_git():
    head = subprocess.run(["git", "-C", str(prov._REPO_ROOT), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()
    p = phoeniks.provenance()
    assert p["source"] == "git"
    assert p["commit"] == head
    assert VERSION.match(p["version"])
    assert phoeniks.__version__ == p["version"]


def _installed(monkeypatch, version_module):
    monkeypatch.setattr(prov, "_in_checkout", lambda: False)
    monkeypatch.setitem(sys.modules, "phoeniks._version", version_module)


def test_an_install_reads_the_build_and_never_calls_git(monkeypatch):
    baked = types.SimpleNamespace(__version__="2026.9.30", __commit__="1a2b3c4")
    _installed(monkeypatch, baked)
    monkeypatch.setattr(prov, "_git", lambda *a: pytest.fail("an install must not call git"))
    p = prov.provenance()
    assert (p["version"], p["commit"], p["dirty"], p["source"]) == ("2026.9.30", "1a2b3c4", False, "build")
    assert p["summary"] == "phoeniks 2026.9.30 (1a2b3c4)"


def test_a_frozen_program_built_inside_a_checkout_never_calls_git(monkeypatch):
    """git from a windowed program flashes a console window on Windows, and a checkout
    around the executable says nothing about the code inside it."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "phoeniks._version",
                        types.SimpleNamespace(__version__="2026.9.30", __commit__="1a2b3c4"))
    monkeypatch.setattr(prov, "_git", lambda *a: pytest.fail("a frozen program must not call git"))
    assert prov.provenance()["summary"] == "phoeniks 2026.9.30 (1a2b3c4)"


def test_a_dirty_build_says_so(monkeypatch):
    _installed(monkeypatch, types.SimpleNamespace(__version__="2026.9.30.post0+dirty",
                                                  __commit__="1a2b3c4"))
    assert prov.provenance()["summary"] == "phoeniks 2026.9.30.post0+dirty (1a2b3c4-dirty)"


def test_an_install_without_a_version_file_reports_unknown(monkeypatch):
    _installed(monkeypatch, None)  # a None entry makes the import fail
    p = prov.provenance()
    assert (p["version"], p["commit"]) == ("unknown", None)
    assert p["summary"] == "phoeniks unknown (unknown)"


def test_a_checkout_without_working_git_reports_unknown_rather_than_raising(monkeypatch):
    monkeypatch.setattr(prov, "_in_checkout", lambda: True)
    monkeypatch.setattr(prov, "_git", lambda *a: None)
    p = prov.provenance()
    assert (p["commit"], p["source"]) == (None, "git")
    assert p["summary"].endswith("(unknown)")


@pytest.mark.parametrize("described, expected", [
    ("2026.9.30-0-g1a2b3c4", "2026.9.30"),
    ("2026.9.30-3-g1a2b3c4", "2026.9.30.post3"),
    (None, "0.0.post78"),
])
def test_the_checkout_version_follows_the_build_rule(monkeypatch, described, expected):
    answers = {"describe": described, "rev-list": "78"}
    monkeypatch.setattr(prov, "_git", lambda cmd, *a: answers[cmd])
    assert prov._version_from_git() == expected
