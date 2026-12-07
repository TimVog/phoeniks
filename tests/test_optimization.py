from pathlib import Path

import numpy as np
import pytest
from scipy.constants import c

from phoeniks.extraction.optimization import OptimizationConfig, optimize_refractive_index
from phoeniks.io.loader import load
from phoeniks.io.text import read
from phoeniks.preprocessing.echo_analysis import analyze_echoes
from phoeniks.preprocessing.freq_data import calculate_fft
from phoeniks.preprocessing.interpolating import interpolate
from phoeniks.preprocessing.time_domain import cut_time
from phoeniks.preprocessing.windowing import window
from phoeniks.types import ThicknessResult
from phoeniks.utils.analytical import get_initial_refractive_index

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _prepared():
    """The COC example up to the optimizer, at the caliper thickness."""
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    d = interpolate(cut_time(load(ref, sam)))
    d = analyze_echoes(d, n_min=1.3, n_max=8.0, max_echoes=5)
    d = calculate_fft(window(d, auto_detect=True, t_rolloff=5e-12))
    d.windowed.freq_range = (0.2e12, d.windowed.freq_range[1])
    d.thickness = ThicknessResult(value=1.518e-3, method="provided by user")
    return get_initial_refractive_index(d)


def test_on_frequency_reports_every_frequency_with_its_result():
    """Called once per frequency, counting up to the total, with the n and k that end up in
    the result at that frequency, from the lowest frequency up."""
    calls = []
    data = optimize_refractive_index(
        _prepared(), config=OptimizationConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0)),
        on_frequency=lambda *args: calls.append(args))

    done, total, freq, n, k = (np.array(column) for column in zip(*calls, strict=True))
    np.testing.assert_array_equal(done, np.arange(1, len(calls) + 1))
    assert np.all(total == len(calls))
    assert len(calls) == np.count_nonzero(~np.isnan(data.optimized.n))

    # The nearest bin of the even frequency grid: omega / 2 pi is not bit for bit the stored
    # frequency, so an exact lookup would land one bin off now and then.
    grid = data.windowed.frequency
    where = np.rint((freq - grid[0]) / (grid[1] - grid[0])).astype(int)
    np.testing.assert_allclose(grid[where], freq, rtol=1e-9)
    np.testing.assert_array_equal(data.optimized.n[where], n)
    np.testing.assert_array_equal(data.optimized.k[where], k)

    assert np.all(np.diff(freq) > 0)


def test_without_on_frequency_the_result_is_unchanged():
    config = OptimizationConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0))
    plain = optimize_refractive_index(_prepared(), config=config)
    watched = optimize_refractive_index(_prepared(), config=config,
                                        on_frequency=lambda *args: None)
    np.testing.assert_array_equal(plain.optimized.n, watched.optimized.n)
    assert plain.optimized.n[~np.isnan(plain.optimized.n)].size > 100
    assert watched.optimized.k == pytest.approx(plain.optimized.k, nan_ok=True)


def test_a_frequency_the_optimizer_did_not_converge_at_is_nan(monkeypatch, caplog):
    """A minimizer that gives up hands back where it stopped, usually the start value. That
    must not pass for a result: it is left as NaN, and the log says how many, once."""
    import phoeniks.extraction.optimization as optimization
    real = optimization._run_inner_optimizer
    calls = [0]

    def every_tenth_fails(*args, **kwargs):
        calls[0] += 1
        result = real(*args, **kwargs)
        if calls[0] % 10 == 0:
            result.success = False
        return result
    monkeypatch.setattr(optimization, "_run_inner_optimizer", every_tenth_fails)

    seen = []
    with caplog.at_level("WARNING", logger=optimization.logger.name):
        data = optimize_refractive_index(
            _prepared(), config=OptimizationConfig(optimizer="TNC", n_bounds=(1.4, 1.8),
                                                   k_bounds=(-0.05, 1.0)),
            on_frequency=lambda *args: seen.append(args))

    total = len(seen)
    failed = sum(np.isnan(n) for _, _, _, n, _ in seen)
    assert failed == total // 10
    in_band = ~np.isnan(data.windowed.frequency) & (data.windowed.frequency >= 0.2e12) \
        & (data.windowed.frequency <= data.windowed.freq_range[1])
    assert np.count_nonzero(np.isnan(data.optimized.n[in_band])) == failed
    summaries = [r for r in caplog.records if "did not converge" in r.getMessage()]
    assert len(summaries) == 1
    assert f"{failed} of {total} frequencies" in summaries[0].getMessage()


def test_every_frequency_of_the_example_converges():
    """The clean COC trace converges everywhere, so leaving failures as NaN costs it nothing."""
    data = optimize_refractive_index(
        _prepared(), config=OptimizationConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0)))
    lo, hi = data.windowed.freq_range
    band = (data.windowed.frequency >= lo) & (data.windowed.frequency <= hi)
    assert not np.any(np.isnan(data.optimized.n[band]))


