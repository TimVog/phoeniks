from pathlib import Path

import numpy as np
import pytest

from phoeniks import analyze_echoes, cut_time, interpolate, load
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


def _interpolated():
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    return interpolate(cut_time(load(ref, sam)))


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


@pytest.mark.parametrize("name", ["coc", "peek"])
@pytest.mark.parametrize("scale", [1e-9, 1e-6, 1e-3, 1e3])
def test_the_echo_analysis_does_not_depend_on_the_amplitude_unit(name, scale):
    """The same traces in nV, uV, mV or kV: the same echoes, the same n, d and window, and the
    echo amplitudes in the unit given."""
    folder = EXAMPLE.parent / name
    (t_ref, ref), (t_sam, sam) = (read(folder / "reference.csv").trace(),
                                  read(folder / "sample.csv").trace())
    base = analyze_echoes(interpolate(cut_time(load((t_ref, ref), (t_sam, sam))))).echoes
    scaled = analyze_echoes(interpolate(cut_time(load((t_ref, ref * scale),
                                                      (t_sam, sam * scale))))).echoes
    assert scaled.n_echoes == base.n_echoes
    assert scaled.n == pytest.approx(base.n, rel=1e-4)
    assert scaled.d == pytest.approx(base.d, rel=1e-4)
    assert scaled.echo_times == pytest.approx(base.echo_times, abs=1e-15)
    assert scaled.window_end_suggestion == pytest.approx(base.window_end_suggestion, abs=1e-15)
    assert scaled.echo_amplitudes == pytest.approx(base.echo_amplitudes * scale, rel=1e-4)


@pytest.mark.parametrize("end", [72.9e-12, 80e-12])
def test_a_window_reaching_past_the_trace_keeps_its_flat_part(end, caplog):
    """COC's trace ends at 74.9 ps. With a 5 ps roll-off a flat part asked up to 72.9 ps used
    to end at 70.2 ps, built on the samples that were left. Now it is built at full length and
    cut at the end of the trace, with a warning."""
    from phoeniks import window
    data = analyze_echoes(_interpolated())
    with caplog.at_level("WARNING"):
        windowed = window(data, auto_detect=False, window_start=-23.26e-12, window_end=end,
                          t_rolloff=5e-12).windowed
    time, raw = data.interpolated.time, data.interpolated.sam_time_signal
    flat = (time >= -23.26e-12) & (time <= min(end, time[-1])) & (raw != 0)
    assert windowed.sam_time_signal[flat] == pytest.approx(raw[flat])
    assert "past the end of the trace" in caplog.text


def test_the_first_echo_follows_the_main_pulse_by_the_round_trip():
    """A slab of index n and thickness d delays the main pulse by (n - n_ambient) d / c, and
    its first echo takes the round trip 2 n d / c on top of the main pulse's own path."""
    from scipy.constants import c

    from phoeniks.preprocessing.echo_analysis import first_echo_delay
    from phoeniks.types import N_AIR

    n, d = 1.53, 1.5e-3
    for n_ambient in (N_AIR, 1.0):
        delay = (n - n_ambient) * d / c
        assert first_echo_delay(delay, n, n_ambient) == pytest.approx(2 * n * d / c, rel=1e-12)
