"""Seed, refine, median: one thickness from several local algorithms started at one seed.

The seed is a provided value, quasi-space's thickness or the echo timing's. Each local
algorithm searches near it, and the thickness used is the median of those that returned a
value. Quasi-space can join the median as one more member, whichever value seeds.
"""
import logging
from dataclasses import replace

import numpy as np
from scipy.constants import c

from ..types import N_AIR, ThicknessResult, THzData
from ..utils.signal import find_time_delay
from .offset_exponential import oe_thickness
from .quasi_space import extract_thickness_quasi_space, qs_scheller
from .total_variation import tv_dorney, tv_goumarre, tv_pathbuilder
from .trials import edge

logger = logging.getLogger(__name__)

LOCAL_ALGORITHMS = ("oe", "tv_dorney", "tv_goumarre", "tv_pathbuilder", "qs_scheller")

# How far from the seed each result may land. oe, tv_pathbuilder and qs_scheller search
# d_seed * (1 +- reach). tv_dorney and tv_goumarre have no search range of their own, their n
# range bounds them, so their reach only judges where they ended.
REACH = {"oe": 0.20, "tv_dorney": 0.40, "tv_goumarre": 0.40, "tv_pathbuilder": 0.20,
         "qs_scheller": 0.20}
# A result this close to the edge of its reach, |d/d_seed - 1| >= EDGE * reach, counts as failed:
# a search that runs into its wall has not found a minimum
EDGE = 0.95

_RUN = {
    "oe": lambda data, d, n, lo, hi, amb: oe_thickness(
        data, d_guess=d, n_min=lo, n_max=hi, search_range=REACH["oe"], n_ambient=amb),
    "tv_dorney": lambda data, d, n, lo, hi, amb: tv_dorney(
        data, d_guess=d, n_min=lo, n_max=hi, n_ambient=amb),
    "tv_goumarre": lambda data, d, n, lo, hi, amb: tv_goumarre(
        data, d_guess=d, n_min=lo, n_max=hi, n_ambient=amb),
    "tv_pathbuilder": lambda data, d, n, lo, hi, amb: tv_pathbuilder(
        data, d_guess=d, n_min=lo, n_max=hi, search_range=REACH["tv_pathbuilder"],
        n_ambient=amb),
    "qs_scheller": lambda data, d, n, lo, hi, amb: qs_scheller(
        data, d_guess=d, n_guess=n, n_min=lo, n_max=hi, search_range=REACH["qs_scheller"],
        n_ambient=amb),
}


def pulse_index(data: THzData, d: float, n_ambient: float = N_AIR) -> float:
    """The index the pulse delay implies at thickness d, 1 + c * dt / d.

    A group index, good to the few percent qs_scheller needs to place its quasi-space window,
    and measurable on any sample without a literature value.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated.
    d: float
        Thickness in (m).
    n_ambient: float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
    float
        The index 1 + c * dt / d, dt the delay of the sample pulse behind the reference pulse.
    """
    if data.windowed is None:
        raise ValueError("Data missing windowed traces. Run window() first.")
    w = data.windowed
    dt = find_time_delay(w.time, w.ref_time_signal, w.sam_time_signal)[0]
    return float(n_ambient + c * dt / d)


def refine_single(data: THzData,
                  name: str,
                  seed: float,
                  n_min: float = 1.3,
                  n_max: float = 8.0,
                  n_guess: float | None = None,
                  n_ambient: float = N_AIR) -> ThicknessResult:
    """Run one local algorithm from the seed and judge whether it returned a value.

    A result counts as failed, value nan with the reason given, when the algorithm raised an
    error, found no minimum, or ended within 5 % of the edge of its reach REACH[name] around
    the seed. The thicknesses it tried are kept either way.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results and freq_range). oe and
        tv_pathbuilder also use the echo analysis's index to narrow their range, when there is one.
    name: str
        One of LOCAL_ALGORITHMS.
    seed: float
        Thickness in (m) the algorithm starts from.
    n_min: float
        Minimum expected refractive index. Default 1.3.
    n_max: float
        Maximum expected refractive index. Default 8.0.
    n_guess: float | None
        Index that places qs_scheller's quasi-space window. Default None takes
        pulse_index(data, seed). The other algorithms ignore it.
    n_ambient: float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
    ThicknessResult
        The algorithm's thickness, method=name, its trials, and the reason when value is nan.
    """
    if name not in LOCAL_ALGORITHMS:
        raise ValueError(f"name must be one of {LOCAL_ALGORITHMS}, got {name!r}.")
    if seed <= 0:
        raise ValueError(f"seed must be positive, got {seed}.")
    if name == "qs_scheller" and n_guess is None:
        n_guess = pulse_index(data, seed, n_ambient)

    d, reason, trials = np.nan, "", []
    try:
        result = _RUN[name](data, seed, n_guess, n_min, n_max, n_ambient).thickness
        d, trials = float(result.value), list(result.trials or [])
    except Exception as error:  # an algorithm that raises is one that returned nothing
        reason = str(error) or type(error).__name__
    if not reason and not np.isfinite(d):
        reason = result.reason or "no minimum found"
    elif not reason and abs(d / seed - 1) >= EDGE * REACH[name]:
        reason = edge(d)
    if reason:
        logger.warning(f"{name} returned no thickness: {reason}")
        d = np.nan
    return ThicknessResult(value=d, method=name, trials=trials, reason=reason)