def test_solutions_on_a_bound_are_summed_up_in_one_line(caplog):
    """COC has n of about 1.53, so an upper bound of 1.5 pins part of the band to it. One
    line says how many, rather than one per frequency. Gauss-Newton and TNC both hand the
    value on the bound back."""
    import phoeniks.extraction.optimization as optimization
    with caplog.at_level("DEBUG", logger=optimization.logger.name):
        data = optimize_refractive_index(
            _prepared(), config=OptimizationConfig(n_bounds=(1.3, 1.5), k_bounds=(-0.05, 1.0)))
    lo, hi = data.windowed.freq_range
    band = (data.windowed.frequency >= lo) & (data.windowed.frequency <= hi)
    n = data.optimized.n[band]
    pinned = int(np.count_nonzero(np.isclose(n, 1.3) | np.isclose(n, 1.5)))
    assert pinned > 100
    lines = [r.getMessage() for r in caplog.records if "sits on a bound" in r.getMessage()]
    assert lines == [f"n sits on a bound of [1.30, 1.50] at {pinned} of {band.sum()} frequencies."]
    assert not [r for r in caplog.records if "close to boundaries" in r.getMessage()]



def _slab(omega, n, k, d=None):
    """H of a bare phase delay through 1 mm, enough for the solver: ln H = -i n~ omega d / c."""
    return np.exp(-1j * (n - 1j * k) * omega * 1e-3 / c)


def _slab_dn(omega, n, k, d=None):
    return -1j * omega * 1e-3 / c * _slab(omega, n, k)


def test_gauss_newton_reports_why_it_stopped():
    """Solved inside the bounds: no stop. Held at a bound: the bound is the answer, as with
    TNC. One damped step short of the root: the iteration limit. ln H of the slab is linear in
    n~, so an undamped step would land on the root at once."""
    from phoeniks.extraction.optimization import _gauss_newton
    omega = 2 * np.pi * 1e12
    measured = _slab(omega, 1.53, 0.002)
    n, k, stop = _gauss_newton(omega, measured, _slab, _slab_dn, 1.5, 0.01, (1.3, 1.8), (-0.1, 1.0))
    assert stop is None and n == pytest.approx(1.53, abs=1e-6) and k == pytest.approx(0.002, abs=1e-6)
    n, k, stop = _gauss_newton(omega, measured, _slab, _slab_dn, 1.4, 0.01, (1.3, 1.5), (-0.1, 1.0))
    assert stop is None and n == pytest.approx(1.5)
    n, k, stop = _gauss_newton(omega, measured, _slab, _slab_dn, 1.56, 0.01, (1.3, 1.8),
                               (-0.1, 1.0), max_iter=1)
    assert stop == "the iteration limit"


def test_a_frequency_gauss_newton_did_not_solve_is_nan(monkeypatch, caplog):
    """Where Gauss-Newton stops without a solution the frequency is NaN, and the one summary
    line names the cause."""
    import phoeniks.extraction.optimization as optimization
    real = optimization._gauss_newton
    calls = [0]

    def every_tenth_runs_out(*args, **kwargs):
        calls[0] += 1
        n, k, stop = real(*args, **kwargs)
        return n, k, "the iteration limit" if calls[0] % 10 == 0 else stop
    monkeypatch.setattr(optimization, "_gauss_newton", every_tenth_runs_out)

    seen = []
    with caplog.at_level("WARNING", logger=optimization.logger.name):
        optimize_refractive_index(
            _prepared(), config=OptimizationConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0)),
            on_frequency=lambda *args: seen.append(args))
    failed = sum(np.isnan(n) for _, _, _, n, _ in seen)
    assert failed == len(seen) // 10
    lines = [r.getMessage() for r in caplog.records if "did not converge" in r.getMessage()]
    assert len(lines) == 1
    assert f"({failed} stopped at the iteration limit)" in lines[0]


