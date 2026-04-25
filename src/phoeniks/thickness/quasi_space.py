"""Quasi-space thickness extraction algorithm.

This module implements automatic thickness determination via Fabry-Perot
peak detection in quasi-space (FFT of transfer function magnitude).
"""

import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import get_window, find_peaks
from scipy.constants import c

from phoeniks.types import THzData, ThicknessResult
from phoeniks.thickness.bounds import calculate_physical_constraints
from phoeniks.utils.analytical import compute_initial_nk

logger = logging.getLogger(__name__)

# Threshold multiplier for initial peak detection (before SNR check)
# Value of 2 catches most real peaks while filtering noise
_PEAK_DETECTION_MULTIPLIER = 2.0

def _remove_baseline(frequency: np.ndarray,
                     magnitude: np.ndarray,
                     method: str = "polynomial",
                     poly_order: int = 4,
                     highpass_cutoff: float | None = None) -> np.ndarray:
    """Remove baseline from transfer function magnitude.

    Parameters
    ----------
    frequency : np.ndarray
        Frequency array in (Hz)
    magnitude : np.ndarray
        |H(omega)| magnitude array
    method : str
        "polynomial", "mean", or "highpass" (future).
        "polynomial" fits and subtracts a polynomial baseline (good for most samples).
        "mean" subtracts the mean value (better for thin high-n samples with few fringes).
    poly_order : int
        Polynomial order (only for method="polynomial")
    highpass_cutoff : float | None
        Cutoff frequency (only for method="highpass", future)

    Returns
    -------
    np.ndarray
        Baseline-corrected magnitude
    """
    if method == "polynomial":
        coeffs = np.polyfit(frequency, magnitude, poly_order)
        baseline = np.polyval(coeffs, frequency)
        return magnitude - baseline
    elif method == "mean":
        return magnitude - np.mean(magnitude)
    elif method == "highpass":
        raise NotImplementedError("Highpass baseline removal not yet implemented")
    else:
        raise ValueError(f"Unknown baseline removal method: {method}")


