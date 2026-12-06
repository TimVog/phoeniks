"""The gap of a cuvette from its empty measurement against air."""
import numpy as np
import pytest

from phoeniks.config import AmbientConfig, BandwidthConfig, ExtractionConfig, WindowConfig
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


def _config(window_echoes):
    """Without window echoes the window ends 9 ps after the main pulse, before the windows' own
    echoes (13 ps), as in a short measured trace. In vacuum, as the traces are computed."""
    end = 81.9e-12 - 1e-12 if window_echoes else 25e-12
    return ExtractionConfig(ambient=AmbientConfig("vacuum", 1.0),
                            window=WindowConfig(window_start=8e-12, window_end=end, t_rolloff=0.5e-12),
                            bandwidth=BandwidthConfig(freq_range=(0.2e12, 3.0e12)))


@pytest.mark.parametrize("gap, window_echoes", [(150e-6, False), (400e-6, False), (150e-6, True)],
                         ids=["150 um", "400 um", "150 um, window echoes in the trace"])
def test_the_gap_comes_from_the_magnitude_of_the_empty_cell(gap, window_echoes):
    """The gap's fringe in |H| sets it. The windows' n and k are fitted on the way. With the
    windows' own echoes in the trace, |H| rings in n as well, which a fit started anywhere
    in n_bounds ends in a side minimum of."""
    # Two echo levels where the trace holds the windows' echoes too, three otherwise: the model
    # grows fast with the paths, and two show the side minima as well
    echoes = 2 if window_echoes else 3
    air, empty = _empty_cell_against_air(gap, max_echoes=echoes)
    found = cuvette_gap(air, empty, front=D_WINDOW, back=D_WINDOW, gap_range=(0.5 * gap, 2.0 * gap),
                        config=_config(window_echoes), max_echoes=echoes)
    assert found.value == pytest.approx(gap, abs=2e-6)
    assert found.n_window == pytest.approx(1.95, abs=0.01)
    assert len(found.trials) >= 10
    # The gap as a layer takes it, with how it was found and from which two traces
    assert float(found.thickness) == found.value and found.thickness.sample is empty
    assert found.thickness.method == "gap fringe in |H| of the empty cuvette against vacuum"


def test_a_gap_on_the_edge_of_its_range_is_no_gap():
    """A minimum resting on the edge of the range searched found none: the 150 um gap just
    below a range from 160 um."""
    found = cuvette_gap(*_empty_cell_against_air(150e-6), front=D_WINDOW, back=D_WINDOW,
                        gap_range=(160e-6, 320e-6), config=_config(False))
    assert np.isnan(found.value)
    assert "edge" in found.reason and found.thickness is None
