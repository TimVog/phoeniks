import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import correlate, hilbert

logger = logging.getLogger(__name__)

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