import numpy as np
import pytest
from scipy.interpolate import interp1d

from phoeniks.io.loader import load
from phoeniks.preprocessing.interpolating import interpolate
from phoeniks.preprocessing.time_domain import cut_time
from phoeniks.types import InterpolatedData, THzData


def test_interpolate_with_valid_arrays():
    reference_light_time = np.linspace(0,15e-12, 128)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 128)
    sample_signal = np.zeros(len(sample_light_time))
    data = load((reference_light_time, reference_signal), (sample_light_time, sample_signal))
    data = cut_time(data)
    data = interpolate(data)
    # data should be of type ThzData
    assert isinstance(data, THzData)
    # The sub-object data.interpolated should be of type InterpolatedData
    assert isinstance(data.interpolated, InterpolatedData)
    # Since the sampling rate is low enough and equidistant, it should not have changed
    assert np.isclose(np.diff(data.interpolated.time)[0], np.diff(data.cut.ref_time)[0])
    # Since the sampling rate is low enough and equidistant, the number of samples is the same
    assert len(data.interpolated.time) == len(data.cut.ref_time)

def test_interpolate_with_oversampled_arrays():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = load((reference_light_time, reference_signal), (sample_light_time, sample_signal))
    data = cut_time(data)
    # By default the measured step stays, as in extract() and the GUI without a noise start
    assert len(interpolate(data).interpolated.time) == len(data.cut.ref_time)
    data = interpolate(data, max_frequency=30e12)
    # Since the sampling rate was too high, it should be downsampled (larger delta time)
    assert np.diff(data.interpolated.time)[0] > np.diff(data.cut.ref_time)[0]
    # Since the sampling rate was too high, the downsampling reduced the number of samples
    assert len(data.interpolated.time) < len(data.cut.ref_time)

def test_interpolate_with_wrong_order_valueerror():
    reference_light_time = np.linspace(0,15e-12, 128)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 128)
    sample_signal = np.zeros(len(sample_light_time))
    data = load((reference_light_time, reference_signal), (sample_light_time, sample_signal))
    # We go from the processing step 'raw' to 'interpolated' and jump over 'cut'
    with pytest.raises(ValueError):
        data = interpolate(data)

def test_interpolate_with_nonequidistant_arrays():
    def gaussian(time, sigma, mu):
        """Simple gaussian function."""
        g = 1 / (sigma + np.sqrt(2 * np.pi))
        g *= np.exp(- 0.5 * (time - mu) ** 2 / sigma ** 2)
        return g
    sim_thz_time = np.linspace(0e-12, 15e-12, 2048 + 2)
    sim_thz_signal = -gaussian(sim_thz_time, 0.2e-12, 5e-12)
    # Take the second derivative of the gaussian function
    sim_thz_signal_diff = sim_thz_signal
    sim_thz_signal_diff = np.diff(sim_thz_signal, n=2)
    sim_thz_signal_diff /= np.max(sim_thz_signal_diff)
    time = sim_thz_time[:-2]

    f = interp1d(time / np.max(time), sim_thz_signal_diff)

    lab_time = np.linspace(np.pi, 2 * np.pi, 128)
    shaker = 0.5 + 0.5 * np.cos(lab_time)
    thz = f(shaker)

    reference_light_time = 15e-12 * shaker
    reference_signal = thz
    sample_light_time = 15e-12 * shaker
    sample_signal = thz
    data = load((reference_light_time, reference_signal), (sample_light_time, sample_signal))
    data = cut_time(data)
    # No resampling which can reduce resolution, we only want to test the conversion to equidistant grid
    data = interpolate(data, resample=False)
    # Assert that input data is non-equidistant
    assert np.std(np.diff(data.cut.ref_time)) > 0
    # Interpolation should have made time axis equidistant
    assert np.isclose(np.std(np.diff(data.interpolated.time)), 0)
    # A sweep to its turning points is far more uneven than jitter: the grid is as fine as all
    # but the finest 1 % of the steps, and the uneven steps are warned of
    assert np.diff(data.interpolated.time)[0] <= np.percentile(np.diff(data.cut.ref_time), 1) * (1 + 1e-9)
    assert any("time steps are uneven" in line for line in data.warnings)