def test_a_reference_stack_reaches_the_model_and_the_result(tmp_path):
    """The ambient medium written out as the reference stack gives the default result. The
    stack is recorded, and the result file describes it."""
    from phoeniks.config import N_AIR
    from phoeniks.types import Layer, LayerStack
    data = _prepared()
    ambient = LayerStack(layers=[Layer("air", thickness=1.518e-3, material=np.array([[N_AIR, 0.0]]))])
    default = optimize_refractive_index(data)
    referenced = optimize_refractive_index(data, reference_stack=ambient)
    np.testing.assert_allclose(referenced.optimized.n, default.optimized.n, rtol=1e-9, equal_nan=True)
    np.testing.assert_allclose(referenced.optimized.k, default.optimized.k, rtol=1e-7, atol=1e-12,
                               equal_nan=True)
    # The stack as computed with, each thickness as the result file states it
    recorded = referenced.optimized.reference_stack
    assert [(layer.name, layer.thickness) for layer in recorded.layers] == [("air", 1.518e-3)]
    from phoeniks.io.result_header import check
    text = referenced._to_csv(tmp_path / "result.csv", material="COC").read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert "# reference_layer1_material = air\n" in text
    assert "# known_material1 = air\n" in text and "known_material2" not in text
    # The path set, so a reader can check its own: the slab's direct path and its echoes. The
    # reference's air layer in air reflects nothing, so its echoes fall below the cutoff
    used = referenced.optimized
    assert used.model_paths == used.n_echoes + 1
    assert used.model_reference_paths == 1 and default.optimized.model_reference_paths is None
    assert (f"# model_paths = {used.model_paths}\n"
            f"# model_reference_paths = {used.model_reference_paths}\n"
            f"# path_amplitude_cutoff = 0.0001\n"
            f"# path_amplitude_frequency = 0.3 THz\n"
            f"# path_time_cutoff = {float(used.time_cutoff)!r} s\n") in text


def test_the_band_is_narrowed_to_where_the_known_materials_are_given(caplog):
    """A known material given per frequency, from 0.5 to 1.5 THz: the extraction runs there and
    says so, instead of failing at every frequency outside it. The result carries the narrowed
    band, so a result file has no rows beyond it."""
    import logging

    from phoeniks.types import Layer, LayerStack
    data = _prepared()
    f = np.linspace(0.5e12, 1.5e12, 11)
    coating = np.column_stack([f, np.full_like(f, 1.5), np.zeros_like(f)])
    stack = LayerStack(layers=[Layer("coating", thickness=1e-6, material=coating),
                               Layer("sample", thickness=1.518e-3, material="solve")])
    with caplog.at_level(logging.WARNING, logger="phoeniks.extraction.optimization"):
        result = optimize_refractive_index(data, layer_stack=stack)
    finite = result.windowed.frequency[np.isfinite(result.optimized.n)]
    assert finite.min() >= 0.5e12 and finite.max() <= 1.5e12
    assert np.isfinite(result.optimized.n).sum() > 100
    assert "known materials are given from 500 GHz to 1.5 THz" in caplog.text
    low, high = result.windowed.freq_range
    assert low >= 0.5e12 and high <= 1.5e12
    assert np.all(np.isfinite(result.optimized.n[(result.windowed.frequency >= low)
                                                 & (result.windowed.frequency <= high)]))


def _prepared_with_offset(sample_time_offset):
    """The COC example up to the optimizer, the sample's time axis shifted."""
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    d = interpolate(cut_time(load(ref, sam, sample_time_offset=sample_time_offset)))
    d = analyze_echoes(d, n_min=1.3, n_max=8.0, max_echoes=5)
    d = calculate_fft(window(d, auto_detect=True, t_rolloff=5e-12))
    d.thickness = ThicknessResult(value=1.518e-3, method="provided by user")
    return get_initial_refractive_index(d)


@pytest.mark.parametrize("offset, words", [
    (None, None),
    (20e-12, "more than"),
    (-2.4e-12, "less than"),
], ids=["as measured", "time zero moved later", "time zero moved earlier"])
def test_a_delay_the_layers_cannot_explain_is_said(caplog, offset, words):
    """COC, 1.518 mm, n between 1.4 and 1.8: the sample's pulse may arrive 2.0 to 4.1 ps behind
    the reference's. A delay outside that is a moved time zero, or a layer not in the beam as
    the stack says (a cuvette not filled where the beam passes)."""
    import logging
    data = _prepared_with_offset(offset)
    with caplog.at_level(logging.WARNING, logger="phoeniks.extraction.optimization"):
        optimize_refractive_index(data, config=OptimizationConfig(n_bounds=(1.4, 1.8)))
    if words is None:
        assert "the layers allow" not in caplog.text
    else:
        assert words in caplog.text and "the layers allow" in caplog.text
        assert "time zero" in caplog.text


def test_a_time_offset_is_recorded_in_the_result_file(tmp_path):
    from phoeniks.io.result_header import check
    offset = 2 * 2.5e-3 / c  # a retroreflector moved by 2.5 mm
    data = optimize_refractive_index(_prepared_with_offset(offset))
    text = data._to_csv(tmp_path / "out.csv", material="COC").read_text(encoding="utf-8")
    assert check(text, known_only=True) == []
    assert (f"# sample_time_offset = {offset!r} s\n"
            "# sample_time_offset_source = user\n") in text
    assert "# reference_time_offset = 0.0 s\n# reference_time_offset_source = default\n" in text
