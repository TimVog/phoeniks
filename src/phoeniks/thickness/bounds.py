import logging
from dataclasses import dataclass

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c

from phoeniks.types import N_AIR
from phoeniks.utils.signal import find_time_delay

from .._warn import warn

logger = logging.getLogger(__name__)

def calculate_physical_constraints(time: np.ndarray,
                                   ref_time_signal: np.ndarray,
                                   sam_time_signal: np.ndarray,
                                   n_min: float = 1.3,
                                   n_max: float = 8.0,
                                   min_thickness: float | None = None,
                                   max_thickness: float | None = None,
                                   n_ambient: float = N_AIR) -> tuple[float, float, float]:
    """Calculate quasi-space window bounds from time domain measurements.

    Parameters
    ----------
    time: np.ndarray
        Time array in (s)
    ref_time_signal: np.ndarray
        Reference array in time domain in (V)
    sam_time_signal: np.ndarray
        Sample array in time domain in (V)
    n_min: float
        Minimum refractive index for quasi-space window bounds. Default is 1.3.
    n_max: float
        Maximum expected refractive index. Default is 8.0.
    min_thickness: float  | None
        User-supplied minimum thickness to constrain search window in quasi-space. Default is None.
    max_thickness: float  | None
        User-supplied maximum thickness to constrain search window in quasi-space. Default is None.
    n_ambient: float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.

    Returns
    -------
    tuple[float, float, float]
        - Minimum quasi-space frequency in (s)
        - Maximum quasi-space frequency in (s)
        - Time delay between reference and sample main pulse in (s)
    """
    delta_time, ref_peak_time, _ = find_time_delay(time, ref_time_signal, sam_time_signal)
    logger.info(f"Measured delay: {EngFormatter('s')(delta_time)}.")

    # Time domain geometric constraint: first echo must fit in window
    # t_echo = t_ref + (3n-n_ambient)*d/c <= end_sam  =>  d <= c*(end_sam - t_ref)/(3n-n_ambient)
    end_sam = np.max(time)
    max_thickness_from_window = c * (end_sam - ref_peak_time) / (3 * n_min - n_ambient)
    logger.info(f"Max thickness (from time window): {EngFormatter('m')(max_thickness_from_window)}.")

    # Final bounds on n (start with defaults)
    n_min_final = n_min
    n_max_final = n_max

    # Check if min_thickness tightens n_max_final
    # d >= min_thickness implies n <= 1 + delta_time * c / min_thickness
    if min_thickness is not None:
        n_from_min_thickness = n_ambient + delta_time * c / min_thickness
        if n_from_min_thickness < n_max_final:
            logger.info(
                f"min_thickness={EngFormatter('m')(min_thickness)} "
                f"tightens n_max: {n_max_final:.2f} -> {n_from_min_thickness:.2f}."
            )
            n_max_final = n_from_min_thickness
        else:
            logger.info(
                f"min_thickness={EngFormatter('m')(min_thickness)} implies n <= {n_from_min_thickness:.2f}, "
                f"but n_max={n_max_final:.2f} is already tighter."
            )
    # Check if max_thickness tightens n_min_final
    # d <= max_thickness implies n >= n_ambient + delta_time * c / max_thickness
    if max_thickness is not None:
        n_from_max_thickness = n_ambient + delta_time * c / max_thickness
        if n_from_max_thickness > n_min_final:
            logger.info(
                f"max_thickness={EngFormatter('m')(max_thickness)} "
                f"tightens n_min: {n_min_final:.2f} -> {n_from_max_thickness:.2f}."
            )
            n_min_final = n_from_max_thickness
        else:
            logger.info(
                f"max_thickness={EngFormatter('m')(max_thickness)} implies n >= {n_from_max_thickness:.2f}, "
                f"but n_min={n_min_final:.2f} is already tighter."
            )
    # Check if time window constraint tightens n_min_final
    # (same logic as max_thickness, but from physical window limit)
    n_from_window = 1 + delta_time * c / max_thickness_from_window
    if n_from_window > n_min_final:
        warn(logger,
            f"Time window constraint (max_d={EngFormatter('m')(max_thickness_from_window)}) "
            f"tightens n_min: {n_min_final:.2f} -> {n_from_window:.2f}. "
            f"The thick end of the requested n range does not fit the recorded time window."
        )
        n_min_final = n_from_window
    # Sanity check: n bounds should not cross
    if n_min_final >= n_max_final:
        raise ValueError(
            f"Refractive index bounds crossed: n_min={n_min_final:.2f} >= n_max={n_max_final:.2f}. "
            f"Check thickness constraints."
        )
    # Calculate quasi-freq bounds using effective n bounds
    # q_FP = 2*n*delta_time/(n-n_ambient)
    # Lower q_FP from higher n (approaches 2*delta_time as n->inf)
    # Higher q_FP from lower n (diverges as n->1)
    min_quasi_freq = 2 * delta_time * n_max_final / (n_max_final - n_ambient)
    max_quasi_freq = 2 * delta_time * n_min_final / (n_min_final - n_ambient)
    logger.info(
        f"Effective n bounds: [{n_min_final:.2f}, {n_max_final:.2f}]."
    )
    # We have to use (seconds), since doing an FFT on frequency domain data is giving us a "spectrum"
    # in quasi space with inverse units. The inverse unit of (Hz) in frequency domain is thus (s) in quasi-space.
    logger.info(
        f"Quasi-frequency bounds: {EngFormatter('s')(min_quasi_freq)} to {EngFormatter('s')(max_quasi_freq)}."
    )
    return min_quasi_freq, max_quasi_freq, delta_time


