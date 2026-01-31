import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import correlate, hilbert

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


def measure_pulse_width(time: np.ndarray, signal: np.ndarray) -> float:
    """Measure pulse width (FWHM) using envelope² autocorrelation.

    Parameters
    ----------
    time: np.ndarray
        Array containing the time in (s)
    signal: np.ndarray
        Array containing the signal in (V)

    Returns
    -------
    float
        FWHM of the pulse in (s)
    """
    if len(time) < 5:
        raise ValueError("Time array must have at least 5 samples.")
    if np.isclose(np.std(np.diff(signal)), 0):
        raise ValueError("Signal can't be constant, it must contain a peak.")

    threshold = 0.5  # FWHM
    dt = (time[-1] - time[0]) / (len(time) - 1)
    envelope = np.abs(hilbert(signal))
    env_squared = envelope**2
    autocorr = correlate(env_squared, env_squared, mode="full")
    autocorr = autocorr / autocorr.max()
    center_idx = len(autocorr) // 2

    # Walk left from center: stop when rising OR below threshold
    left_idx = 0  # default if we reach the edge
    for i in range(center_idx, 0, -1):
        if autocorr[i] < threshold or autocorr[i - 1] > autocorr[i]:
            left_idx = i
            break

    # Walk right from center: stop when rising OR below threshold
    right_idx = len(autocorr) - 1  # default if we reach the edge
    for i in range(center_idx, len(autocorr) - 1):
        if autocorr[i] < threshold or autocorr[i + 1] > autocorr[i]:
            right_idx = i
            break
    width = (right_idx - left_idx) * dt
    if width <= 0:
        logger.warning(
            "Pulse width detection failed. "
            f"Using minimum width (1 sample = {EngFormatter('s')(dt)})."
        )
        return dt
    return width

def find_time_delay(time: np.ndarray,
                    ref_signal: np.ndarray,
                    sam_signal: np.ndarray) -> tuple[float, float, float]:
    """Find time delay between reference and sample pulses.

    Returns
    -------
    tuple[float, float, float]
        - delta_time: (sam_peak - ref_peak) in (s). Positive for n > 1.
        - ref_peak_time: Reference peak position in (s)
        - sam_peak_time: Sample peak position in (s)
    """
    ref_peak_idx = np.argmax(np.abs(ref_signal))
    sam_peak_idx = np.argmax(np.abs(sam_signal))
    ref_peak_time = time[ref_peak_idx]
    sam_peak_time = time[sam_peak_idx]
    delta_time = sam_peak_time - ref_peak_time
    return delta_time, ref_peak_time, sam_peak_time