def test_interpolate_keeps_a_step_that_differs_from_the_grid_step_by_rounding():
    """A time column a few parts in ten million finer than the step max_frequency asks for is
    that step. The traces are kept as measured, every point including the last."""
    dt = 1 / (2 * 15e12) * (1 - 3.4e-7)
    time = -200e-12 + dt * np.arange(21000)
    signal = np.sin(2 * np.pi * 1e12 * time)
    data = interpolate(cut_time(load((time, signal), (time, signal))), max_frequency=15e12)
    assert len(data.interpolated.time) == len(time)
    assert np.allclose(data.interpolated.time, time, rtol=0, atol=1e-3 * dt)
    assert np.allclose(data.interpolated.ref_time_signal, signal)


def test_each_trace_is_low_passed_for_its_own_step():
    """The same pulse recorded at 10 fs and at 40 fs, put on a 10 THz grid. Both are low-passed
    at 10 THz, each with a filter designed for its own step, so the two spectra agree below it.
    A filter designed for the finer step and applied to both cut the coarser one at 2.5 THz."""
    def pulse(dt):
        time = np.arange(-20e-12, 40e-12, dt)
        return time, -time / 0.1e-12 * np.exp(-0.5 * (time / 0.1e-12) ** 2)
    data = interpolate(cut_time(load(pulse(10e-15), pulse(40e-15))), max_frequency=10e12)
    t = data.interpolated.time
    freq = np.fft.rfftfreq(len(t), t[1] - t[0])
    ref = np.abs(np.fft.rfft(data.interpolated.ref_time_signal))
    sam = np.abs(np.fft.rfft(data.interpolated.sam_time_signal))
    for f in (0.5e12, 1.5e12, 2.5e12, 3.0e12):
        i = np.argmin(np.abs(freq - f))
        assert sam[i] / ref[i] == pytest.approx(1.0, abs=0.02), f


def test_one_glitch_in_the_time_axis_does_not_blow_up_the_grid():
    """One point 0.01 fs after its neighbour, as from a stage hiccup, used to put the grid on
    0.01 fs, millions of points. The grid stays on the measured step, the steps are warned of,
    and the default noise start stays halfway up to what the measured step resolves."""
    from phoeniks.preprocessing.freq_data import default_noise_start
    t = np.arange(4000) * 33.3e-15
    x = np.exp(-((t - 30e-12) / 0.5e-12) ** 2)
    t_glitch = np.insert(t, 2001, t[2000] + 1e-17)
    x_glitch = np.insert(x, 2001, x[2000])
    data = interpolate(cut_time(load((t_glitch, x_glitch), (t, x))))
    assert np.diff(data.interpolated.time)[0] == pytest.approx(33.3e-15, rel=1e-6)
    assert any("time steps are uneven" in line for line in data.warnings)
    assert default_noise_start(data) == pytest.approx(1 / (4 * 33.3e-15), rel=1e-6)


def test_a_sine_sweep_takes_its_default_noise_start_from_the_typical_step():
    """A delay line moving as a sine, sampled evenly in lab time to 95 % of its amplitude:
    steps from about 0.4 to 1.3 times the typical one, below the warning. The grid follows the
    smallest step, the default noise start what the typical step resolves."""
    from phoeniks.preprocessing.freq_data import default_noise_start
    theta = np.arcsin(0.95)
    t = 75e-12 * (1 + np.sin(np.linspace(-theta, theta, 4500)) / 0.95)
    x = np.exp(-((t - 75e-12) / 0.5e-12) ** 2)
    data = interpolate(cut_time(load((t, x), (t, x))))
    steps = np.diff(t)
    assert np.diff(data.interpolated.time)[0] == pytest.approx(np.min(steps), rel=1e-6)
    assert not any("uneven" in line for line in data.warnings)
    assert default_noise_start(data) == pytest.approx(1 / (4 * np.median(steps)), rel=1e-6)
