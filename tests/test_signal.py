import numpy as np
import pytest

from phoeniks.utils.signal import find_time_delay, measure_pulse_width


@pytest.mark.parametrize("dt", [10e-15, 33.3e-15, 50e-15, 83e-15])
def test_the_pulse_width_does_not_depend_on_the_grid(dt):
    """A Gaussian envelope with 1 ps FWHM. The autocorrelation of its square has the same FWHM.
    Measured to whole time steps it came out up to 2 * dt too wide."""
    time = np.arange(-50e-12, 50e-12, dt)
    sigma = 1e-12 / (2 * np.sqrt(2 * np.log(2)))
    signal = np.exp(-time**2 / (2 * sigma**2)) * np.cos(2 * np.pi * 1e12 * time)
    assert measure_pulse_width(time, signal) == pytest.approx(1e-12, rel=2e-3)


@pytest.mark.parametrize("f0", [1.0e12, 0.3e12, 0.2e12])
@pytest.mark.parametrize("phase", [0.0, np.pi / 2])
def test_the_delay_is_the_group_delay_for_slow_pulses(f0, phase):
    """A sample pulse delayed by 20 ps whose carrier slipped by phase, as dispersion does. The
    strongest field lobe then sits up to a quarter carrier period from the envelope peak. With
    the search placed from the field lobes and 0.5 ps wide, the 0.3 THz pulse came out 505 fs
    and the 0.2 THz pulse 1226 fs early."""
    time = np.arange(-40e-12, 120e-12, 50e-15)
    width = 0.6 / f0

    def pulse(delay, phi):
        return np.exp(-((time - delay) / width) ** 2) * np.cos(2 * np.pi * f0 * (time - delay) + phi)

    delta_time, _, _ = find_time_delay(time, pulse(0.0, 0.0), 0.7 * pulse(20e-12, phase))
    assert delta_time == pytest.approx(20e-12, abs=1e-15)
