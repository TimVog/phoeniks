"""The public thickness wrapper: what it accepts, and what it does with the data."""

from pathlib import Path

import pytest

import phoeniks
from phoeniks.config import BandwidthConfig, ExtractionConfig, OptimizeConfig
from phoeniks.io.text import read
from phoeniks.thickness.extraction import extract_thickness

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _load():
    """The COC example, one file per measurement: (time, reference), (time, sample)."""
    return (read(EXAMPLE / "reference.csv").trace(),
            read(EXAMPLE / "sample.csv").trace())


def _prepared():
    """A THzData windowed and transformed, ready for a thickness question."""
    ref, sam = _load()
    cfg = ExtractionConfig(optimize=OptimizeConfig(n_bounds=(1.4, 1.8)),
                           bandwidth=BandwidthConfig(freq_min=0.2e12))
    data = phoeniks.load(ref, sam)
    data = phoeniks.cut_time(data)
    data = phoeniks.interpolate(data)
    data = phoeniks.analyze_echoes(data, n_min=cfg.echo.n_min, n_max=cfg.echo.n_max,
                                   max_echoes=cfg.echo.max_echoes)
    data = phoeniks.window(data, auto_detect=True)
    data = phoeniks.calculate_fft(data)
    if data.windowed.freq_range[0] < cfg.bandwidth.freq_min:
        data.windowed.freq_range = (cfg.bandwidth.freq_min, data.windowed.freq_range[1])
    return data


def test_manual_thickness_keeps_the_echo_analysis():
    """Supplying a thickness must keep every other field, including the echo analysis."""
    data = _prepared()
    assert data.echoes is not None and data.echoes.n_echoes > 0

    result = extract_thickness(data, manual_thickness=1.518e-3)

    assert result.thickness.value == pytest.approx(1.518e-3)
    assert result.thickness.method == "provided by user"
    assert result.echoes is data.echoes, "the echo analysis was dropped"
    assert result.windowed is data.windowed


def test_a_method_the_wrapper_does_not_run_says_where_to_go():
    data = _prepared()
    with pytest.raises(ValueError, match="refine_thickness"):
        extract_thickness(data, method="total_variation")


def test_quasi_space_finds_the_fixture_thickness():
    data = _prepared()
    result = extract_thickness(data, method="quasi_space")
    assert result.thickness.method == "quasi_space"
    assert result.thickness.value * 1e6 == pytest.approx(1518.6, abs=2.0)


def test_an_unknown_method_is_refused():
    with pytest.raises(ValueError, match="'method' must be"):
        extract_thickness(_prepared(), method="nonsense")


def test_manual_without_a_thickness_is_refused():
    with pytest.raises(ValueError, match="manual_thickness"):
        extract_thickness(_prepared(), method="manual")