def _quasi_space_transform(frequency: np.ndarray,
                           magnitude_corrected: np.ndarray,
                           n_fft: int = 2 ** 20,
                           tukey_alpha: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
    """Transform baseline-corrected |H| to quasi-space via FFT.

    Parameters
    ----------
    frequency : np.ndarray
        Frequency array in (Hz)
    magnitude_corrected : np.ndarray
        Baseline-corrected magnitude
    n_fft : int
        FFT size (heavy zero-padding for resolution)
    tukey_alpha : float
        Shape parameter of the Tukey window (0 = rectangular, 1 = Hann).
        Default 0.1 tapers only 5% on each side, preserving nearly all fringes.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        - quasi_time: quasi-space axis in (s)
        - quasi_spectrum: magnitude of quasi-space transform
    """
    df = (frequency[-1] - frequency[0]) / (len(frequency) - 1)
    quasi_freq = np.fft.rfftfreq(n_fft, df)
    window = get_window(("tukey", tukey_alpha), len(magnitude_corrected))
    quasi_spectrum = np.fft.rfft(window * magnitude_corrected, n=n_fft)
    return quasi_freq, np.abs(quasi_spectrum)


def _apply_physical_window(quasi_time: np.ndarray,
                           quasi_spectrum: np.ndarray,
                           min_quasi_time: float,
                           max_quasi_time: float) -> np.ndarray:
    """Apply physical bounds as a window in quasi-space.

    Parameters
    ----------
    quasi_time : np.ndarray
        Quasi-space axis in (s)
    quasi_spectrum : np.ndarray
        Quasi-space spectrum magnitude
    min_quasi_time : float
        Lower bound from calculate_physical_constraints()
    max_quasi_time : float
        Upper bound from calculate_physical_constraints()

    Returns
    -------
    np.ndarray
        Windowed quasi-spectrum (zeros outside physical bounds)
    """
    window = np.ones_like(quasi_time)
    window[quasi_time < min_quasi_time] = 0
    window[quasi_time > max_quasi_time] = 0
    return quasi_spectrum * window


def _detect_fp_peak(quasi_time: np.ndarray,
                    windowed_spectrum: np.ndarray,
                    snr_threshold: float = 3.0) -> float | None:
    """Detect primary Fabry-Perot peak with SNR validation.

    Parameters
    ----------
    quasi_time : np.ndarray
        Quasi-space axis in (s), inverse of (Hz)
    windowed_spectrum : np.ndarray
        Windowed quasi-space spectrum
    snr_threshold : float
        Minimum ratio between strongest and second peak

    Returns
    -------
    float | None
        Peak position in (s), or None if detection failed
    """
    valid_spectrum = windowed_spectrum[windowed_spectrum > 0]
    if len(valid_spectrum) == 0:
        logger.warning("No valid spectrum data for peak detection.")
        return None

    threshold = _PEAK_DETECTION_MULTIPLIER * np.median(valid_spectrum)
    peaks, properties = find_peaks(windowed_spectrum, height=threshold)

    if len(peaks) == 0:
        logger.warning(f"No peaks found above detection threshold ({_PEAK_DETECTION_MULTIPLIER}x median).")
        return None
    if len(peaks) == 1:
        logger.info("Single peak detected - assuming it is valid.")
        return quasi_time[peaks[0]]

    # Multiple peaks: check SNR
    peak_amplitudes = windowed_spectrum[peaks]
    sorted_indices = np.argsort(peak_amplitudes)[::-1]
    largest_peak = peaks[sorted_indices[0]]
    second_peak = peaks[sorted_indices[1]]
    largest_amplitude = windowed_spectrum[largest_peak]
    second_amplitude = windowed_spectrum[second_peak]
    logger.info("Found multiple peaks.")
    logger.info(f"Peak amplitudes: {largest_amplitude:.3e} vs. {second_amplitude:.3e}")
    logger.info(f"SNR ratio: {largest_amplitude / second_amplitude:.2f} (threshold: {snr_threshold:.2f})")
    if largest_amplitude > snr_threshold * second_amplitude:
        return quasi_time[largest_peak]
    else:
        logger.warning("Insufficient SNR - multiple peaks with similar amplitudes")
        return None

def _direct_thickness(peak_quasi_time: float,
                      omega: np.ndarray,
                      H: np.ndarray,
                      freq_start: float,
                      freq_end: float,
                      delta_time: float,
                      pulse_width: float) -> tuple[float, float]:
    """Compute thickness directly from FSR and group delay (closed-form).

    Two branches:
    - Thin samples (delta_time < 2 * pulse_width): d = c/(2·FSR) − c·Δt
    - Normal samples: d = c/(2·FSR) + c·⟨Φ'⟩

    Parameters
    ----------
    peak_quasi_time : float
        Detected FP peak position in quasi-space (s)
    omega : np.ndarray
        Circular frequency in (rad/s)
    H : np.ndarray
        Complex transfer function
    freq_start : float
        Start frequency of usable band (Hz)
    freq_end : float
        End frequency of usable band (Hz)
    delta_time : float
        Peak-to-peak time delay between reference and sample (s)
    pulse_width : float
        FWHM of reference pulse (s)

    Returns
    -------
    tuple[float, float]
        - Thickness in (m)
        - Mean group index n_g
    """
    fsr = 1.0 / peak_quasi_time
    half_fsr_inv = c / (2.0 * fsr)  # = n_g · d

    if delta_time < 2.0 * pulse_width:
        # Thin sample: few FP fringes, Δt more reliable than ⟨Φ'⟩
        d = half_fsr_inv - c * delta_time
        logger.info(f"Direct thickness (thin-sample branch, Δt): {EngFormatter('m')(d)}")
    else:
        # Normal: extract group delay as slope of unwrapped phase via linear
        # least-squares fit, NOT mean-of-gradient. The phase has a small
        # Fabry-Perot ripple superimposed on the linear (n_g-1)*d/c slope; on
        # bands containing a non-integer number of FP cycles, mean-of-gradient
        # picks up a 1/N endpoint residual that biases the slope. Linear fit
        # projects phase onto an odd basis (omega - <omega>) so the bias scales
        # as 1/N^2 instead.
        frequency = omega / (2 * np.pi)
        freq_mask = (frequency > freq_start) & (frequency < freq_end)
        omega_sel = omega[freq_mask]
        phase = np.unwrap(np.angle(H[freq_mask]))
        slope, _intercept = np.polyfit(omega_sel, phase, 1)
        mean_group_delay = float(slope)
        d = half_fsr_inv + c * mean_group_delay
        logger.info(f"Direct thickness (group delay branch, ⟨Φ'⟩): {EngFormatter('m')(d)}")

    n_g_mean = c / (2.0 * fsr * d)
    logger.info(f"Mean group index: {n_g_mean:.3f}")
    return d, n_g_mean


# Legacy: equivalent to _direct_thickness(), kept for backwards compatibility
def _iterative_refinement(peak_quasi_time: float,
                          omega: np.ndarray,
                          H: np.ndarray,
                          freq_start: float,
                          freq_end: float,
                          d_initial: float,
                          d_tolerance: float = 1e-7,
                          max_iterations: int = 50) -> tuple[float, float]:
    """Iteratively refine thickness using d <-> n coupling.

    Parameters
    ----------
    peak_quasi_time: float
        Detected FP peak position in quasi-space (s)
    omega: np.ndarray
        Circular frequency in (rad/s)
    H: np.ndarray
        Complex transfer function
    freq_start: float
        Start frequency of high amplitude spectrum in (Hz)
    freq_end: float
        End frequency of high amplitude spectrum in (Hz)
    d_initial: float
        Starting thickness guess in (m)
    d_tolerance: float
        Convergence criterion in (m)
    max_iterations: int
        Maximum iteration count

    Returns
    -------
    tuple[float, float]
        - Final thickness in (m)
        - Mean refractive index from final iteration
    """
    # Initial refractive index estimate
    d = d_initial
    # The inverse of the peak location in quasi-space is nothing else than the fringe spacing
    # in frequency domain, also known as free spectral range (fsr)
    fringe_spacing = 1 / peak_quasi_time
    frequency = omega / (2 * np.pi)
    selected_frequency = (frequency > freq_start) & (frequency < freq_end)
    omega_sel = omega[selected_frequency]
    domega = omega_sel[1] - omega_sel[0]

    n, k, phase_offset = compute_initial_nk(omega,
                                            d,
                                            H,
                                            n_0=1,
                                            correct_phase=True,
                                            correct_phase_range=(freq_start, freq_end))
    n = n[selected_frequency]
    logger.debug(f"Initial mean value: {np.mean(n):.3f}, phase offset: {phase_offset} x 2pi.")
    # Iterative refinement using group index: FSR = c/(2·n_g·d), not c/(2·n·d)
    n_g = n + omega_sel * np.gradient(n, domega)
    d = c / (np.mean(n_g) * 2 * fringe_spacing)
    delta_d = np.inf
    iterations_done = 0
    for iterations_done in range(1, max_iterations + 1):
        if delta_d < d_tolerance:
            break
        n, _, _ = compute_initial_nk(omega,
                                     d,
                                     H,
                                     n_0=1,
                                     correct_phase=True,
                                     correct_phase_range=(freq_start, freq_end))
        n = n[selected_frequency]
        n_g = n + omega_sel * np.gradient(n, domega)
        d_old = np.copy(d)
        d = c / (np.mean(n_g) * 2 * fringe_spacing)
        delta_d = np.abs(d - d_old)
        logger.debug(f"Iteration {iterations_done}: d = {EngFormatter('m')(d)}, Δd = {EngFormatter('m')(delta_d)}.")

    logger.info(f"Final thickness: {EngFormatter('m')(d)} after {iterations_done} iterations.")
    logger.info(f"Final mean refractive index: {np.mean(n):.3f}.")
    return d, np.mean(n)


def extract_thickness_quasi_space(
        data: THzData,
        d_initial: float = 100e-6,
        d_tolerance: float = 1e-7,
        poly_order: int = 4,
        snr_threshold: float = 3.0,
        n_min: float = 1.3,
        n_max: float = 8.0,
        min_thickness: float | None = None,
        max_thickness: float | None = None,
        baseline_method: str = "polynomial",
        tukey_alpha: float = 0.1,
) -> THzData:
    """Extract sample thickness using quasi-space Fabry-Perot analysis.

    Parameters
    ----------
    data : THzData
        Data with windowed field populated (needs FFT results).
    d_initial : float
        Initial thickness guess in (m). Default 100 µm.
    d_tolerance : float
        Convergence tolerance in (m). Default 0.1 µm.
    poly_order : int
        Polynomial order for baseline removal. Default 4.
    snr_threshold : float
        Minimum SNR for peak detection. Default 3.0.
    n_min : float
        Minimum expected refractive index. Default 1.3.
    n_max : float
        Maximum expected refractive index. Default 5.0.
    min_thickness : float | None
        User constraint on minimum thickness in (m).
    max_thickness : float | None
        User constraint on maximum thickness in (m).
    baseline_method : str
        Baseline removal method: "polynomial" (default) or "mean".
        "mean" is better for thin high-n samples with few Fabry-Perot fringes.
    tukey_alpha : float
        Shape parameter of the Tukey window (0 = rectangular, 1 = Hann).
        Default 0.1 tapers only 5% on each side, preserving nearly all fringes.

    Returns
    -------
    THzData
        Data with thickness field populated

    Raises
    ------
    ValueError
        If required data fields are missing
    """
    # Validate input
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")

    # Extract arrays
    frequency = data.windowed.frequency
    omega = data.windowed.circular_frequency
    H = data.windowed.measured_transfer_function
    time = data.windowed.time
    ref_signal = data.windowed.ref_time_signal
    sam_signal = data.windowed.sam_time_signal

    # Step 1: Read out usable frequency band
    freq_start, freq_end = data.windowed.freq_range

    # Step 2: Calculate physical constraints for quasi-space window
    min_quasi_time, max_quasi_time, delta_time = calculate_physical_constraints(
        time, ref_signal, sam_signal,
        n_min=n_min, n_max=n_max,
        min_thickness=min_thickness, max_thickness=max_thickness
    )

    # Step 3: Prepare frequency-domain data (skip DC, select band)
    magnitude = np.abs(H)
    freq_mask = (frequency > freq_start) & (frequency < freq_end)
    freq_selected = frequency[freq_mask]
    magnitude_selected = magnitude[freq_mask]

    # Step 4: Remove baseline
    magnitude_corrected = _remove_baseline(freq_selected, magnitude_selected,
                                           method=baseline_method, poly_order=poly_order)

    # Step 5: Quasi-space transform
    quasi_time, quasi_spectrum = _quasi_space_transform(freq_selected, magnitude_corrected,
                                                        tukey_alpha=tukey_alpha)

    # Step 6: Apply physical window
    windowed_spectrum = _apply_physical_window(quasi_time, quasi_spectrum, min_quasi_time, max_quasi_time)

    # Step 7: Detect Fabry-Perot peak
    peak_quasi = _detect_fp_peak(quasi_time, windowed_spectrum, snr_threshold)
    if peak_quasi is None:
        logger.warning("Fabry-Pérot peak detection failed")
        return THzData(raw=data.raw,
                       cut=data.cut,
                       interpolated=data.interpolated,
                       echoes=data.echoes,
                       windowed=data.windowed,
                       thickness=ThicknessResult(value=np.nan, method="quasi_space"),
                       initial=data.initial,
                       optimized=data.optimized,
                       )

    # Step 8: Direct thickness from FSR and group delay
    if data.echoes is not None and data.echoes.debug is not None:
        pulse_width = data.echoes.debug.pulse_width
    else:
        # Fallback: estimate FWHM from reference pulse
        from scipy.signal import peak_widths
        ref_envelope = np.abs(ref_signal)
        peak_idx = np.argmax(ref_envelope)
        widths, _, _, _ = peak_widths(ref_envelope, [peak_idx], rel_height=0.5)
        dt = time[1] - time[0]
        pulse_width = widths[0] * dt

    d_final, n_g_mean = _direct_thickness(peak_quasi,
                                          omega,
                                          H,
                                          freq_start,
                                          freq_end,
                                          delta_time,
                                          pulse_width)

    # Step 9: Build result
    thickness_result = ThicknessResult(value=d_final, method="quasi_space")
    return THzData(
        raw=data.raw,
        cut=data.cut,
        interpolated=data.interpolated,
        echoes=data.echoes,
        windowed=data.windowed,
        thickness=thickness_result,
        initial=data.initial,
        optimized=data.optimized,
    )
