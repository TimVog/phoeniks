from pathlib import Path

import numpy as np
import pytest

from phoeniks import analyze_echoes, calculate_fft, cut_time, interpolate, load, window
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


@pytest.fixture(scope="module")
def windowed():
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    return window(analyze_echoes(interpolate(cut_time(load(ref, sam)))))


def test_the_noise_band_defaults_to_the_upper_half(windowed):
    """The example is sampled every 33.3 fs, so its spectrum ends at 15 THz."""
    default = calculate_fft(windowed)
    assert default.windowed.frequency[-1] == pytest.approx(15e12, rel=1e-3)
    half = calculate_fft(windowed, noise_start=default.windowed.frequency[-1] / 2)
    assert half.windowed.freq_range == default.windowed.freq_range


def test_the_noise_band_starts_where_asked(windowed):
    """The example's signal ends near 5 THz, so a noise band from 6 THz on finds a band as well.
    One reaching into the signal finds a higher noise floor and a narrower band."""
    low, high = calculate_fft(windowed, noise_start=6e12).windowed.freq_range
    assert 0 <= low < high < 6e12
    narrow_low, narrow_high = calculate_fft(windowed, noise_start=2e12).windowed.freq_range
    assert narrow_high - narrow_low < high - low


@pytest.mark.parametrize("noise_start", [0.0, 15e12, 20e12])
def test_a_noise_band_outside_the_spectrum_is_refused(windowed, noise_start):
    with pytest.raises(ValueError, match="must lie inside the spectrum"):
        calculate_fft(windowed, noise_start=noise_start)


def test_a_spectrum_without_signal_has_no_band():
    """No frequency where the sample clears the noise floor: refused, where a made-up band of
    0.5 to 2 THz used to be returned."""
    from phoeniks.preprocessing.freq_data import _detect_frequency_band
    rng = np.random.default_rng(0)
    frequency = np.linspace(0, 10e12, 2001)
    ref = np.exp(-((frequency - 1e12) / 0.5e12) ** 2) + 1e-4 * rng.standard_normal(2001)
    sam = 1e-6 * (rng.standard_normal(2001) + 1j * rng.standard_normal(2001))
    with pytest.raises(ValueError, match="No usable frequency band"):
        _detect_frequency_band(frequency, ref.astype(complex), sam, sam / ref, 0.0)


def test_the_band_starts_no_lower_than_the_lowest_frequency(windowed):
    """The detection starts this example's band at 0 Hz. The lowest frequency was applied by
    the facade and the GUI only, so a direct call to calculate_fft kept the band from 0 Hz."""
    assert calculate_fft(windowed).windowed.freq_range[0] == 0.2e12
    assert calculate_fft(windowed, freq_min=0.5e12).windowed.freq_range[0] == 0.5e12


def test_the_band_never_holds_the_dc_bin(windowed):
    """Without a lowest frequency the band starts at the first frequency above 0 Hz. At DC the transfer
    function carries no information, and the algorithms divide by the frequency."""
    w = calculate_fft(windowed, freq_min=None).windowed
    assert w.freq_range[0] == w.frequency[1]


def test_a_lowest_frequency_above_the_band_is_refused(windowed):
    with pytest.raises(ValueError, match="lowest frequency"):
        calculate_fft(windowed, freq_min=14e12)
