import csv
import re
from pathlib import Path

import numpy as np
import pytest

from phoeniks.config import ExtractionConfig, OptimizeConfig
from phoeniks.types import (
    InterpolatedData,
    OptimizedResult,
    ThicknessResult,
    THzData,
    TimeDomainData,
)


def _make_full():
    """Helper function to fully-populated THzData (hand-built, no pipeline).
    A NaN in the optimized arrays exercises the out-of-band path."""
    time = np.linspace(0,15e-12, 8)
    signal = np.zeros_like(time)
    frequency = np.array([0.5e12, 1.0e12, 1.5e12])   # 1.5e12 is OUT of the band below
    n = np.array([1.527, np.nan, 1.528])             # NaN at 1.0e12 = IN-band (optimizer-fail case)
    k = np.array([0.01, np.nan, 0.02])
    alpha = np.array([0.30, np.nan, 0.45])
    data = THzData(
          raw=TimeDomainData(time, signal, time, signal),
          windowed=InterpolatedData(time=time, ref_time_signal=signal, sam_time_signal=signal,
                                    frequency=frequency, freq_range=(0.5e12, 1.0e12)),
          optimized=OptimizedResult(n=n, k=k, alpha=alpha, n_echoes=0,
                                    error_function="duvillaret", optimization_algorithm="TNC"),
          thickness=ThicknessResult(value=1.0058e-3, method="provided by user"),
          config=ExtractionConfig(optimize=OptimizeConfig(n_bounds=(1.4, 1.7))),
      )
    return data

def test_accessors_return_values():
    data = _make_full()
    np.testing.assert_array_equal(data.n, np.array([1.527, np.nan, 1.528]))
    np.testing.assert_array_equal(data.k, np.array([0.01, np.nan, 0.02]))
    np.testing.assert_array_equal(data.alpha, np.array([0.30, np.nan, 0.45]))
    np.testing.assert_array_equal(data.frequency, np.array([0.5e12, 1.0e12, 1.5e12]))
    np.testing.assert_array_equal(data.freq_thz, [0.5, 1.0, 1.5])
    assert data.freq_range == (0.5e12, 1.0e12)
    assert data.thickness_m == 1.0058e-3


def test_accessors_raise_when_empty():
    data = _make_full()
    data.cut = None
    data.interpolated = None
    data.echoes = None
    data.windowed = None
    data.thickness = None
    data.initial = None
    data.optimized = None
    data.config = None
    for name in ("n", "k", "alpha", "frequency", "freq_thz", "freq_range", "thickness_m"):
        with pytest.raises(AttributeError):
            getattr(data, name)

def test_freq_range_none_when_not_ffted():
    # windowed present but FFT not run -> freq_range is the real None, not an error
    data = _make_full()
    data.windowed.freq_range = None
    assert data.freq_range is None

def test_to_csv_roundtrip(tmp_path):
    data = _make_full()
    p = data._to_csv(tmp_path / "out.csv", header_extra={"max_echoes": 3})
    assert isinstance(p, Path)

    text = p.read_text(encoding="utf-8")
    assert "# engine = phoeniks" in text
    assert re.search(r"^# created = \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", text, re.MULTILINE)
    assert "# max_echoes = 3" in text
    assert "# n_bounds = 1.4 to 1.7\n" in text  # fixture-controlled -> pin exactly
    assert "# columns = frequency (THz), n, alpha (1/cm)\n" in text
    assert "# alpha = power absorption coefficient, alpha = 4 * pi * f * k / c\n" in text
    assert "\r" not in text
    assert "nan" in text

    data_rows = [r for r in csv.reader(text.splitlines()) if r and not r[0].startswith("#")]
    # Trim-to-band: only the 2 in-band rows (0.5, 1.0 THz) are written; 1.5 THz is dropped
    assert len(data_rows) == 2
    assert float(data_rows[0][1]) == 1.527             # in-band value survives
    assert data_rows[-1][1] == "nan"                   # in-band NaN survives the trim
    assert max(float(r[0]) for r in data_rows) <= 1.0  # nothing above the band's upper edge


def test_to_csv_reads_back_with_the_text_reader(tmp_path):
    from phoeniks.io.text import read
    data = _make_full()
    tf = read(data._to_csv(tmp_path / "out.csv", header_extra={"sample_file": "raw/probe_ä.csv",
                                                               "sample_sha256": "03b00a424dcd3920ea5d27ba915ffcdb7173dce5d7a0cc676ef8ab168da32a4f"}))
    assert [(c.name, c.unit) for c in tf.columns] == [
        ("frequency", "THz"), ("n", None), ("alpha", "1/cm")]
    np.testing.assert_array_equal(tf.columns[1].values, [1.527, np.nan])
    assert tf.header["sample_file"] == "raw/probe_ä.csv"


def test_to_csv_without_a_config_writes_what_the_result_recorded(tmp_path):
    """A script that calls optimize_refractive_index directly leaves the data without a config.
    The result itself says how it was computed, so the file says it too."""
    data = _make_full()
    data.config = None
    p = data._to_csv(tmp_path / "out.csv")
    assert isinstance(p, Path)

    text = p.read_text(encoding="utf-8")
    assert "# engine = " in text
    assert "# error_function = duvillaret\n# optimizer = TNC\n" in text
    assert "# band = 0.5 to 1.0 THz\n" in text
    assert "n_bounds" not in text  # a hand-built result without bounds, and no config
    assert "# sample_layer1_thickness = " in text
    assert "# columns = " in text
    assert "nan" in text