def median_thickness(members: dict[str, ThicknessResult],
                     seeded_by: str | None = None) -> ThicknessResult:
    """The median of the members that returned a value.

    Parameters
    ----------
    members: dict[str, ThicknessResult]
        Each method's result by name, value nan for one without a value.
    seeded_by: str | None
        What the local algorithms started from, e.g. "quasi_space", "analyze_echoes" or
        "entered value". Named in the method only when a local algorithm is among the
        members that returned a value.

    Returns
    -------
    ThicknessResult
        value the median, method the chain, e.g. "median of oe, tv_dorney, seeded by quasi_space",
        just the name with one value, members the given results. Value nan when none returned one.
    """
    found = [name for name, result in members.items() if np.isfinite(result.value)]
    if not found:
        return ThicknessResult(value=np.nan, method="median", members=dict(members),
                               reason="no method returned a value")
    seeded = (f", seeded by {seeded_by}"
              if seeded_by and any(name in LOCAL_ALGORITHMS for name in found) else "")
    chain = f"median of {', '.join(found)}" if len(found) > 1 else found[0]
    value = float(np.median([members[name].value for name in found]))
    return ThicknessResult(value=value, method=chain + seeded, members=dict(members))


def refine_thickness(data: THzData,
                     seed: float | str = "quasi_space",
                     algorithms: tuple[str, ...] | list[str] = LOCAL_ALGORITHMS,
                     n_min: float = 1.3,
                     n_max: float = 8.0,
                     n_guess: float | None = None,
                     quasi_space_options: dict | None = None,
                     n_ambient: float = N_AIR) -> THzData:
    """Seed, refine, median: the local algorithms from one seed, and the median of those that
    returned a value.

    The algorithms run one after the other. To run them side by side, call refine_single for
    each in its own process and combine the results with median_thickness.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results and freq_range).
    seed: float | str
        Where the local algorithms start: a thickness in (m), "quasi_space" for
        extract_thickness_quasi_space's value or "echoes" for the echo analysis's, data.echoes.d.
        Default "quasi_space".
    algorithms: tuple[str, ...] | list[str]
        The methods in the median, in the order given: any of LOCAL_ALGORITHMS, and
        "quasi_space" as one more member, whichever value seeds. Default all local algorithms.
    n_min: float
        Minimum expected refractive index, for quasi-space and the local algorithms. Default 1.3.
    n_max: float
        Maximum expected refractive index, for quasi-space and the local algorithms. Default 8.0.
    n_guess: float | None
        Index that places qs_scheller's quasi-space window. Default None takes
        pulse_index(data, seed).
    quasi_space_options: dict | None
        Further arguments to extract_thickness_quasi_space, e.g. {"snr_threshold": 2.0}.
        Default None uses its defaults.
    n_ambient: float
        Refractive index of the medium around the sample, which the sample replaces in the
        beam path. Default N_AIR, dry air.

    Returns
    -------
    THzData
        Data with thickness the median, see median_thickness, each member's result in
        thickness.members.
    """
    unknown = [name for name in algorithms if name not in (*LOCAL_ALGORITHMS, "quasi_space")]
    if unknown:
        raise ValueError(f"algorithms must be of {LOCAL_ALGORITHMS} or 'quasi_space', got {unknown}.")
    if not algorithms:
        raise ValueError("algorithms is empty: nothing to take the median of.")

    quasi_space = None
    if seed == "quasi_space" or "quasi_space" in algorithms:
        quasi_space = extract_thickness_quasi_space(data, n_min=n_min, n_max=n_max,
                                                    n_ambient=n_ambient,
                                                    **(quasi_space_options or {})).thickness

    local = [name for name in algorithms if name != "quasi_space"]
    seed_m, seeded_by = None, None
    if local:
        seed_m, seeded_by = _seed(data, seed, quasi_space)
        if "qs_scheller" in local and n_guess is None:
            n_guess = pulse_index(data, seed_m, n_ambient)

    members = {}
    for name in algorithms:
        if name == "quasi_space":
            found = np.isfinite(quasi_space.value)
            members[name] = replace(quasi_space, reason="" if found else "no value found")
        else:
            members[name] = refine_single(data, name, seed_m, n_min, n_max, n_guess, n_ambient)
    return replace(data, thickness=median_thickness(members, seeded_by))


def _seed(data: THzData, seed: float | str, quasi_space: ThicknessResult | None) -> tuple[float, str]:
    """The seed in (m) and how the chain names it."""
    if seed == "quasi_space":
        if not np.isfinite(quasi_space.value):
            raise ValueError("No seed: quasi-space found no value. Seed from the echoes or "
                             "provide a thickness.")
        return float(quasi_space.value), "quasi_space"
    if seed == "echoes":
        if data.echoes is None:
            raise ValueError("Data missing echo analysis. Run analyze_echoes() first.")
        if data.echoes.d is None or not np.isfinite(data.echoes.d):
            raise ValueError("No seed: the echo analysis found no echo to time. Seed from "
                             "quasi-space or provide a thickness.")
        return float(data.echoes.d), "analyze_echoes"
    if isinstance(seed, str):
        raise ValueError(f"seed must be a thickness in (m), 'quasi_space' or 'echoes', got {seed!r}.")
    if seed <= 0:
        raise ValueError(f"seed must be positive, got {seed}.")
    return float(seed), "entered value"
