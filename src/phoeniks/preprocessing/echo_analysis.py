import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import hilbert, correlate
from scipy.optimize import minimize
from scipy.interpolate import CubicSpline
from scipy.constants import c

from ..types import THzData

logger = logging.getLogger(__name__)

def _measure_pulse_width(time: np.ndarray, signal: np.ndarray) -> float:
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

    threshold = 0.5 # FWHM
    dt = (time[-1] - time[0]) / (len(time) - 1)
    envelope = np.abs(hilbert(signal))
    env_squared = envelope ** 2
    R = correlate(env_squared, env_squared, mode='full')
    R = R / R.max()
    center_idx = len(R) // 2

    # Walk left from center: stop when rising OR below threshold
    left_idx = 0  # default if we reach the edge
    for i in range(center_idx, 0, -1):
        if R[i] < threshold or R[i - 1] > R[i]:
            left_idx = i
            break

    # Walk right from center: stop when rising OR below threshold
    right_idx = len(R) - 1  # default if we reach the edge
    for i in range(center_idx, len(R) - 1):
        if R[i] < threshold or R[i + 1] > R[i]:
            right_idx = i
            break
    width = (right_idx - left_idx) * dt
    if width <= 0:
        logger.warning("Pulse width detection failed. "
                       f"Using minimum width (1 sample = {EngFormatter('s')(dt)}).")
        return dt
    return width

def _residual_time_amplitude_scaled(params,
                                    cs_ref,
                                    sam_interp,
                                    general_time,
                                    main_pulse_mask,
                                    ref_time_min,
                                    ref_time_max):
    """Time in picoseconds, scale unitless."""
    time_shift_ps, scale = params
    time_shift = time_shift_ps * 1e-12  # Convert back to seconds

    shifted_time = general_time + time_shift
    ref_shifted = cs_ref(shifted_time)
    outside_range = (shifted_time < ref_time_min) | (shifted_time > ref_time_max)
    ref_shifted[outside_range] = np.nan
    diff = sam_interp - scale * ref_shifted
    diff[main_pulse_mask] = np.nan
    return np.nansum(diff ** 2)

