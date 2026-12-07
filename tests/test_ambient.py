"""The ambient index n_ambient in the closed-form formulas: a slab of group index n_g and thickness
d replaces ambient of the same thickness, so its pulse is delayed by (n_g - n_ambient) d / c and its
first echo follows 2 n_g d / c later. Built from these, every formula has to return n_g and d."""
from pathlib import Path

import numpy as np
import pytest
from scipy.constants import c

from phoeniks import analyze_echoes, cut_time, interpolate, load
from phoeniks.io.text import read
from phoeniks.thickness.quasi_space import _direct_thickness
from phoeniks.types import N_AIR
from phoeniks.utils.analytical import compute_initial_nk

N_G, D = 1.5, 1.0e-3
DELAY = (N_G - N_AIR) * D / c        # the sample pulse behind the reference
ROUND_TRIP = 2 * N_G * D / c         # the first echo behind the sample pulse
OMEGA = 2 * np.pi * np.linspace(0.2e12, 2.0e12, 400)


def test_quasi_space_thickness_from_round_trip_and_delay():
    """Eq. (4): d = (c tau / 2 - c dt) / n_ambient."""
    H = np.exp(-1j * OMEGA * DELAY)
    d, n_g = _direct_thickness(ROUND_TRIP, OMEGA, H, 0.2e12, 2.0e12, DELAY, n_ambient=N_AIR)
    assert d == pytest.approx(D, rel=1e-9)
    assert n_g == pytest.approx(N_G, rel=1e-9)
    # The same numbers read with air taken as 1 miss by the 0.027 % the ambient index makes
    d_vacuum, _ = _direct_thickness(ROUND_TRIP, OMEGA, H, 0.2e12, 2.0e12, DELAY, n_ambient=1.0)
    assert d_vacuum / D - 1 == pytest.approx(N_AIR - 1, rel=1e-6)


def test_start_values_from_the_phase_of_a_slab():
    """(S16): n = n_ambient - c / (omega d) arg H, for H = t t' exp(-i omega (n - n_ambient) d / c)."""
    t = 4 * N_AIR * N_G / (N_AIR + N_G) ** 2
    H = t * np.exp(-1j * OMEGA * (N_G - N_AIR) * D / c)
    n, k, _ = compute_initial_nk(OMEGA, D, H, N_AIR, correct_phase=False, correct_phase_range=None)
    assert n == pytest.approx(np.full_like(OMEGA, N_G), abs=1e-12)
    assert k == pytest.approx(np.zeros_like(OMEGA), abs=1e-12)


def test_the_pulse_index_is_the_ambient_index_plus_the_delay():
    from types import SimpleNamespace

    from phoeniks.thickness.refine import pulse_index
    t = np.arange(-20e-12, 40e-12, 20e-15)

    def pulse(shift):
        return np.exp(-((t - shift) / 0.3e-12) ** 2) * np.cos(2 * np.pi * 1e12 * (t - shift))
    data = SimpleNamespace(windowed=SimpleNamespace(time=t, ref_time_signal=pulse(0.0),
                                                    sam_time_signal=pulse(DELAY)))
    assert pulse_index(data, D) == pytest.approx(N_G, abs=2e-4)


def test_the_echo_analysis_with_air_taken_as_1_is_the_old_one():
    """COC's echo index and thickness, as the analysis gave them before the ambient index entered:
    with n_ambient = 1 nothing changes. With N_AIR the index is N_AIR times larger, the thickness
    from the delay follows."""
    folder = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"
    ref, sam = (read(folder / f"{role}.csv").trace() for role in ("reference", "sample"))
    data = interpolate(cut_time(load(ref, sam)))
    old = analyze_echoes(data, n_ambient=1.0).echoes
    assert old.n == pytest.approx(1.526390, abs=2e-6)
    assert old.d == pytest.approx(1.518136e-3, abs=2e-9)
    new = analyze_echoes(data).echoes
    assert new.n == pytest.approx(N_AIR * old.n, rel=1e-12)
    assert new.echo_times == pytest.approx(old.echo_times, abs=1e-18)
