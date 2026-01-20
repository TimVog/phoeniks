import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c

logger = logging.getLogger(__name__)

def _contiguous_regions(condition: np.ndarray) -> np.ndarray:
    """Finds contiguous True regions of the boolean array "condition".
    Authors: Joe Kington & David Parks
    Source:  https://stackoverflow.com/a/4495197

    Parameters
    ----------
    condition : np.ndarray
        Boolean array which separates e.g. a signal array according to an amplitude threshold

    Returns
    -------
    np.ndarray
    2D array where first column is the start index of the region and the second column is the end index.
    """
    d = np.diff(condition)
    (idx,) = d.nonzero()
    idx += 1
    if condition[0]:
        idx = np.r_[0, idx]
    if condition[-1]:
        idx = np.r_[idx, condition.size]
    idx.shape = (-1, 2)
    return idx

def detect_frequency_band(frequency: np.ndarray, sam_freq: np.ndarray) -> tuple[float, float]:
    """Detect high-amplitude frequency band using statistical thresholds.

    Parameters
    ----------
    frequency : np.ndarray
        Array of frequencies in (Hz)
    sam_freq : np.ndarray
        Sample spectrum in frequency domain (complex). Magnitude is computed internally.

    Returns
    -------
    tuple[float, float]
        start and end frequency of contiguous high-amplitude frequency band in (Hz)
    """
    if len(frequency) != len(sam_freq):
        raise ValueError("frequency and sam_freq must have same length.")
    spectrum_amplitude = np.abs(sam_freq)

    # Statistical threshold: median + 1σ for broader, more stable selection
    condition = spectrum_amplitude > (np.median(spectrum_amplitude) + np.std(spectrum_amplitude))

    # Find largest contiguous region
    range_idx = 0
    start_freq, stop_freq = None, None

    for start, stop in _contiguous_regions(condition):
        if stop - start > range_idx:
            range_idx = stop - start
            start_freq = frequency[start]
            stop_freq = frequency[stop - 1]

    if range_idx == 0:
        logger.warning("Could not find high amplitude region, using fallback.")
        # Fallback to traditional range
        start_freq, stop_freq = 0.5e12, 2e12

    logger.info(f"Detected frequency band: {EngFormatter('Hz')(start_freq)} to {EngFormatter('Hz')(stop_freq)} "
              f"({EngFormatter('Hz')(stop_freq - start_freq)} range)")

    return start_freq, stop_freq


def _find_time_delay(time: np.ndarray,
                     ref_time_signal: np.ndarray,
                     sam_time_signal: np.ndarray) -> tuple[float, float, float]:
    """Find time delay and peak times between ref and sam.

    Parameters
    ----------
    time: np.ndarray
        Time array in (s)
    ref_time_signal: np.ndarray
        Reference array in time domain in (V)
    sam_time_signal: np.ndarray
        Sample array in time domain in (V)

    Returns
    -------
    tuple[float, float, float]
        (delta_time, ref_peak_time, sam_peak_time) all in (s)
    """
    ref_peak_idx = np.argmax(np.abs(ref_time_signal))
    sam_peak_idx = np.argmax(np.abs(sam_time_signal))
    ref_peak_time = time[ref_peak_idx]
    sam_peak_time = time[sam_peak_idx]
    delta_time = ref_peak_time - sam_peak_time
    return delta_time, ref_peak_time, sam_peak_time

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
    delta_time, ref_peak_time, sam_peak_time = _find_time_delay(time, ref_time_signal, sam_time_signal)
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

