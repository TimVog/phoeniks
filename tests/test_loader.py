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

