from pathlib import Path

import numpy as np
import pytest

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

EXAMPLE = Path(__file__).parents[1] / "webapp" / "sample_data" / "coc"


def _prepared():
    """The COC example up to the optimizer, at the caliper thickness."""
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    d = interpolate(cut_time(load(*ref, *sam)))
    d = analyze_echoes(d, n_min=1.3, n_max=8.0, max_echoes=5)
    d = calculate_fft(window(d, auto_detect=True, t_rolloff=5e-12))
    d.windowed.freq_range = (0.2e12, d.windowed.freq_range[1])
    d.thickness = ThicknessResult(value=1.518e-3, method="provided by user")
    return get_initial_refractive_index(d)


def test_on_frequency_reports_every_frequency_with_its_result():
    """Called once per frequency, counting up to the total, with the n and k that end up in
    the result at that frequency. The sweep runs from the peak of |H| up, then down."""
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

    # Up from the peak first, then down from below it
    turn = int(np.argmin(np.diff(freq))) + 1
    assert np.all(np.diff(freq[:turn]) > 0)
    assert np.all(np.diff(freq[turn:]) < 0)
    assert freq[turn] < freq[0]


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
            _prepared(), config=OptimizationConfig(n_bounds=(1.4, 1.8), k_bounds=(-0.05, 1.0)),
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
    line says how many, rather than one per frequency."""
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
