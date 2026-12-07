from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from phoeniks import analyze_echoes, calculate_fft, cut_time, interpolate, load, window
from phoeniks.io.text import read
from phoeniks.thickness import median_thickness, refine_single, refine_thickness
from phoeniks.thickness import refine as refine_module
from phoeniks.types import ThicknessResult

EXAMPLE = Path(__file__).parents[1] / "src" / "phoeniks" / "gui" / "sample_data" / "coc"


@pytest.fixture(scope="module")
def coc():
    ref = read(EXAMPLE / "reference.csv").trace()
    sam = read(EXAMPLE / "sample.csv").trace()
    data = analyze_echoes(interpolate(cut_time(load(ref, sam))))
    return calculate_fft(window(data))


def _returning(d):
    """A stand-in local algorithm that ends at d."""
    def run(data, *args):
        return replace(data, thickness=ThicknessResult(value=d, method="stand-in", trials=[(d, 1.0)]))
    return run


def test_the_median_of_the_local_algorithms_seeded_by_quasi_space(coc):
    result = refine_thickness(coc, algorithms=["oe", "tv_pathbuilder"]).thickness
    assert result.value == pytest.approx(1517.7e-6, rel=0.005)
    assert result.method == "median of oe, tv_pathbuilder, seeded by quasi_space"
    assert list(result.members) == ["oe", "tv_pathbuilder"]
    assert all(member.trials for member in result.members.values())


def test_quasi_space_alone_needs_no_seed(coc):
    result = refine_thickness(coc, seed=-1.0, algorithms=["quasi_space"]).thickness
    assert result.method == "quasi_space", "nothing started from the seed, so it is not named"
    assert result.value == result.members["quasi_space"].value


def test_quasi_space_options_reach_quasi_space(coc):
    strict = refine_thickness(coc, seed=1e-3, algorithms=["quasi_space"],
                              quasi_space_options={"snr_threshold": 1e9}).thickness
    assert np.isnan(strict.value) and strict.members["quasi_space"].reason == "no value found"


def test_a_result_at_the_edge_of_its_reach_counts_as_failed(coc, monkeypatch):
    monkeypatch.setitem(refine_module._RUN, "oe", _returning(1.19e-3))
    result = refine_single(coc, "oe", 1e-3)
    assert np.isnan(result.value)
    assert result.reason == "ended at the edge of its range, 1.1900 mm"
    assert result.trials == [(1.19e-3, 1.0)], "the path it took is kept"


def test_an_algorithm_that_raises_returns_no_value_and_says_why(coc, monkeypatch):
    def broken(*args):
        raise RuntimeError("phase unwrapping gave NaN")
    monkeypatch.setitem(refine_module._RUN, "tv_goumarre", broken)
    result = refine_single(coc, "tv_goumarre", 1e-3)
    assert np.isnan(result.value) and result.reason == "phase unwrapping gave NaN"


def test_the_median_takes_only_the_members_with_a_value():
    members = {"quasi_space": ThicknessResult(value=1.0e-3, method="quasi_space"),
               "oe": ThicknessResult(value=1.2e-3, method="oe"),
               "tv_goumarre": ThicknessResult(value=np.nan, method="tv_goumarre")}
    result = median_thickness(members, "entered value")
    assert result.value == pytest.approx(1.1e-3)
    assert result.method == "median of quasi_space, oe, seeded by entered value"
    assert np.isnan(median_thickness({"oe": members["tv_goumarre"]}).value)


def test_an_echo_seed_without_an_echo_is_refused(coc):
    no_echo = replace(coc, echoes=replace(coc.echoes, d=None))
    with pytest.raises(ValueError, match="no echo to time"):
        refine_thickness(no_echo, seed="echoes", algorithms=["oe"])


def test_a_search_where_every_trial_failed_returns_no_thickness(coc, monkeypatch):
    """Every qs_scheller trial raises. The cost is flat, COBYLA stopped after its first step and
    reported success, and seed + 2 % joined the median."""
    from phoeniks.thickness import quasi_space

    def broken(*args, **kwargs):
        raise ValueError("the solve broke")
    monkeypatch.setattr(quasi_space, "_optimize_nk_loop", broken)
    result = quasi_space.qs_scheller(coc, d_guess=1.40e-3, n_guess=1.53).thickness
    assert np.isnan(result.value)
    assert result.reason == "no trial could be computed, the last error: the solve broke"
    member = refine_module.refine_single(coc, "qs_scheller", 1.40e-3, n_guess=1.53)
    assert np.isnan(member.value) and member.reason.startswith("no trial could be computed")


def test_qs_scheller_without_the_echo_analysis_says_so(coc):
    member = refine_module.refine_single(replace(coc, echoes=None), "qs_scheller", 1.40e-3,
                                         n_guess=1.53)
    assert np.isnan(member.value) and "analyze_echoes" in member.reason


@pytest.mark.parametrize("name, module", [("oe", "offset_exponential"),
                                          ("tv_pathbuilder", "total_variation")])
def test_a_search_with_no_valid_frequency_returns_no_thickness(coc, monkeypatch, name, module):
    """An n,k solve that leaves every frequency NaN makes every trial cost inf."""
    import importlib
    target = importlib.import_module(f"phoeniks.thickness.{module}")

    def nothing(data, *args, **kwargs):
        mask = np.ones(len(data.windowed.frequency), dtype=bool)
        return np.full(mask.sum(), np.nan), np.full(mask.sum(), np.nan), mask
    monkeypatch.setattr(target, "_optimize_nk_loop", nothing)
    member = refine_module.refine_single(coc, name, 1.40e-3)
    assert np.isnan(member.value)
    assert member.reason == "no trial could be computed"


