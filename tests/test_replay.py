"""A result file and the raw files it names derive the result again, bit for bit.

That is what the header is for: every setting that changes the numbers stands in it. These
tests catch a setting missing from the header where one of them moves it from its default.
test_settings_recorded.py catches every new argument of the pipeline.
"""
import sys
from pathlib import Path

import numpy as np

from phoeniks import analyze_echoes, calculate_fft, cut_time, extract, interpolate, load, window
from phoeniks.extraction.optimization import OptimizationConfig, optimize_refractive_index
from phoeniks.io.material import load_material
from phoeniks.io.session import as_input
from phoeniks.io.text import read
from phoeniks.types import Layer, LayerStack, ThicknessResult
from phoeniks.utils.analytical import get_initial_refractive_index

sys.path.insert(0, str(Path(__file__).parent))
from replay import assert_rederived

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _inputs():
    files = {role: read(EXAMPLE / f"{role}.csv") for role in ("reference", "sample")}
    keys = {}
    for role, table in files.items():
        # The keys save_result writes, the file named where these tests keep it
        keys |= as_input(table.trace(), None).keys(role) | {f"{role}_file": f"{role}.csv"}
    return files, keys


def test_a_slab_from_the_facade_is_derived_again(tmp_path):
    files, keys = _inputs()
    data = extract(files["reference"].trace(), files["sample"].trace(), thickness=1.5177e-3)
    result = data._to_csv(tmp_path / "COC.csv", material="COC", header_extra=keys)
    assert_rederived(result, EXAMPLE)


def test_a_stack_with_a_known_material_from_an_earlier_result_is_derived_again(tmp_path):
    """The COC result serves as a known layer in front of a film solved for. The sample's delay
    line moved by 1 ps, the echo search is narrowed, the start values are filtered and every
    2nd frequency is solved: settings away from every default, so each has to be in the header."""
    files, keys = _inputs()
    (tmp_path / "runs").mkdir()
    coc = extract(files["reference"].trace(), files["sample"].trace(), thickness=1.5177e-3)
    known = coc._to_csv(tmp_path / "runs" / "COC.csv", material="COC", header_extra=keys)

    (t_ref, ref), (t_sam, sam) = files["reference"].trace(), files["sample"].trace()
    data = load((t_ref, ref), (t_sam, sam), sample_time_offset=1e-12)
    data = interpolate(cut_time(data, start=-60e-12), max_frequency=20e12)
    data = analyze_echoes(data, n_min=1.4, n_max=1.7, max_echoes=3)
    data = calculate_fft(window(data, t_rolloff=4e-12), n=2 ** 17)
    data.thickness = ThicknessResult(value=1.6e-3, method="start values")
    data = get_initial_refractive_index(data)
    stack = LayerStack(layers=[Layer("COC", 0.5e-3, load_material(known)),
                               Layer("film", 1.0177e-3, "solve")])
    data = optimize_refractive_index(data, layer_stack=stack, max_echoes=2, config=OptimizationConfig(
        n_bounds=(1.3, 2.0), freq_step=2, filter_starts=True, n_eff=1.53))
    assert np.isfinite(data.n).sum() > 100
    result = data._to_csv(tmp_path / "film.csv", material="film", header_extra=keys,
                         known_files={"COC": "runs/COC.csv"})
    assert_rederived(result, tmp_path, files={role: EXAMPLE / f"{role}.csv"
                                              for role in ("reference", "sample")})