@dataclass
class ThicknessSearchBounds:
    """Unified thickness search bounds derived from echo analysis or fallback physics.

    Attributes
    ----------
    d_min : float
        Lower thickness bound in (m).
    d_max : float
        Upper thickness bound in (m).
    d_guess : float
        Thickness guess, clamped to [d_min, d_max] if necessary.
    freq_step : int
        Physics-informed frequency decimation step for n,k optimization.
    n_low : float
        Lower refractive index bound used to derive d_max.
    n_high : float
        Upper refractive index bound used to derive d_min.
    """
    d_min: float
    d_max: float
    d_guess: float
    freq_step: int
    n_low: float
    n_high: float


def index_range(echoes_n: float | None, search_range: float, n_min: float, n_max: float,
                n_ambient: float = N_AIR) -> tuple[float, float, bool]:
    """The index range a thickness search assumes: (n_low, n_high, from the echo).

    With an echo index, its excess over the ambient index +- search_range, inside n_min and
    n_max. Without one, or with an echo index the bounds cannot hold, n_min to n_max.
    """
    has_echo_n = echoes_n is not None and not np.isnan(echoes_n)

    if has_echo_n:
        # Echo-aware path: margin on the excess over the ambient index
        excess = echoes_n - n_ambient
        n_low = n_ambient + excess * (1.0 - search_range)
        n_high = n_ambient + excess * (1.0 + search_range)
        # Clamp to safety rails
        n_low = max(n_low, n_min)
        n_high = min(n_high, n_max)
        # Guard: if echoes_n falls outside the user bounds, clamping can produce
        # n_low > n_high (both get pushed to the same rail from opposite sides).
        # The echo estimate then contradicts the user's bounds: the user's bounds hold.
        if n_low >= n_high:
            warn(logger,
                f"echoes_n={echoes_n:.3f} inconsistent with n_bounds=[{n_min},{n_max}] "
                f"(clamped n_low={n_low:.3f} >= n_high={n_high:.3f}), "
                f"falling back to safety-rail bounds.")
            n_low, n_high = n_min, n_max
            has_echo_n = False  # the thickness bounds widen as well
        else:
            logger.info(f"Echo-aware bounds: n_echo={echoes_n:.3f}, "
                        f"n_low={n_low:.3f}, n_high={n_high:.3f}")
    if not has_echo_n:
        # Fallback: wide physical bounds
        n_low = n_min
        n_high = n_max
        logger.info(f"No echo n available, using safety-rail bounds: "
                    f"n_low={n_low:.3f}, n_high={n_high:.3f}")

    return n_low, n_high, has_echo_n


def frequency_step(delta_time: float, frequency: np.ndarray, n_low: float,
                   n_ambient: float = N_AIR, points_per_period: int = 4) -> int:
    """How many computed frequencies apart the n,k solve may run, so that a Fabry-Perot fringe
    period still holds points_per_period of them.

    The pulse delay gives the excess optical path, (n - n_ambient) d = c delta_time, so the round
    trip 2 n d = 2 c delta_time n / (n - n_ambient). It is longest, and its fringe period
    c / (2 n d) shortest, at the lowest index the search assumes, n_low.
    """
    nd_max = n_low / (n_low - n_ambient) * delta_time * c
    fp_period_hz = c / (2.0 * nd_max)
    df = frequency[1] - frequency[0]
    return max(1, int(fp_period_hz / df / points_per_period))


