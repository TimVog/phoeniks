"""The examples of the manual's page "Using phoeniks from Python" and of the README run as written.

Every Python block on the page runs, in order and in one namespace, in a folder holding the COC
example as reference.csv and sample.csv, and a cuvette computed with the page's geometry as
air.csv, empty.csv and filled.csv.
"""
import re
import shutil
from pathlib import Path

import numpy as np

from phoeniks.config import N_AIR
from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig
from phoeniks.types import Layer, LayerStack

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "docs" / "python" / "index.md"
README = ROOT / "README.md"
EXAMPLE = ROOT / "src" / "phoeniks" / "gui" / "sample_data" / "coc"
# The page's cuvette: 1.25 mm windows around a 100 um gap
WINDOW, GAP = 1.25e-3, 100e-6
N_WINDOW, N_WATER, K_WATER = 1.95, 2.1, 0.05


def _write_cuvette(folder: Path) -> None:
    """Air, the empty and the filled cuvette, as a spectrometer in air would record them."""
    dt, size = 20e-15, 8192
    t = -40e-12 + np.arange(size) * dt
    tau = 0.25e-12
    air = -t / tau * np.exp(-(t / tau) ** 2)
    f = np.fft.rfftfreq(size, dt)
    omega = 2 * np.pi * f
    inside = (f >= 0.05e12) & (f <= 6e12)
    window = np.array([[N_WINDOW, 0.0]])

    def through(middle):
        cuvette = LayerStack([Layer("window", WINDOW, window), Layer("gap", GAP, middle),
                              Layer("window", WINDOW, window)], n_ambient=N_AIR)
        h = PathBuilder(cuvette, PathBuilderConfig(max_echoes=3, amplitude_cutoff=1e-6)).build_transfer_function()
        spectrum = np.zeros_like(omega, dtype=complex)
        # The ambient's own path through the stack's thickness is the reference's
        spectrum[inside] = np.fft.rfft(air)[inside] * h(omega[inside], 1.0, 0.0)
        return np.fft.irfft(spectrum, size)

    traces = {"air": air, "empty": through(np.array([[N_AIR, 0.0]])),
              "filled": through(np.array([[N_WATER, K_WATER]]))}
    for name, signal in traces.items():
        rows = "\n".join(f"{float(a)!r},{float(b)!r}" for a, b in zip(t, signal, strict=True))
        (folder / f"{name}.csv").write_text(f"# columns = time (s), amplitude\n{rows}\n",
                                            encoding="utf-8")


def _blocks(page: Path = PAGE):
    text = page.read_text(encoding="utf-8")
    return re.findall(r"```python\n(.*?)\n```", text, re.S)


def test_the_python_page_runs_as_written(tmp_path, monkeypatch):
    for role in ("reference", "sample"):
        shutil.copyfile(EXAMPLE / f"{role}.csv", tmp_path / f"{role}.csv")
    _write_cuvette(tmp_path)
    monkeypatch.chdir(tmp_path)
    namespace = {}
    blocks = _blocks()
    assert len(blocks) >= 7, "the page lost its examples"
    for code in blocks:
        exec(compile(code, str(PAGE), "exec"), namespace)
    assert (tmp_path / "COC.zip").is_file() and (tmp_path / "water.zip").is_file()
    # The cuvette examples find what the cuvette was computed with
    gap = namespace["gap"]
    assert abs(gap.thickness - GAP) < 2e-6, gap.thickness
    water = namespace["result"]["water"]
    band = (water.frequency >= 0.5e12) & (water.frequency <= 2.0e12)
    assert abs(np.nanmedian(water.n[band]) - N_WATER) < 0.01


def test_the_readme_example_runs_as_written(tmp_path, monkeypatch):
    for role in ("reference", "sample"):
        shutil.copyfile(EXAMPLE / f"{role}.csv", tmp_path / f"{role}.csv")
    monkeypatch.chdir(tmp_path)
    blocks = _blocks(README)
    assert blocks, "the README lost its example"
    namespace = {}
    for code in blocks:
        exec(compile(code, str(README), "exec"), namespace)
    assert (tmp_path / "COC.zip").is_file()
