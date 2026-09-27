import numpy as np
import pytest

from phoeniks.io.loader import load
from phoeniks.preprocessing.time_domain import cut_time
from phoeniks.types import THzData


def test_cut_time_with_valid_arrays():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    data = cut_time(data, start=1e-12, stop=14e-12)
    assert isinstance(data, THzData)
    assert data.cut.ref_time[0] >= 1e-12
    assert data.cut.ref_time[-1] <= 14e-12


def test_cut_time_time_start_before_data_clips():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    data = cut_time(data, start=-1e-12)  # No error
    assert data.cut.ref_time[0] >= 0  # Clipped to start

def test_cut_time_two_starts_valueerror():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    with pytest.raises(ValueError):
        data = cut_time(data, start=1e-12, start_ref=2e-12)

def test_cut_wrong_data_typeerror():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(0,15e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = {"reference_light_time": reference_light_time,
            "reference_signal": reference_signal,
            "sample_light_time": sample_light_time,
            "sample_signal": sample_signal}
    with pytest.raises(TypeError):
        data = cut_time(data, start=1e-12, stop=14e-12)

def test_cut_non_overlapping_traces():
    reference_light_time = np.linspace(0,15e-12, 1024)
    reference_signal = np.zeros(len(reference_light_time))
    sample_light_time = np.linspace(16e-12,31e-12, 1024)
    sample_signal = np.zeros(len(sample_light_time))
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    data = cut_time(data, start=5e-12)
    assert data.cut.ref_time[0] >= 5e-12  # Larger or equal to cut start value
    assert data.cut.sam_time[0] > 5e-12  # Clipped start_value, first time point is larger
    assert len(data.cut.ref_time) < len(reference_light_time) # Array was cut since start value is inside, thus shorter
    assert len(data.cut.sam_time) == len(sample_light_time) # Array was not cut, so must be equal in length
