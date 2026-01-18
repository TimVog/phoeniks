import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.signal import correlate, get_window, hilbert

from ..types import THzData, InterpolatedData
from .echo_analysis import analyze_echoes

logger = logging.getLogger(__name__)


def calculate_window_parameters(window_start, window_end, t_rolloff=5e-12):
    """
    Calculate window parameters using measured pulse width.

    The 100% flat region spans:
        From (main_peak - margin) to either
             (main peak + margin)
             or
             (one of the detected echoes + margin)

    Parameters
    ----------
    window_start : float
        Start of the 100% amplitude of the window in (s)
    window_end : float
        End of the 100% amplitude of the window in (s)
    t_rolloff : float
        Roll-on/roll-off time in (s)

    Returns
    -------
    window_length : float
        Total window length (including roll-on/roll-off) in (s)
    alpha : float
        Tukey window alpha parameter
    """
    # 100% flat region length:
    flat_length = window_end - window_start

    # Total window: rolloff + flat + rolloff
    window_length = 2 * t_rolloff + flat_length

    # Tukey alpha: roll-on = alpha * W / 2 = t_rolloff
    # => alpha = 2 * t_rolloff / W
    alpha = 2 * t_rolloff / window_length

    return window_length, alpha


def _embed_window(time_axis: np.ndarray, start_time: float, tukey_window: np.ndarray) -> np.ndarray:
    """Place pre-computed tukey window at start_time with edge clipping."""
    start_idx = np.searchsorted(time_axis, start_time)
    n_points = len(tukey_window)

    # Calculate clipping
    clip_left = max(0, -start_idx)
    start_idx = max(0, start_idx)
    end_idx = min(len(time_axis), start_idx + n_points - clip_left)
    clip_right = n_points - clip_left - (end_idx - start_idx)

    window = np.zeros(len(time_axis))
    window[start_idx:end_idx] = tukey_window[clip_left:n_points - clip_right or None]
    return window


def window(data: THzData,
           auto_detect: bool = True,
           window_start: float | None = None,
           window_end: float | None = None,
           t_rolloff: float = 5e-12,
           **kwargs) -> THzData:
    """Apply window to interpolated time domain data.

    If auto_detect=True:
        - Calls analyze_echoes() to find window suggestions
    If auto_detect=False:
        - Uses provided window_start and window_end parameters

    Parameters
    ----------
    data : THzData
        Data with interpolated field populated
    auto_detect : bool
        If True, use analyze_echoes() to determine window bounds
    window_start : float | None
        Start of 100% region in (s), required if auto_detect=False
    window_end : float | None
        End of 100% region in (s), required if auto_detect=False
    t_rolloff : float
        Roll-off time in (s)
    **kwargs
        Passed to analyze_echoes() if auto_detect=True

    Returns
    -------
    THzData
        Data with windowed field populated
    """
    if data.interpolated is None:
        raise ValueError("Data must have 'interpolated' populated. Run interpolate() first.")

    if auto_detect:
        echo_result = analyze_echoes(data, **kwargs)
        window_start = echo_result["window_start_suggestion"]
        window_end = echo_result["window_end_suggestion"]
    else:
        if window_start is None:
            raise ValueError("'window_start' must be provided when 'auto_detect' is False.")
        if window_end is None:
            raise ValueError("'window_end' must be provided when 'auto_detect' is False.")

    time = data.interpolated.time

    # Calculate delta time between ref and sam main pulse
    sam_peak_idx = np.argmax(np.abs(data.interpolated.sam_time_signal))
    ref_peak_idx = np.argmax(np.abs(data.interpolated.ref_time_signal))
    roll_samples = ref_peak_idx - sam_peak_idx

    # Calculate window parameters
    _, alpha = calculate_window_parameters(window_start, window_end, t_rolloff)

    # Find indices for sam window (including roll-off)
    sam_window_start = window_start - t_rolloff
    start_idx = np.searchsorted(time, sam_window_start)
    stop_idx = np.searchsorted(time, window_end + t_rolloff)
    start_idx = max(0, start_idx)
    stop_idx = min(len(time), stop_idx)
    n_points = stop_idx - start_idx

    # Check if ref window would wrap around
    if start_idx < roll_samples:
        raise ValueError(
            f"Reference window would start before time axis. "
            f"Need {roll_samples} samples margin, but only {start_idx} available. "
            f"Reduce 't_rolloff' or extend time range to the left."
        )

    # Create sam window
    tukey_window = get_window(("tukey", alpha), n_points, fftbins=False)
    sam_window = np.zeros(len(time))
    sam_window[start_idx:stop_idx] = tukey_window

    # Create ref window by rolling left (earlier in time)
    ref_window = np.roll(sam_window, -roll_samples)

    logger.info(f"Window 100% region: {EngFormatter('s')(window_start)} to {EngFormatter('s')(window_end)}")
    logger.info(f"Window roll-off: {EngFormatter('s')(t_rolloff)}")

    windowed_data = InterpolatedData(
        time=time,
        ref_time_signal=data.interpolated.ref_time_signal * ref_window,
        sam_time_signal=data.interpolated.sam_time_signal * sam_window,
        frequency=None,
        circular_frequency=None,
        ref_spectrum=None,
        sam_spectrum=None,
        measured_transfer_function=None,
    )
    return THzData(
        raw=data.raw,
        cut=data.cut,
        interpolated=data.interpolated,
        windowed=windowed_data
    )