from pathlib import Path

import numpy as np
import pytest

from phoeniks import analyze_echoes, cut_time, interpolate, load
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "webapp" / "sample_data" / "coc"


def _interpolated():
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    return interpolate(cut_time(load(*ref, *sam)))


def _extent(data):
    time, debug = data.interpolated.time, data.echoes.debug
    return time[debug.sam_right_idx] - time[debug.sam_left_idx]


def test_the_main_pulse_extent_is_the_peak_plus_minus_half_width_pulse_widths():
    data = analyze_echoes(_interpolated(), main_pulse_half_width=3.0)
    width = data.echoes.debug.pulse_width
    dt = data.interpolated.time[1] - data.interpolated.time[0]
    assert _extent(data) == pytest.approx(6.0 * width, abs=2 * dt)
    assert np.isclose(_extent(analyze_echoes(_interpolated())), 4.0 * width, atol=2 * dt)


@pytest.mark.parametrize("half_width", [0.0, -1.0])
def test_a_main_pulse_half_width_that_is_not_positive_is_refused(half_width):
    with pytest.raises(ValueError, match="main_pulse_half_width"):
        analyze_echoes(_interpolated(), main_pulse_half_width=half_width)