def _extract_first_echo(envelope_window: np.ndarray, time_window: np.ndarray,
                        sam_peak_time: float, sam_peak_amplitude: float,
                        delta_time: float, ref_peak_amplitude: float,
                        snr_threshold: float = 5.0,
                        consistency_tolerance: float = 0.5) -> dict:
    """Detect first echo and extract optical constants if valid.

    Parameters
    ----------
    envelope_window: np.ndarray
        Windowed Hilbert envelope of the residual (sam - scaled*ref) in (V)
    time_window: np.ndarray
        Time array for the first echo search window in (s)
    sam_peak_time: float
        Location of the main pulse in sam in (s)
    sam_peak_amplitude: float
        Amplitude of the main pulse in sam in (V)
    delta_time: float
        Time difference between the main pulse in ref and sam in (s)
    ref_peak_amplitude: float
        Amplitude of the main pulse in ref in (V)
    snr_threshold: float
        Minimum SNR for echo detection
    consistency_tolerance: float
        Tolerance for physics consistency check (e.g., 0.5 means ratio must be in [0.5, 1.5])

    Returns
    -------
    dict
        Always contains:
            - has_echo: bool
            - reason: str (diagnostic message)
        If has_echo is True, also contains:
            - echo_time: float (s)
            - echo_amplitude: float (V)
            - n: float (refractive index)
            - d: float (thickness in m)
            - alpha: float (absorption coefficient in 1/m)
            - r_squared: float (Fresnel reflection coefficient squared)
            - expected_echo_spacing: float (s)
            - expected_next_echo_amplitude: float (V)
    """
    # Empty window check
    if len(envelope_window) == 0:
        return {'has_echo': False,
                'reason': "Window outside time range"}

    # Find peak in search window
    noise_floor = np.median(envelope_window)
    max_idx = np.argmax(envelope_window)
    max_amplitude = envelope_window[max_idx]
    max_time = time_window[max_idx]
    snr = max_amplitude / noise_floor

    logger.info(f"First echo window:\t{EngFormatter('s')(time_window[0])} to {EngFormatter('s')(time_window[-1])}")
    logger.debug(f"Noise floor:\t\t{noise_floor:.4f}")
    logger.debug(f"Max in window:\t\t{max_amplitude:.4f} at {EngFormatter('s')(max_time)}")
    logger.info(f"SNR:\t\t\t{snr:.1f}")

    # Check 1: SNR threshold
    if snr <= snr_threshold:
        return {'has_echo': False,
                'reason': f"SNR too low ({snr:.1f} <= {snr_threshold})"}

    # Check 2: Below main pulse amplitude
    if max_amplitude > sam_peak_amplitude:
        return {'has_echo': False,
                'reason': f"Peak {max_amplitude:.3f} exceeds main pulse {sam_peak_amplitude:.3f}"}

    # Derive optical constants from echo timing
    tau_echo = max_time - sam_peak_time
    n = tau_echo / (tau_echo - 2 * abs(delta_time))
    d = abs(delta_time) * c / (n - 1)
    r_squared = ((n - 1) / (n + 1)) ** 2

    # Estimate alpha from echo amplitude
    expected_echo_fresnel = sam_peak_amplitude * r_squared
    actual_ratio = max_amplitude / expected_echo_fresnel
    if 0 < actual_ratio < 1:
        alpha = -np.log(actual_ratio) / (2 * d)
    else:
        alpha = 0.0

    # Check 3: Physics consistency via transmission
    T_fresnel = 4 * n / (n + 1) ** 2
    predicted_sam = ref_peak_amplitude * T_fresnel * np.exp(-alpha * d)
    consistency_ratio = sam_peak_amplitude / predicted_sam

    logger.debug(f"Consistency check:\tmeasured/predicted = {consistency_ratio:.2f}")

    is_consistent = (1 - consistency_tolerance) <= consistency_ratio <= (1 + consistency_tolerance)
    if not is_consistent:
        return {'has_echo': False,
                'reason': f"Physics inconsistent (ratio={consistency_ratio:.2f}, "
                          f"expected {1-consistency_tolerance:.1f}-{1+consistency_tolerance:.1f})"}

    # Valid echo - compute remaining values and return
    expected_echo_spacing = 2 * n * d / c
    expected_next_echo_amplitude = max_amplitude * r_squared * np.exp(-2 * alpha * d)

    logger.info(f"Valid echo detected at {EngFormatter('s')(max_time)}")
    logger.info(f"Derived n={n:.3f}, d={d*1e6:.1f} µm, α={alpha/100:.1f} 1/cm")
    logger.debug(f"Expected echo spacing:\t{EngFormatter('s')(expected_echo_spacing)}")

    return {
        'has_echo': True,
        'reason': "Valid echo",
        'echo_time': max_time,
        'echo_amplitude': max_amplitude,
        'n': n,
        'd': d,
        'alpha': alpha,
        'r_squared': r_squared,
        'expected_echo_spacing': expected_echo_spacing,
        'expected_next_echo_amplitude': expected_next_echo_amplitude
    }

