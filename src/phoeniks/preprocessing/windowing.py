import numpy as np
from scipy.constants import c
from scipy.signal import correlate, get_window, hilbert
from src.phoeniks.types import THzData


def compute_envelope(signal):
    """Compute envelope using Hilbert transform: env(t) = |Hilbert(E)|"""
    analytic = hilbert(signal)
    return np.abs(analytic)


def compute_autocorrelation(signal, dt):
    """
    Compute normalized autocorrelation.

    Returns
    -------
    tau : array
        Lag axis (centered at 0)
    autocorr : array
        Normalized autocorrelation (peak = 1 at tau = 0)
    """
    autocorr = correlate(signal, signal, mode="full")
    autocorr = autocorr / autocorr.max()
    n = len(signal)
    tau = np.arange(-(n - 1), n) * dt
    return tau, autocorr


def find_width_at_threshold(tau, autocorr, threshold=0.1):
    """
    Find the width of autocorrelation at a given threshold.

    Returns
    -------
    width : float
        Full width at the threshold level
    left_time, right_time : float
        Boundary times where R crosses threshold
    """
    zero_idx = len(tau) // 2

    # Left side (work outward from center)
    left_region = autocorr[: zero_idx + 1][::-1]
    tau_left = tau[: zero_idx + 1][::-1]

    left_cross_idx = np.where(left_region < threshold)[0]
    if len(left_cross_idx) > 0:
        idx = left_cross_idx[0]
        if idx > 0:
            # Linear interpolation for precise crossing
            x1, x2 = tau_left[idx - 1], tau_left[idx]
            y1, y2 = left_region[idx - 1], left_region[idx]
            left_time = x1 + (threshold - y1) * (x2 - x1) / (y2 - y1)
        else:
            left_time = tau_left[idx]
    else:
        left_time = tau[0]

    # Right side
    right_region = autocorr[zero_idx:]
    tau_right = tau[zero_idx:]

    right_cross_idx = np.where(right_region < threshold)[0]
    if len(right_cross_idx) > 0:
        idx = right_cross_idx[0]
        if idx > 0:
            x1, x2 = tau_right[idx - 1], tau_right[idx]
            y1, y2 = right_region[idx - 1], right_region[idx]
            right_time = x1 + (threshold - y1) * (x2 - x1) / (y2 - y1)
        else:
            right_time = tau_right[idx]
    else:
        right_time = tau[-1]

    width = right_time - left_time
    return width, left_time, right_time


def measure_pulse_width(time, signal, threshold=0.1):
    """
    Measure pulse width using envelope² autocorrelation.

    Parameters
    ----------
    time : array
        Time axis [s]
    signal : array
        Electric field signal
    threshold : float
        Threshold level for width measurement (default 0.1 = 10%)

    Returns
    -------
    width : float
        Full width at threshold [s]
    tau : array
        Autocorrelation lag axis
    autocorr : array
        Normalized envelope² autocorrelation
    """
    dt = time[1] - time[0]

    # Compute envelope and square it
    envelope = compute_envelope(signal)
    env_squared = envelope**2

    # Autocorrelation of envelope²
    tau, autocorr = compute_autocorrelation(env_squared, dt)

    # Measure width
    width, _, _ = find_width_at_threshold(tau, autocorr, threshold)

    return width, tau, autocorr


def calculate_window_parameters(thickness_m, pulse_width, n=1.5, t_rolloff=5e-12):
    """
    Calculate window parameters using measured pulse width.

    The 100% flat region spans:
        [main_peak - pulse_width/2, E1_peak + pulse_width/2]

    Parameters
    ----------
    thickness_m : float
        Sample thickness [m]
    pulse_width : float
        Measured pulse width at 10% level [s]
    n : float
        Refractive index estimate
    t_rolloff : float
        Roll-on/roll-off time [s]

    Returns
    -------
    window_length : float
        Total window length [s]
    tau_fp : float
        Fabry-Perot echo spacing [s]
    alpha : float
        Tukey window alpha parameter
    margin : float
        Pulse margin = pulse_width / 2 [s]
    """
    tau_fp = 2 * n * thickness_m / c
    margin = pulse_width / 2

    # 100% flat region length: from (peak - margin) to (E1 + margin) = tau_fp + 2*margin
    flat_length = tau_fp + 2 * margin

    # Total window: rolloff + flat + rolloff
    window_length = 2 * t_rolloff + flat_length

    # Tukey alpha: roll-on = alpha * W / 2 = t_rolloff
    # => alpha = 2 * t_rolloff / W
    alpha = 2 * t_rolloff / window_length

    return window_length, tau_fp, alpha, margin


def create_window_array(time_axis, peak_time, window_length, alpha, margin, t_rolloff):
    """
    Create a Tukey window array aligned to the time axis.

    The window is positioned so that:
    - 100% region starts at: peak_time - margin
    - 100% region ends at: peak_time + tau_fp + margin (where E1 is)

    Parameters
    ----------
    time_axis : ndarray
        Full time axis [s]
    peak_time : float
        Time of main pulse peak [s]
    window_length : float
        Total window length [s]
    alpha : float
        Tukey window parameter
    margin : float
        Pulse half-width margin [s]
    t_rolloff : float
        Roll-on time [s]

    Returns
    -------
    window : ndarray
        Window function (same length as time_axis)
    start_idx, stop_idx : int
        Window boundary indices
    flat_start_time, flat_stop_time : float
        Times where 100% region starts/ends
    """
    # Window starts at: peak - margin - rolloff
    t_start = peak_time - margin - t_rolloff
    t_stop = t_start + window_length

    # Find indices
    start_idx = np.searchsorted(time_axis, t_start)
    stop_idx = np.searchsorted(time_axis, t_stop)

    # Clamp to array bounds
    start_idx = max(0, start_idx)
    stop_idx = min(len(time_axis), stop_idx)

    n_points = stop_idx - start_idx

    if n_points < 2:
        window = np.zeros(len(time_axis))
        return window, start_idx, stop_idx, t_start + t_rolloff, t_stop - t_rolloff

    # Create Tukey window
    tukey_window = get_window(("tukey", alpha), n_points, fftbins=False)

    # Embed in full-length array
    window = np.zeros(len(time_axis))
    window[start_idx:stop_idx] = tukey_window

    # Calculate where 100% region is
    flat_start_time = t_start + t_rolloff
    flat_stop_time = t_stop - t_rolloff

    return window, start_idx, stop_idx, flat_start_time, flat_stop_time


def window(data: THzData, t_rolloff: float = 5e-12) -> THzData:
    create_window_array(data.cut.ref_time, data.cut.ref_signal, t_rolloff)