def _make_dense():
    """A 100 ps trace with a spectrum computed every 0.5 GHz: the trace resolves 10 GHz, so
    the adapted grid keeps 1 in 20 computed frequencies."""
    data = _make_full()
    time = np.linspace(0, 100e-12, 11)
    frequency = np.arange(0, 2001) * 0.5e9
    values = np.arange(frequency.size, dtype=float)
    data.windowed = InterpolatedData(time=time, ref_time_signal=np.zeros_like(time),
                                     sam_time_signal=np.zeros_like(time), frequency=frequency,
                                     freq_range=(0.2e12, 0.8e12))
    data.optimized = OptimizedResult(n=1 + values, k=2 + values, alpha=3 + values, n_echoes=0,
                                     error_function="duvillaret", optimization_algorithm="TNC")
    return data


def _rows(path):
    return [r for r in csv.reader(path.read_text(encoding="utf-8").splitlines()) if r and not r[0].startswith("#")]


def test_adapted_grid_spans_the_trace_resolution():
    step, spacing = _make_dense().adapted_grid
    assert step == 20
    assert spacing == pytest.approx(10e9)


def test_to_csv_writes_every_step_th_computed_frequency_as_computed(tmp_path):
    data = _make_dense()
    path = data._to_csv(tmp_path / "out.csv")
    rows = _rows(path)
    band = np.flatnonzero((data.frequency >= 0.2e12) & (data.frequency <= 0.8e12))
    assert [float(r[0]) for r in rows] == list(data.freq_thz[band[::20]])
    assert [float(r[1]) for r in rows] == list(data.n[band[::20]])
    assert [float(r[2]) for r in rows] == list(data.alpha[band[::20]])
    text = path.read_text(encoding="utf-8")
    assert "# frequency_grid = adapted\n# frequency_grid_spacing = 10.0 GHz\n" \
           "# frequency_grid_step = 20\n" in text


def test_to_csv_full_grid_writes_every_computed_frequency(tmp_path):
    data = _make_dense()
    path = data._to_csv(tmp_path / "out.csv", full_grid=True)
    band = (data.frequency >= 0.2e12) & (data.frequency <= 0.8e12)
    assert len(_rows(path)) == band.sum()
    assert "# frequency_grid = full\n# frequency_grid_spacing = 0.5 GHz\n" \
           "# frequency_grid_step = 1\n" in path.read_text(encoding="utf-8")


def test_to_csv_columns_choose_alpha_and_k_in_a_fixed_order(tmp_path):
    data = _make_dense()
    text = data._to_csv(tmp_path / "out.csv", columns=("k", "alpha")).read_text(encoding="utf-8")
    assert "# columns = frequency (THz), n, alpha (1/cm), k\n" in text
    text = data._to_csv(tmp_path / "out.csv", columns=()).read_text(encoding="utf-8")
    assert "# columns = frequency (THz), n\n" in text
    assert "# alpha = " not in text
    assert all(len(r) == 2 for r in _rows(tmp_path / "out.csv"))
    with pytest.raises(ValueError, match="unknown column"):
        data._to_csv(tmp_path / "out.csv", columns=("epsilon",))


def test_an_echo_counts_inside_the_window_up_to_the_middle_of_its_roll_off():
    from types import SimpleNamespace

    from phoeniks.preprocessing.windowing import echoes_in_window
    from phoeniks.types import AppliedWindow
    window = AppliedWindow(start=-20e-12, end=10e-12, t_rolloff=5e-12)
    assert window.echo_limit == pytest.approx(12.5e-12)

    def data(echo_times, n_echoes, applied=window):
        return SimpleNamespace(
            echoes=SimpleNamespace(echo_times=np.array(echo_times), n_echoes=n_echoes),
            windowed=SimpleNamespace(applied_window=applied))
    assert echoes_in_window(data([5e-12, 12e-12, 13e-12], 3)) == 2
    # A thin sample's echoes are not resolved one by one: the count assumed for it stays
    assert echoes_in_window(data([], 5)) == 5
    # Windowed data that does not record its window keeps the analysis' count
    assert echoes_in_window(data([5e-12, 30e-12], 2, applied=None)) == 2


def test_to_csv_says_which_max_frequency_the_traces_were_interpolated_with(tmp_path):
    """It sets the time grid, so it changes the numbers: a file written from a script says it."""
    from phoeniks import cut_time, extract, interpolate, load
    from phoeniks.io.text import read
    folder = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"
    ref, sam = (read(folder / name).trace() for name in ("reference.csv", "sample.csv"))
    data = interpolate(cut_time(load(ref, sam)), max_frequency=12e12)
    assert data.interpolated.max_frequency == 12e12
    assert interpolate(cut_time(load(ref, sam)), resample=False).interpolated.max_frequency is None
    assert interpolate(cut_time(load(ref, sam)), max_frequency=None).interpolated.max_frequency is None
    # extract() keeps the measured step unless a noise start lowers the grid, as the GUI
    text = extract(ref, sam, thickness=1.5177e-3)._to_csv(tmp_path / "out.csv", material="COC"
                                                         ).read_text(encoding="utf-8")
    assert "# max_frequency = none\n" in text