def _find_all_echoes(envelope: np.ndarray,
                     time: np.ndarray,
                     first_echo_time: float,
                     first_echo_amplitude: float,
                     expected_spacing: float,
                     pulse_width: float,
                     snr_threshold: float = 3.0,
                     max_echoes: int = 5) -> dict:
    """Find additional echoes using time-gating from first echo.
    Returns all echoes (including the first one).

    Parameters
    ----------
    envelope: np.ndarray
        Hilbert envelope of the residual (sam - scaled*ref) in (V)
    time: np.ndarray
        Time array covering the echo search region in (s)
    first_echo_time: float
        Location of the first echo in sam in (s)
    first_echo_amplitude: float
        Amplitude of the first echo in sam in (V)
    expected_spacing: float
        Time difference between subsequent echoes in sam in (s)
    pulse_width: float
        Width of the pulse in ref (assuming for all pulses and echoes same pulse width) in (s)
    snr_threshold: float
        Minimum SNR for echo detection
    max_echoes: int
        Maximum number of echoes to search for

    Returns
    -------
    dict
        - echo_times: np.ndarray (Time location of echoes)
        - echo_amplitudes: np.ndarray (Amplitudes of echoes)
        - n_echoes: int (Number of echoes)
        - rejected_peaks: list (Further information about rejected peaks)
    """
    echoes_t = [first_echo_time]
    echoes_a = [first_echo_amplitude]
    logger.debug(f"Echo 1: {EngFormatter('s')(first_echo_time)}, amplitude {first_echo_amplitude:.4f}")
    rejected_peaks = []

    noise_floor = np.median(envelope)
    current_amplitude = first_echo_amplitude

    for i in range(2, max_echoes + 1):
        expected_time = first_echo_time + (i - 1) * expected_spacing
        window_mask = ((time >= expected_time - pulse_width) &
                       (time <= expected_time + pulse_width))

        if not np.any(window_mask):
            rejected_peaks.append({
                'echo_num': i,
                'expected_time': expected_time,
                'time': None,
                'amplitude': None,
                'snr': None,
                'reason': 'outside time range'
            })
            break

        envelope_window = envelope[window_mask]
        time_window = time[window_mask]

        max_idx = np.argmax(envelope_window)
        max_amplitude = envelope_window[max_idx]
        max_time = time_window[max_idx]

        snr = max_amplitude / noise_floor

        # Check validity
        reason = None
        if snr < snr_threshold:
            reason = f'SNR too low ({snr:.1f} < {snr_threshold})'
        elif max_amplitude >= current_amplitude:
            reason = f'amplitude not decaying ({max_amplitude:.4f} >= {current_amplitude:.4f})'

        if reason:
            logger.debug(f"Echo {i}: Rejected at {EngFormatter('s')(max_time)} - {reason}")
            rejected_peaks.append({
                'echo_num': i,
                'expected_time': expected_time,
                'time': max_time,
                'amplitude': max_amplitude,
                'snr': snr,
                'reason': reason
            })
            break
        logger.debug(f"Echo {i}: {EngFormatter('s')(max_time)}, amplitude {max_amplitude:.4f}, SNR={snr:.1f}")
        echoes_t.append(max_time)
        echoes_a.append(max_amplitude)
        current_amplitude = max_amplitude

    return {
        'echo_times': np.array(echoes_t),
        'echo_amplitudes': np.array(echoes_a),
        'n_echoes': len(echoes_t),
        'rejected_peaks': rejected_peaks
    }


