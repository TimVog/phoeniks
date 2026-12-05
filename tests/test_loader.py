import numpy as np
import pytest

from phoeniks.io.loader import load
from phoeniks.types import THzData


def test_load_with_valid_arrays():
    # Arrange - set up inputs
    reference_light_time = np.arange(0,10, 1)
    reference_signal = np.zeros(10)
    sample_light_time = np.arange(0,10, 1)
    sample_signal = np.zeros(10)
    # Act - call your function
    data = load(reference_light_time, reference_signal, sample_light_time, sample_signal)
    # Assert - check the result
    assert isinstance(data, THzData)


def test_load_empty_arrays_raises_valueerror():
    reference_light_time = np.zeros(0)
    reference_signal = np.zeros(0)
    sample_light_time = np.zeros(0)
    sample_signal = np.zeros(0)

    with pytest.raises(ValueError):
        load(reference_light_time, reference_signal, sample_light_time, sample_signal)



def test_a_backwards_scan_is_loaded_in_increasing_time(caplog):
    time = np.linspace(0, 10e-12, 50)
    signal = np.sin(time / 1e-12)
    with caplog.at_level("WARNING"):
        data = load(time, signal, time[::-1], signal[::-1])
    np.testing.assert_array_equal(data.raw.sam_time, time)
    np.testing.assert_array_equal(data.raw.sam_signal, signal)
    assert "sample_light_time decreases throughout" in caplog.text


def test_a_time_axis_that_changes_direction_or_holds_nan_is_refused():
    rising = np.linspace(0, 10e-12, 50)
    back_and_forth = np.r_[np.linspace(0, 10e-12, 25), np.linspace(9e-12, 1e-12, 25)]
    with pytest.raises(ValueError, match="sample_light_time changes direction at index 25"):
        load(rising, np.zeros(50), back_and_forth, np.zeros(50))
    gap = rising.copy()
    gap[10] = np.nan
    with pytest.raises(ValueError, match="sample_light_time holds nan at index 10"):
        load(rising, np.zeros(50), gap, np.zeros(50))
