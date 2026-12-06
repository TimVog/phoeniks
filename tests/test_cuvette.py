"""The gap of a cuvette from its empty measurement against air."""
import numpy as np
import pytest

from phoeniks import calculate_fft, cut_time, interpolate, load, window
from phoeniks.extraction.path_builder import PathBuilder, PathBuilderConfig
from phoeniks.thickness.cuvette import cuvette_gap
from phoeniks.types import Layer, LayerStack

D_WINDOW = 1e-3


def _empty_cell_against_air(gap, n_window=1.95, k_slope=0.004, max_echoes=3):
    """Air and an empty cuvette computed from it: two 1 mm windows, k rising with frequency."""
    dt, size = 20e-15, 4096
    t = np.arange(size) * dt
    t0, tau = 10e-12, 0.25e-12
    air = -(t - t0) / tau * np.exp(-((t - t0) / tau) ** 2)
    f = np.fft.rfftfreq(size, dt)
    grid = np.linspace(0.05e12, 6e12, 400)
    glass = np.column_stack([grid, np.full_like(grid, n_window), k_slope * grid / 1e12])
    cuvette = LayerStack([Layer("glass", D_WINDOW, glass), Layer("gap", gap, np.array([[1.0, 0.0]])),
                       Layer("glass", D_WINDOW, glass)], n_ambient=1.0)
    h = PathBuilder(cuvette, PathBuilderConfig(max_echoes=max_echoes, amplitude_cutoff=1e-6)).build_transfer_function()
    omega = 2 * np.pi * f
    inside = (f >= grid[0]) & (f <= grid[-1])
    spectrum = np.zeros_like(omega, dtype=complex)
    spectrum[inside] = np.fft.rfft(air)[inside] * h(omega[inside], 1.0, 0.0)
    return (t, air), (t, np.fft.irfft(spectrum, size))


def _prepared(gap, window_echoes, max_echoes=3):
    """Through the pipeline. Without window echoes the window ends 9 ps after the main pulse,
    before the windows' own echoes (13 ps), as in a short measured trace."""
    air, empty = _empty_cell_against_air(gap, max_echoes=max_echoes)
    data = interpolate(cut_time(load(air, empty)))
    t = data.interpolated.time
    end = t[-1] - 1e-12 if window_echoes else 25e-12
    data = calculate_fft(window(data, auto_detect=False, window_start=t[0] + 8e-12,
                                window_end=end, t_rolloff=0.5e-12))
    data.windowed.freq_range = (0.2e12, 3.0e12)
    return data


@pytest.mark.parametrize("gap, window_echoes", [(150e-6, False), (400e-6, False), (150e-6, True)],
                         ids=["150 um", "400 um", "150 um, window echoes in the trace"])
def test_the_gap_comes_from_the_magnitude_of_the_empty_cell(gap, window_echoes):
    """The gap's fringe in |H| sets it. The windows' n and k are fitted on the way. With the
    windows' own echoes in the trace, |H| rings in n as well, which a fit started anywhere
    in n_bounds ends in a side minimum of."""
    # Two echo levels where the trace holds the windows' echoes too, three otherwise: the model
    # grows fast with the paths, and two show the side minima as well
    echoes = 2 if window_echoes else 3
    found = cuvette_gap(_prepared(gap, window_echoes, echoes), front=D_WINDOW, back=D_WINDOW,
                     gap_range=(0.5 * gap, 2.0 * gap), n_ambient=1.0, max_echoes=echoes)
    assert found.value == pytest.approx(gap, abs=2e-6)
    assert found.n_window == pytest.approx(1.95, abs=0.01)
    assert len(found.trials) >= 10


def test_a_gap_on_the_edge_of_its_range_is_no_gap():
    """A minimum resting on the edge of the range searched found none: the 150 um gap just
    below a range from 160 um."""
    found = cuvette_gap(_prepared(150e-6, False), front=D_WINDOW, back=D_WINDOW,
                     gap_range=(160e-6, 320e-6), n_ambient=1.0)
    assert np.isnan(found.value)
    assert "edge" in found.reason
