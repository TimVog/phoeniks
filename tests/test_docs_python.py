"""The examples of the manual's page "Using phoeniks from Python" run as written.

Every Python block on the page runs, in order and in one namespace, in a folder holding the COC
example as reference.csv and sample.csv. A block marked "not run" needs measurements of a
person's own (a cuvette) and is only compiled.
"""
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "docs" / "python" / "index.md"
EXAMPLE = ROOT / "webapp" / "sample_data" / "coc"


def _blocks():
    text = PAGE.read_text(encoding="utf-8")
    for match in re.finditer(r"(?P<before>[^\n]*)\n```python\n(?P<code>.*?)\n```", text, re.S):
        yield "not run" in match["before"], match["code"]


def test_the_python_page_runs_as_written(tmp_path, monkeypatch):
    for role in ("reference", "sample"):
        shutil.copyfile(EXAMPLE / f"{role}.csv", tmp_path / f"{role}.csv")
    monkeypatch.chdir(tmp_path)
    namespace = {}
    blocks = list(_blocks())
    assert sum(not skipped for skipped, _ in blocks) >= 5, "the page lost its examples"
    for skipped, code in blocks:
        compiled = compile(code, str(PAGE), "exec")
        if not skipped:
            exec(compiled, namespace)
    assert (tmp_path / "COC.zip").is_file() and (tmp_path / "COC from arrays.zip").is_file()