def analyze(data: THzData, mask_factor: float = 3, n_min: float = 1.3, n_max:float = 5.0, max_echoes: int = 5):
    time = data.interpolated.time
    ref = data.interpolated.ref_time_signal
    sam = data.interpolated.sam_time_signal

    pulse_width = _measure_pulse_width(time, ref)
    logger.info(f"Measured pulse width:\t{EngFormatter('s')(pulse_width)}.")
    sam_peak_amplitude = np.max(np.abs(sam))

    sam_peak_time = time[np.argmax(sam)]
    ref_peak_time = time[np.argmax(ref)]
    delta_time = ref_peak_time - sam_peak_time
    logger.info(f"Delta time between ref peak and sam peak is: {EngFormatter('s')(delta_time)}.")
    if delta_time < 0:
        logger.warning("Sample peak should come after reference peak (causality), "
                       "hence delta time should be positive.\n"
                       "Did you inverse the time axis?")
    # We extend the FWHM pulse width to mask also the wings of the main pulse in ref/sam.
    extended_margin = mask_factor * pulse_width / 2
    main_pulse_mask = (time >= sam_peak_time - extended_margin) & (time <= sam_peak_time + extended_margin)
    logger.info(f"Masked region:\t\t{EngFormatter('s')(sam_peak_time - extended_margin)} to "
                f"{EngFormatter('s')(sam_peak_time + extended_margin)}")
    # We have to scale the time axis from picosecond to second,
    # otherwise the optimizer cannot search for proper solutions
    initial_guess_scaled = np.array([delta_time * 1e12, 0.5])
    bounds_scaled = [(delta_time * 1e12 - pulse_width * 1e12,
                      delta_time * 1e12 + pulse_width * 1e12),
                     (0.1, 1.0)]
    cs_ref = CubicSpline(time, ref)
    opt_result = minimize(_residual_time_amplitude_scaled, initial_guess_scaled,
                      args=(cs_ref, sam, time, main_pulse_mask,
                            time.min(), time.max()),
                      method='L-BFGS-B', bounds=bounds_scaled)

    optimal_time_shift = opt_result.x[0] * 1e-12  # Convert back to seconds
    optimal_scale = opt_result.x[1]
    logger.info(f"Optimal time shift:\t\t{EngFormatter('s')(optimal_time_shift)}.")
    logger.info(f"Optimal scale:\t\t{optimal_scale:.3f}.")

    # Apply found shifts and scales onto new ref trace
    ref_shifted = cs_ref(time + optimal_time_shift)
    outside_range = (time + optimal_time_shift < time.min()) | \
                    (time + optimal_time_shift > time.max())
    ref_shifted[outside_range] = np.nan
    # Create noise suppressed sam trace, where echoes should be more clear and artifacts suppressed
    residual = sam - optimal_scale * ref_shifted
    residual_masked = residual.copy()
    residual_masked[main_pulse_mask] = np.nan
    # We can know from physical constraints and reasonable ranges of refractive index,
    # in which time window echoes should appear
    # First echo window (single echo)
    echo_factor_high_n = 2 * n_max / (n_max - 1)  # = 2.5 for n=5
    echo_factor_low_n = 2 * n_min / (n_min - 1)  # = 8.67 for n=1.3

    search_start = sam_peak_time + echo_factor_high_n * abs(delta_time)
    search_end_full = sam_peak_time + echo_factor_low_n * abs(delta_time) * max_echoes
    search_end_first = sam_peak_time + echo_factor_low_n * abs(delta_time)

    search_mask = (time >= search_start) & (time <= time.max())
    residual_search = np.nan_to_num(residual_masked[search_mask])
    time_search = time[search_mask]

    envelope_hilbert = np.abs(hilbert(residual_search))

    logger.info(f"\nSample main pulse amplitude: {sam_peak_amplitude:.4f}")
    ref_peak_amplitude = np.max(np.abs(ref))

    echo_result = _extract_first_echo(envelope_hilbert[(time >= search_start) & (time <= search_end_first)],
                        time[(time >= search_start) & (time <= search_end_first)],
                        sam_peak_time,
                        sam_peak_amplitude,
                        delta_time,
                        ref_peak_amplitude,
                        snr_threshold=5.0,
                        consistency_tolerance=0.5
                        )

    if echo_result["has_echo"]:
        all_echoes = _find_all_echoes(envelope_hilbert, time_search,
                                      echo_result['echo_time'], echo_result['echo_amplitude'],
                                      echo_result['expected_echo_spacing'],
                                      pulse_width, snr_threshold=3.0)
        logger.info(f"First echo at:\t{EngFormatter('s')(echo_result['echo_time'])}, amplitude: {echo_result['echo_amplitude']:.3f}")
        logger.info(f"Relative to main pulse:\t{100 * echo_result['echo_amplitude'] / sam_peak_amplitude:.1f}%")
        logger.info(f"Total echoes found: {all_echoes['n_echoes']}")
    else:
        all_echoes = None
        logger.info(f"No echo detected: {echo_result['reason']}")
    # TODO: Check return, reduce complexity
    return {
        'has_echo': echo_result['has_echo'],
        'n_echoes': all_echoes['n_echoes'] if all_echoes else 0,
        'last_echo_time': all_echoes['echo_times'][-1] if all_echoes else None,
        'window_end_suggestion': all_echoes['echo_times'][
                                     -1] + pulse_width if all_echoes else sam_peak_time + extended_margin,
        # Derived optical constants (if available)
        'n': echo_result.get('n'),
        'd': echo_result.get('d'),
        'alpha': echo_result.get('alpha'),
    }
