from pathlib import Path

import numpy as np
import pytest

from phoeniks import analyze_echoes, calculate_fft, cut_time, interpolate, load, window
from phoeniks.io.text import read

EXAMPLE = Path(__file__).parents[1] / "webapp" / "sample_data" / "coc"


@pytest.fixture(scope="module")
def windowed():
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    return window(analyze_echoes(interpolate(cut_time(load(*ref, *sam)))))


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