@pytest.mark.parametrize("name, module", [("oe", "offset_exponential"),
                                          ("tv_pathbuilder", "total_variation")])
def test_a_search_resting_on_its_lower_wall_returns_no_thickness(coc, monkeypatch, name, module):
    """With the echo index the range is narrowed, its lower wall about 17 % below the echo
    thickness, inside refine_single's own edge at 19 %. A cost that only falls towards thinner
    samples ends the search on that wall, which is no minimum."""
    import importlib

    from scipy.optimize import minimize as scipy_minimize
    target = importlib.import_module(f"phoeniks.thickness.{module}")

    def downhill(fun, x0, **kwargs):
        return scipy_minimize(lambda x: float(x[0]) * 1e3, x0, **kwargs)
    monkeypatch.setattr(target, "minimize", downhill)
    member = refine_module.refine_single(coc, name, coc.echoes.d)
    assert np.isnan(member.value)
    assert member.reason.startswith("ended at the edge of its range")


@pytest.mark.parametrize("name, module", [("oe", "offset_exponential"),
                                          ("tv_pathbuilder", "total_variation")])
def test_the_first_step_is_a_fraction_of_the_seed(coc, monkeypatch, name, module):
    """The search range is relative to the seed, so is the first step. A fixed 50 um left the
    +-20 % range for seeds under 250 um and made oe fail on a 465 um high-index plate."""
    import importlib

    from scipy.optimize import minimize as scipy_minimize
    target = importlib.import_module(f"phoeniks.thickness.{module}")
    steps = []

    def recording(fun, x0, **kwargs):
        steps.append(kwargs["options"]["rhobeg"])
        return scipy_minimize(lambda x: (float(x[0]) - x0[0]) ** 2, x0, **kwargs)
    monkeypatch.setattr(target, "minimize", recording)
    refine_module.refine_single(coc, name, coc.echoes.d)
    assert steps == [pytest.approx(0.02 * coc.echoes.d)]


def test_oe_fits_globally_once_per_search(coc, monkeypatch):
    """The offset-exponential fitter starts each trial from the previous trial's fit. Built anew
    in every trial it ran two differential evolutions per trial, about four times the run time."""
    from phoeniks.thickness import offset_exponential
    calls = []
    original = offset_exponential.differential_evolution

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(offset_exponential, "differential_evolution", counting)
    member = refine_module.refine_single(coc, "oe", coc.echoes.d)
    assert np.isfinite(member.value)
    assert len(calls) == 2


@pytest.mark.parametrize("name, module", [("oe", "offset_exponential"),
                                          ("tv_pathbuilder", "total_variation")])
def test_the_search_bounds_use_the_group_delay(coc, monkeypatch, name, module):
    """The walls and the frequency step come from the envelope delay of find_time_delay, as every
    other delay in phoeniks. They took the delay between the strongest field lobes before."""
    import importlib

    from scipy.optimize import minimize as scipy_minimize

    from phoeniks.utils.signal import find_time_delay
    target = importlib.import_module(f"phoeniks.thickness.{module}")
    delays = []
    original = target.compute_search_bounds

    def recording(delta_time, *args, **kwargs):
        delays.append(delta_time)
        return original(delta_time, *args, **kwargs)
    monkeypatch.setattr(target, "compute_search_bounds", recording)
    monkeypatch.setattr(target, "minimize", lambda fun, x0, **kwargs: scipy_minimize(
        lambda x: (float(x[0]) - x0[0]) ** 2, x0, **kwargs))
    refine_module.refine_single(coc, name, coc.echoes.d)
    w = coc.windowed
    assert delays == [find_time_delay(w.time, w.ref_time_signal, w.sam_time_signal)[0]]


@pytest.mark.parametrize("d, delta_time, f_top, expected", [
    (50e-6, 0.09e-12, 2.5e12, 0.02 * 50e-6),         # thin foil: 2 % of the seed
    (20e-3, 35e-12, 2.5e12, 20e-3 / (4 * 2.5e12 * 35e-12)),  # 20 mm, n about 1.53: capped, 57 um
])
def test_the_first_step_stays_inside_the_basin_of_the_seed(d, delta_time, f_top, expected):
    """Thick samples have neighboring cost minima about d / (f * delta_time) apart, a 2 pi turn
    of the phase at f. 2 % of a 20 mm seed, 400 um, landed one minimum over or on the wall."""
    from phoeniks.thickness.bounds import first_step
    assert first_step(d, delta_time, f_top) == pytest.approx(expected)


def test_tv_dorney_leaves_out_the_dc_bin(coc):
    """A band given from 0 Hz: at DC the descent's step c / (omega * d) is infinite and k stays
    at its start, which entered the total variation."""
    from phoeniks.thickness import tv_dorney
    first = coc.windowed.frequency[1]
    from_dc = tv_dorney(coc, d_guess=coc.echoes.d, freq_start=0.0).thickness.value
    above_dc = tv_dorney(coc, d_guess=coc.echoes.d, freq_start=first).thickness.value
    assert from_dc == above_dc