def compute_search_bounds(
    delta_time: float,
    frequency: np.ndarray,
    d_guess: float,
    echoes_n: float | None,
    search_range: float = 0.10,
    n_min: float = 1.3,
    n_max: float = 8.0,
    n_ambient: float = N_AIR,
) -> ThicknessSearchBounds:
    """Compute thickness search bounds and freq decimation from a single set of physics.

    When echo analysis provides an estimate of n (``echoes_n``), the search range is
    applied as a fractional margin on the excess refractive index (n-1), giving
    consistent d bounds for any material.  When ``echoes_n`` is unavailable, falls
    back to d_guess +/- search_range clamped to the wide n_min/n_max physical bounds.

    Parameters
    ----------
    delta_time : float
        Time delay between reference and sample main pulses in (s).
    frequency : np.ndarray
        Frequency array in (Hz), used for computing freq decimation step.
    d_guess : float
        Initial thickness guess in (m).
    echoes_n : float | None
        Estimated mean refractive index from echo analysis.  None or NaN triggers
        the fallback path.
    search_range : float
        Fractional margin applied to (n-1).  Default 0.10 (+-10%).
    n_min : float
        Safety-rail minimum refractive index.  Default 1.3.
    n_max : float
        Safety-rail maximum refractive index.  Default 8.0.
    n_ambient : float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.

    Returns
    -------
    ThicknessSearchBounds
    """
    n_low, n_high, has_echo_n = index_range(echoes_n, search_range, n_min, n_max, n_ambient)

    # d = delta_time * c / (n - n_ambient)  =>  lower n → higher d
    d_max_from_n = delta_time * c / (n_low - n_ambient)
    d_min_from_n = delta_time * c / (n_high - n_ambient)

    if has_echo_n:
        d_min = max(d_min_from_n, d_guess * (1.0 - search_range))
        d_max = min(d_max_from_n, d_guess * (1.0 + search_range))
    else:
        # Fallback: intersect physical bounds with d_guess +/- search_range
        d_min = max(d_min_from_n, d_guess * (1.0 - search_range))
        d_max = min(d_max_from_n, d_guess * (1.0 + search_range))

    # Clamp d_guess
    if not d_min <= d_guess <= d_max:
        warn(logger,
            f"d_guess={EngFormatter('m')(d_guess)} outside bounds "
            f"[{EngFormatter('m')(d_min)}, {EngFormatter('m')(d_max)}], clamping.")
        d_guess = float(np.clip(d_guess, d_min, d_max))

    freq_step = frequency_step(delta_time, frequency, n_low, n_ambient)

    logger.info(f"Search bounds: d in [{EngFormatter('m')(d_min)}, {EngFormatter('m')(d_max)}], "
                f"freq_step={freq_step}")

    return ThicknessSearchBounds(
        d_min=d_min,
        d_max=d_max,
        d_guess=d_guess,
        freq_step=freq_step,
        n_low=n_low,
        n_high=n_high,
    )



def first_step(d_guess: float, delta_time: float, f_top: float, fraction: float = 0.02) -> float:
    """COBYLA's first step in a thickness search, in (m).

    A fraction of the seed, at most a quarter of the spacing between neighboring minima of the
    cost. A thickness change of d / (f * delta_time) turns the model phase at frequency f by
    2 pi, and the cost minima of a thick sample lie about that far apart for f in the band.
    Taken at the top of the band, where the spacing is smallest, a quarter of it keeps the first
    step inside the basin of the seed. Thin samples are bounded by the fraction, thick samples
    by the spacing. COBYLA grows its step from there while the cost keeps falling.

    Parameters
    ----------
    d_guess : float
        Seed thickness in (m).
    delta_time : float
        Group delay of the sample pulse behind the reference pulse in (s).
    f_top : float
        Upper edge of the band the cost is evaluated in, in (Hz).
    fraction : float
        First step as a fraction of d_guess where the spacing allows it. Default 0.02.

    Returns
    -------
    float
        The first step in (m).
    """
    spacing = d_guess / (f_top * delta_time)
    return min(fraction * d_guess, spacing / 4)
