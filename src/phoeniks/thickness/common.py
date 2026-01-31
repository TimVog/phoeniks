import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c

from phoeniks.utils.signal import find_time_delay

logger = logging.getLogger(__name__)

def calculate_physical_constraints(time: np.ndarray,
                                   ref_time_signal: np.ndarray,
                                   sam_time_signal: np.ndarray,
                                   n_min: float = 1.3,
                                   n_max: float = 5.0,
                                   min_thickness: float | None = None,
                                   max_thickness: float | None = None) -> tuple[float, float, float]:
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
        Maximum expected refractive index. Default is 5.0.
    min_thickness: float  | None
        User-supplied minimum thickness to constrain search window in quasi-space. Default is None.
    max_thickness: float  | None
        User-supplied maximum thickness to constrain search window in quasi-space. Default is None.

    Returns
    -------
    tuple[float, float, float]
        - Minimum quasi-space frequency in (s)
        - Maximum quasi-space frequency in (s)
        - Time delay between reference and sample main pulse in (s)
    """
    delta_time, ref_peak_time, sam_peak_time = find_time_delay(time, ref_time_signal, sam_time_signal)
    logger.info(f"Measured delay: {EngFormatter('s')(delta_time)}.")

    # Time domain geometric constraint: first echo must fit in window
    # t_echo = t_ref + (3n-1)*d/c <= end_sam  =>  d <= c*(end_sam - t_ref)/(3n-1)
    end_sam = np.max(time)
    max_thickness_from_window = c * (end_sam - ref_peak_time) / (3 * n_min - 1)
    logger.info(f"Max thickness (from time window): {EngFormatter('m')(max_thickness_from_window)}.")

    # Final bounds on n (start with defaults)
    n_min_final = n_min
    n_max_final = n_max

    # Check if min_thickness tightens n_max_final
    # d >= min_thickness implies n <= 1 + delta_time * c / min_thickness
    if min_thickness is not None:
        n_from_min_thickness = 1 + delta_time * c / min_thickness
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
    # d <= max_thickness implies n >= 1 + delta_time * c / max_thickness
    if max_thickness is not None:
        n_from_max_thickness = 1 + delta_time * c / max_thickness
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
        logger.info(
            f"Time window constraint (max_d={EngFormatter('m')(max_thickness_from_window)}) "
            f"tightens n_min: {n_min_final:.2f} -> {n_from_window:.2f}."
        )
        n_min_final = n_from_window
    # Sanity check: n bounds should not cross
    if n_min_final >= n_max_final:
        raise ValueError(
            f"Refractive index bounds crossed: n_min={n_min_final:.2f} >= n_max={n_max_final:.2f}. "
            f"Check thickness constraints."
        )
    # Calculate quasi-freq bounds using effective n bounds
    # q_FP = 2*n*delta_time/(n-1)
    # Lower q_FP from higher n (approaches 2*delta_time as n->inf)
    # Higher q_FP from lower n (diverges as n->1)
    min_quasi_freq = 2 * delta_time * n_max_final / (n_max_final - 1)
    max_quasi_freq = 2 * delta_time * n_min_final / (n_min_final - 1)
    logger.info(
        f"Effective n bounds: [{n_min_final:.2f}, {n_max_final:.2f}]."
    )
    # We have to use (seconds), since doing an FFT on frequency domain data is giving us a "spectrum"
    # in quasi space with inverse units. The inverse unit of (Hz) in frequency domain is thus (s) in quasi-space.
    logger.info(
        f"Quasi-frequency bounds: {EngFormatter('s')(min_quasi_freq)} to {EngFormatter('s')(max_quasi_freq)}."
    )
    return min_quasi_freq, max_quasi_freq, delta_time

