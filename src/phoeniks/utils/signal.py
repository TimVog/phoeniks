import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import correlate, hilbert

from .._warn import warn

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
    if np.ptp(signal) == 0:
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

    # The first sample below the threshold lies up to one step beyond the half maximum, which
    # made the width up to 2 * dt too large and dependent on the grid. Where the walk stopped
    # below the threshold, the crossing is interpolated linearly with its inner neighbor.
    left, right = float(left_idx), float(right_idx)
    if autocorr[left_idx] < threshold <= autocorr[left_idx + 1]:
        left += (threshold - autocorr[left_idx]) / (autocorr[left_idx + 1] - autocorr[left_idx])
    if autocorr[right_idx] < threshold <= autocorr[right_idx - 1]:
        right -= (threshold - autocorr[right_idx]) / (autocorr[right_idx - 1] - autocorr[right_idx])
    width = (right - left) * dt
    if width <= 0:
        warn(logger,
            "Pulse width detection failed. "
            f"Using minimum width (1 sample = {EngFormatter('s')(dt)})."
        )
        return dt
    return width

def find_time_delay(time: np.ndarray,
                    ref_signal: np.ndarray,
                    sam_signal: np.ndarray,
                    pad_factor: int = 64) -> tuple[float, float, float]:
    """Find time delay between reference and sample pulses.

    The delay is the peak of the envelope of the cross-correlation, the magnitude of the
    cross-correlation of the two analytic signals. It is the group delay of the pulse,
    weighted over its spectrum. The peak of the field cross-correlation would sit on a carrier
    lobe instead, up to a quarter carrier period away on a dispersive sample. Zero-padding and
    a parabola through the three highest points give sub-sample precision. The peak is searched
    within one pulse width of the delay between the two envelope peaks, with a warning when it
    lies on the edge. The returned peak times are the strongest field lobes (argmax, sample
    resolution), which callers use to place windows.

    Parameters
    ----------
    time : np.ndarray
        Time axis in (s), assumed uniformly spaced.
    ref_signal : np.ndarray
        Reference signal in (V).
    sam_signal : np.ndarray
        Sample signal in (V).
    pad_factor : int
        Zero-padding factor for cross-correlation (default 64).
        Effective time resolution becomes dt / pad_factor.

    Returns
    -------
    tuple[float, float, float]
        - delta_time: Sub-sample-precise group delay (sam - ref) in (s). Positive for n > 1.
        - ref_peak_time: Reference peak position in (s) (sample-quantized).
        - sam_peak_time: Sample peak position in (s) (sample-quantized).
    """
    # Argmax for peak positions (still needed by callers for window positioning)
    ref_peak_idx = np.argmax(np.abs(ref_signal))
    sam_peak_idx = np.argmax(np.abs(sam_signal))
    ref_peak_time = time[ref_peak_idx]
    sam_peak_time = time[sam_peak_idx]
    # The search is placed from the envelope peaks, a group delay like the result. The strongest
    # field lobes sit up to a quarter carrier period from them, more than a picosecond for a slow
    # pulse on a dispersive sample.
    dt_coarse = (time[np.argmax(np.abs(hilbert(sam_signal)))]
                 - time[np.argmax(np.abs(hilbert(ref_signal)))])

    # Cross-correlation with zero-padding for sub-sample delta_time
    dt = (time[-1] - time[0]) / (len(time) - 1)
    n_fft = len(ref_signal)

    S_ref = np.fft.rfft(ref_signal)
    S_sam = np.fft.rfft(sam_signal)

    # Cross-spectral density (full bandwidth)
    csd = S_sam * np.conj(S_ref)

    # Zero-padded inverse transform of the positive frequencies only: the cross-correlation of
    # the analytic signals, whose magnitude is the envelope of the field cross-correlation
    n_padded = n_fft * pad_factor
    one_sided = np.zeros(n_padded, dtype=complex)
    one_sided[: len(csd)] = csd
    one_sided[1 : len(csd)] *= 2
    xcorr = np.abs(np.fft.ifft(one_sided))
    dt_fine = dt / pad_factor
    t_xcorr = np.arange(n_padded) * dt_fine

    # Wrap: negative delays appear at the end
    half = n_padded // 2
    xcorr = np.roll(xcorr, half)
    t_xcorr = t_xcorr - t_xcorr[half]

    # Search near the coarse estimate, within one pulse width (FWHM) or one sample, whichever
    # is larger
    search_half = max(dt, measure_pulse_width(time, ref_signal))
    search = (t_xcorr >= dt_coarse - search_half) & (t_xcorr <= dt_coarse + search_half)
    if not np.any(search):
        warn(logger, "Xcorr search window empty, falling back to argmax delta_time.")
        return dt_coarse, ref_peak_time, sam_peak_time

    search_start = np.argmax(search)
    search_end = search_start + np.count_nonzero(search) - 1
    idx_peak = np.argmax(np.abs(xcorr[search])) + search_start
    if idx_peak in (search_start, search_end):
        warn(logger,
            "The cross-correlation maximum lies on the edge of the search, one pulse width "
            f"around {EngFormatter('s')(dt_coarse)}. The delay may be wrong."
        )

    # Parabolic refinement for sub-grid precision
    delta_time = t_xcorr[idx_peak]
    if 1 <= idx_peak <= len(xcorr) - 2:
        y0 = np.abs(xcorr[idx_peak - 1])
        y1 = np.abs(xcorr[idx_peak])
        y2 = np.abs(xcorr[idx_peak + 1])
        denom = 2 * (2 * y1 - y0 - y2)
        if abs(denom) > 1e-30:
            delta = (y0 - y2) / denom
            delta_time += delta * dt_fine

    return delta_time, ref_peak_time, sam_peak_time
