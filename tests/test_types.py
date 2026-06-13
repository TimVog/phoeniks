from phoeniks.types import THzData, TimeDomainData, InterpolatedData, OptimizedResult, ThicknessResult
from phoeniks.config import ExtractionConfig, OptimizeConfig

import pytest
import numpy as np
import csv
from pathlib import Path


def _make_full():
    """Helper function to fully-populated THzData (hand-built, no pipeline).
    A NaN in the optimized arrays exercises the out-of-band path."""
    time = np.linspace(0,15e-12, 8)
    signal = np.zeros_like(time)
    frequency = np.array([0.5e12, 1.0e12, 1.5e12])
    n = np.array([1.527, 1.528, np.nan])
    k = np.array([0.01, 0.02, np.nan])
    alpha = np.array([0.30, 0.45, np.nan])
    data = THzData(
          raw=TimeDomainData(time, signal, time, signal),
          windowed=InterpolatedData(time=time, ref_time_signal=signal, sam_time_signal=signal,
                                    frequency=frequency, freq_range=(0.5e12, 1.0e12)),
          optimized=OptimizedResult(n=n, k=k, alpha=alpha, n_echoes=0,
                                    error_function="duvillaret", optimization_algorithm="TNC"),
          thickness=ThicknessResult(value=1.0058e-3, method="provided"),
          config=ExtractionConfig(optimize=OptimizeConfig(n_bounds=(1.4, 1.7))),
      )
    return data

def test_accessors_return_values():
    data = _make_full()
    np.testing.assert_array_equal(data.n, np.array([1.527, 1.528, np.nan]))
    np.testing.assert_array_equal(data.k, np.array([0.01, 0.02, np.nan]))
    np.testing.assert_array_equal(data.alpha, np.array([0.30, 0.45, np.nan]))
    np.testing.assert_array_equal(data.frequency, np.array([0.5e12, 1.0e12, 1.5e12]))
    np.testing.assert_array_equal(data.freq_thz, [0.5, 1.0, 1.5])
    assert data.bandwidth_thz == 1.0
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
    with pytest.raises(AttributeError):
        data.n
    with pytest.raises(AttributeError):
        data.k
    with pytest.raises(AttributeError):
        data.alpha
    with pytest.raises(AttributeError):
        data.frequency
    with pytest.raises(AttributeError):
        data.freq_thz
    with pytest.raises(AttributeError):
        data.bandwidth_thz
    with pytest.raises(AttributeError):
        data.thickness_m

def test_bandwidth_thz_zero_when_no_freq_range():
    data = _make_full()
    data.windowed.freq_range = None
    assert data.bandwidth_thz == 0.0

def test_to_csv_roundtrip(tmp_path):
    data = _make_full()
    p = data.to_csv(tmp_path / "out.csv", header_extra={"sample_id": 80})
    assert isinstance(p, Path)

    text = p.read_text()
    assert "# engine=" in text
    assert "# sample_id=80" in text
    assert "n_bounds=(1.4, 1.7)" in text  # fixture-controlled → pin exactly
    assert "frequency_THz,refractive_index,extinction_coefficient,absorption_cm-1" in text
    assert "nan" in text

    rows = [r for r in csv.reader(text.splitlines()) if r and not r[0].startswith("#")]
    header, *data_rows = rows
    # Assert refractive index in the first row
    assert float(data_rows[0][1]) == 1.527


def test_to_csv_omits_config_line_when_none(tmp_path):
    data = _make_full()
    data.config = None
    p = data.to_csv(tmp_path / "out.csv", header_extra={"sample_id": 80})
    assert isinstance(p, Path)

    text = p.read_text()
    assert "# engine=" in text
    assert "# error_function=" not in text
    assert "# thickness_m=" in text
    assert "frequency_THz,refractive_index,extinction_coefficient,absorption_cm-1" in text
    assert "nan" in text
