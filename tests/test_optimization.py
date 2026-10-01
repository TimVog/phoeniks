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
