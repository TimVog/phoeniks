import numpy as np
import pytest
from matplotlib.ticker import EngFormatter
from scipy.interpolate import interp1d

from phoeniks.preprocessing.interpolating import interpolate
from phoeniks.preprocessing.time_domain import cut_time
from phoeniks.io.loader import load
from phoeniks.types import THzData, InterpolatedData

def test_interpolate_with_valid_arrays():
    reference_light_time = np.linspace(0,15e-12, 128)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 128)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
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
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    data = cut_time(data)
    data = interpolate(data)
    # Since the sampling rate was too high, it should be downsampled (larger delta time)
    assert np.diff(data.interpolated.time)[0] > np.diff(data.cut.ref_time)[0]
    # Since the sampling rate was too high, the downsampling reduced the number of samples
    assert len(data.interpolated.time) < len(data.cut.ref_time)

def test_interpolate_with_wrong_order_valueerror():
    reference_light_time = np.linspace(0,15e-12, 128)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 128)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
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
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    data = cut_time(data)
    # No resampling which can reduce resolution, we only want to test the conversion to equidistant grid
    data = interpolate(data, resample=False)
    # Assert that input data is non-equidistant
    assert np.std(np.diff(data.cut.ref_time)) > 0
    # Interpolation should have made time axis equidistant
    assert np.isclose(np.std(np.diff(data.interpolated.time)), 0)
    # Interpolated grid should be at least as fine as the finest original sampling
    assert np.diff(data.interpolated.time)[0] <= np.min(np.diff(data.cut.ref_time))
