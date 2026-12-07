import numpy as np
import pytest

from phoeniks.io.loader import load
from phoeniks.types import THzData


def test_load_with_valid_arrays():
    # Arrange - set up inputs
    # A time axis in seconds, ten steps of 1 ps
    reference_light_time = np.arange(0, 10, 1) * 1e-12
    reference_signal = np.zeros(10)
    sample_light_time = np.arange(0, 10, 1) * 1e-12
    sample_signal = np.zeros(10)
    # Act - call your function
    data = load((reference_light_time, reference_signal), (sample_light_time, sample_signal))
    # Assert - check the result
    assert isinstance(data, THzData)


def test_load_empty_arrays_raises_valueerror():
    reference_light_time = np.zeros(0)
    reference_signal = np.zeros(0)
    sample_light_time = np.zeros(0)
    sample_signal = np.zeros(0)

    with pytest.raises(ValueError):
        load((reference_light_time, reference_signal), (sample_light_time, sample_signal))



def test_a_backwards_scan_is_loaded_in_increasing_time(caplog):
    time = np.linspace(0, 10e-12, 50)
    signal = np.sin(time / 1e-12)
    with caplog.at_level("WARNING"):
        data = load((time, signal), (time[::-1], signal[::-1]))
    np.testing.assert_array_equal(data.raw.sam_time, time)
    np.testing.assert_array_equal(data.raw.sam_signal, signal)
    assert "sample_light_time decreases throughout" in caplog.text


def test_a_time_axis_that_changes_direction_or_holds_nan_is_refused():
    rising = np.linspace(0, 10e-12, 50)
    back_and_forth = np.r_[np.linspace(0, 10e-12, 25), np.linspace(9e-12, 1e-12, 25)]
    with pytest.raises(ValueError, match="sample_light_time changes direction at index 25"):
        load((rising, np.zeros(50)), (back_and_forth, np.zeros(50)))
    gap = rising.copy()
    gap[10] = np.nan
    with pytest.raises(ValueError, match="sample_light_time holds nan at index 10"):
        load((rising, np.zeros(50)), (gap, np.zeros(50)))


def test_a_trace_read_from_a_file_carries_its_origin_into_the_data():
    """What a saved result needs about an input comes with the trace: the bytes and how they were
    read. Nobody has to name the file again, so nobody can name another one."""
    import hashlib
    from pathlib import Path

    from phoeniks.io.text import read
    path = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc" / "sample.csv"
    trace = read(path).trace()
    t, s = trace  # still unpacks as a pair
    origin = trace.origin
    assert origin.file == "sample.csv" and origin.data == path.read_bytes()
    assert origin.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (origin.time_column, origin.amplitude_column, origin.time_unit,
            origin.time_unit_source) == (1, 2, "s", "file")
    data = load(trace, (t, s))
    assert data.raw.ref_given.origin is origin and data.raw.sam_given.origin is None


def test_the_traces_are_kept_as_given():
    """Before the time offset and before a backwards scan is turned around: what arrived."""
    time = np.linspace(0, 20e-12, 200)
    signal = np.sin(time / 1e-12)
    data = load((time, signal), (time[::-1], signal[::-1]), sample_time_offset=3e-12)
    np.testing.assert_array_equal(data.raw.sam_given[0], time[::-1])
    np.testing.assert_array_equal(data.raw.sam_time, time + 3e-12)


def test_a_trace_pickles_with_its_origin():
    """The GUI hands traces to worker processes."""
    import pickle

    from phoeniks.io.text import loads
    trace = loads("# columns = time (ps), amplitude\n0,1\n1,2\n").trace()
    again = pickle.loads(pickle.dumps(trace))
    assert again.origin == trace.origin and list(again[1]) == [1.0, 2.0]


@pytest.mark.parametrize("unit, scale", [("ps", 1e12), ("fs", 1e15), ("a delay in mm", 1.5e11)])
def test_a_time_axis_not_in_seconds_is_refused(unit, scale):
    """Times given in ps, fs or a delay in mm span far more than any THz trace, so they are
    refused with what to do, rather than computed into nonsense."""
    time = np.linspace(-75e-12, 75e-12, 500)
    signal = np.exp(-(time / 1e-12) ** 2)
    with pytest.raises(ValueError, match="in seconds"):
        load((time * scale, signal), (time, signal))
