import numpy as np
import pytest

from phoeniks.utils.signal import measure_pulse_width


@pytest.mark.parametrize("dt", [10e-15, 33.3e-15, 50e-15, 83e-15])
def test_the_pulse_width_does_not_depend_on_the_grid(dt):
    """A Gaussian envelope with 1 ps FWHM. The autocorrelation of its square has the same FWHM.
    Measured to whole time steps it came out up to 2 * dt too wide."""
    time = np.arange(-50e-12, 50e-12, dt)
    sigma = 1e-12 / (2 * np.sqrt(2 * np.log(2)))
    signal = np.exp(-time**2 / (2 * sigma**2)) * np.cos(2 * np.pi * 1e12 * time)
    assert measure_pulse_width(time, signal) == pytest.approx(1e-12, rel=2e-3)
