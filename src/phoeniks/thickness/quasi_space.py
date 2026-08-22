"""Quasi-space thickness extraction algorithm.

This module implements automatic thickness determination via Fabry-Perot
peak detection in quasi-space (FFT of transfer function magnitude).
"""

import logging
from dataclasses import replace

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.constants import c
from scipy.optimize import minimize
from scipy.signal import butter, find_peaks, get_window, sosfiltfilt

from ..extraction.optimization import OptimizationConfig, optimize_refractive_index
from ..types import ThicknessResult, THzData
from ..utils.analytical import compute_initial_nk, get_initial_refractive_index
from .bounds import calculate_physical_constraints

logger = logging.getLogger(__name__)

# Threshold multiplier for initial peak detection (before SNR check)
# Value of 2 catches most real peaks while filtering noise
_PEAK_DETECTION_MULTIPLIER = 2.0

def _remove_baseline(frequency: np.ndarray,
                     magnitude: np.ndarray,
                     method: str = "polynomial",
                     poly_order: int = 4,
                     min_quasi_time: float | None = None,
                     max_quasi_time: float | None = None,
                     bandpass_order: int = 4,
                     bandpass_edge_gain: float = 0.90) -> np.ndarray:
    """Remove baseline from transfer function magnitude.

    Parameters
    ----------
    frequency : np.ndarray
        Frequency array in (Hz)
    magnitude : np.ndarray
        |H(omega)| magnitude array
    method : str
        "bandpass" (default) or "polynomial".
        "bandpass" applies a Butterworth bandpass to |H(f)| whose -3dB edges are placed just
        outside the physical quasi-time gate, so the passband is flat across the gate and the low
        edge removes the slowly-varying baseline. Cutoffs derive from the n_g bounds (via
        min/max_quasi_time), so there is no arbitrary polynomial order; it falls back to
        "polynomial" if those bounds are missing or produce degenerate cutoffs.
        "polynomial" fits and subtracts a polynomial baseline (robust fallback).
    poly_order : int
        Polynomial order (only for method="polynomial").
    min_quasi_time, max_quasi_time : float | None
        Physical quasi-time gate bounds in (s) (only for method="bandpass").
    bandpass_order : int
        Butterworth order per edge (only for method="bandpass").
    bandpass_edge_gain : float
        Filter gain at the gate edges; sets how far outside the gate the -3dB points sit via
        r = ((1-g^2)/g^2)^(1/(2*order)). Default 0.90 (flat passband across the gate).

    Returns
    -------
    np.ndarray
        Baseline-corrected magnitude
    """
    def _polynomial():
        return magnitude - np.polyval(np.polyfit(frequency, magnitude, poly_order), frequency)

    if method == "polynomial":
        return _polynomial()
    elif method == "bandpass":
        if min_quasi_time is None or max_quasi_time is None:
            logger.warning("method='bandpass' needs min/max_quasi_time; falling back to polynomial.")
            return _polynomial()
        df = frequency[1] - frequency[0]
        g = bandpass_edge_gain
        r = ((1 - g ** 2) / g ** 2) ** (1 / (2 * bandpass_order))
        low_cut, high_cut = r * min_quasi_time, max_quasi_time / r
        nyquist = 0.5 / df
        high_cut = min(high_cut, 0.99 * nyquist)
        if not 0 < low_cut < high_cut < nyquist:
            logger.warning(f"bandpass cutoffs out of range (low={low_cut:.3e}, high={high_cut:.3e}, "
                           f"nyquist={nyquist:.3e} s); falling back to polynomial baseline.")
            return _polynomial()
        sos = butter(bandpass_order, [low_cut, high_cut], btype="bandpass", fs=1 / df, output="sos")
        return sosfiltfilt(sos, magnitude)
    else:
        raise ValueError(f"Unknown baseline removal method: {method}. Use 'bandpass' or 'polynomial'.")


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
                    snr_threshold: float = 3.0,
                    neighbor_exclusion: float = 0.15,
                    boundary_margin: float = 0.02) -> float | None:
    """Detect the primary Fabry-Perot peak with SNR validation.

    The strongest peak is the Fabry-Perot fundamental. It is accepted only if it stands clearly
    above any competing peak, so that an ambiguous spectrum (e.g. a spurious peak at a wrong
    quasi-time) is rejected rather than mis-read.

    The near-rectangular Tukey window in _quasi_space_transform gives each true peak a set of
    sidelobes at neighboring quasi-times. Those sidelobes are part of the fundamental, not
    competing peaks, so peaks within a fractional distance neighbor_exclusion of the fundamental
    are ignored when checking the SNR ratio. Only peaks at a genuinely different quasi-time count
    as competitors. Set neighbor_exclusion=0 to compare against every other peak (the plain
    strongest-vs-second-strongest test).

    Parameters
    ----------
    quasi_time : np.ndarray
        Quasi-space axis in (s), inverse of (Hz)
    windowed_spectrum : np.ndarray
        Windowed quasi-space spectrum
    snr_threshold : float
        Minimum ratio between the fundamental and the strongest competing peak
    neighbor_exclusion : float
        Fractional quasi-time half-width around the fundamental within which peaks are treated as
        its own sidelobes and excluded from the SNR check. Default 0.15 (+-15%).
    boundary_margin : float
        Reject the fundamental if it sits within this fractional distance of either edge of the
        physical quasi-time gate. Such a peak implies n_g at the bound (n_max at the low edge,
        n_min at the high edge), i.e. the real peak is outside the plausible n_g range - typically
        a filter/window edge artifact on an out-of-regime (too thick, no-fringe) sample. Default
        0.02. Set to 0 to disable.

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

    # Fundamental = strongest peak.
    largest_peak = peaks[np.argmax(windowed_spectrum[peaks])]
    tau0 = quasi_time[largest_peak]

    # Reject a fundamental pinned at the physical gate edge (implied n_g out of bounds; typically a
    # filter/window edge artifact on an out-of-regime, too-thick sample).
    nz = np.nonzero(windowed_spectrum)[0]
    lo, hi = quasi_time[nz[0]], quasi_time[nz[-1]]
    if hi > lo:
        frac = (tau0 - lo) / (hi - lo)
        if frac < boundary_margin or frac > 1 - boundary_margin:
            logger.warning("Fundamental peak sits at the physical quasi-time gate edge: rejecting "
                           "(implied n_g out of bounds. Likely a thick/no-fringe sample).")
            return None

    if len(peaks) == 1:
        logger.info("Single peak detected: assuming it is valid.")
        return tau0

    # Competitors = peaks outside the fundamental's sidelobe neighborhood.
    largest_amplitude = windowed_spectrum[largest_peak]
    is_competitor = (peaks != largest_peak) & (np.abs(quasi_time[peaks] / tau0 - 1) >= neighbor_exclusion)
    competitors = peaks[is_competitor]

    if len(competitors) == 0:
        logger.info("Only sidelobes accompany the fundamental: assuming it is valid.")
        return tau0

    second_amplitude = np.max(windowed_spectrum[competitors])
    logger.info("Found multiple peaks.")
    logger.info(f"Fundamental vs. strongest competitor: {largest_amplitude:.3e} vs. {second_amplitude:.3e}")
    logger.info(f"SNR ratio: {largest_amplitude / second_amplitude:.2f} (threshold: {snr_threshold:.2f})")
    if largest_amplitude > snr_threshold * second_amplitude:
        return tau0
    else:
        logger.warning("Insufficient SNR: a competing peak outside the fundamental's sidelobes is comparable")
        return None

def _direct_thickness(peak_quasi_time: float,
                      omega: np.ndarray,
                      H: np.ndarray,
                      freq_start: float,
                      freq_end: float,
                      delta_time: float) -> tuple[float, float]:
    """Compute thickness from the FSR and cross-correlation group delay (closed-form).

    d = c/(2*FSR) - c*delta_time, where c/(2*FSR) equals n_g*d from the Fabry-Perot
    round-trip peak and delta_time is the group delay. The phase-slope group delay is
    also computed as a cross-check and logged when it disagrees.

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
        Group delay between reference and sample (s), from cross-correlation

    Returns
    -------
    tuple[float, float]
        Thickness in (m) and mean group index n_g
    """
    fsr = 1.0 / peak_quasi_time
    half_fsr_inv = c / (2.0 * fsr)  # = n_g * d, from the FP round-trip peak

    # d is a difference of two comparable terms, so it is sensitive to the group-delay estimate
    # (n_g-1)*d/c. The cross-correlation delay (delta_time, from utils.signal.find_time_delay) is
    # used because the phase slope tends to under-read the group delay on absorptive or dispersive
    # samples, which biases d high, while the two agree on low-loss samples.
    d = half_fsr_inv - c * delta_time

    # Cross-check with the phase-slope group delay. A large disagreement flags an absorptive or
    # dispersive sample, where the phase slope is less reliable.
    frequency = omega / (2 * np.pi)
    freq_mask = (frequency > freq_start) & (frequency < freq_end)
    slope, _intercept = np.polyfit(omega[freq_mask], np.unwrap(np.angle(H[freq_mask])), 1)
    d_phase = half_fsr_inv + c * float(slope)
    if d != 0 and abs(d_phase / d - 1) > 0.01:
        logger.info(f"Group-delay cross-check: xcorr d={EngFormatter('m')(d)}, phase-slope "
                    f"d={EngFormatter('m')(d_phase)} ({100*(d_phase/d-1):+.1f}%), possible absorptive/dispersive sample")

    n_g_mean = c / (2.0 * fsr * d)
    logger.info(f"Direct thickness (xcorr group delay): {EngFormatter('m')(d)}, n_g={n_g_mean:.3f}")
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
        baseline_method: str = "bandpass",
        tukey_alpha: float = 0.1,
        neighbor_exclusion: float = 0.15,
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
        Baseline removal method: "bandpass" (default) or "polynomial".
        "bandpass" removes the baseline with a Butterworth bandpass whose edges are derived from
        the n_g bounds (no arbitrary polynomial order); numerically equivalent to "polynomial",
        which remains as a robust fallback.
    tukey_alpha : float
        Shape parameter of the Tukey window (0 = rectangular, 1 = Hann).
        Default 0.1 tapers only 5% on each side, preserving nearly all fringes.
    neighbor_exclusion : float
        Fractional quasi-time half-width around the detected fundamental within which peaks are
        treated as its own window sidelobes and excluded from the SNR check. Default 0.15 (+-15%).
        Set to 0 to compare the fundamental against every other peak.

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

    # Step 2: Calculate physical constraints for quasi-space window.
    # If the record length cannot hold the echo of even the least-thick interpretation, the n
    # bounds cross (the sample is too thick for this measurement). Fail early with a NaN thickness
    # rather than raise, so a batch run reports the sample as unresolved instead of aborting.
    try:
        min_quasi_time, max_quasi_time, delta_time = calculate_physical_constraints(
            time, ref_signal, sam_signal,
            n_min=n_min, n_max=n_max,
            min_thickness=min_thickness, max_thickness=max_thickness
        )
    except ValueError as exc:
        logger.warning(f"Physical constraints inconsistent, the sample is likely too thick for the "
                       f"recorded time window ({exc}). Returning NaN thickness.")
        # TODO(replace-migration): collapse to `return replace(data, thickness=ThicknessResult(value=np.nan, method="quasi_space"))`
        return THzData(raw=data.raw,
                       cut=data.cut,
                       interpolated=data.interpolated,
                       echoes=data.echoes,
                       windowed=data.windowed,
                       thickness=ThicknessResult(value=np.nan, method="quasi_space"),
                       initial=data.initial,
                       optimized=data.optimized,
                       )

    # Step 3: Prepare frequency-domain data (skip DC, select band)
    magnitude = np.abs(H)
    freq_mask = (frequency > freq_start) & (frequency < freq_end)
    freq_selected = frequency[freq_mask]
    magnitude_selected = magnitude[freq_mask]

    # Step 4: Remove baseline
    magnitude_corrected = _remove_baseline(freq_selected, magnitude_selected,
                                           method=baseline_method, poly_order=poly_order,
                                           min_quasi_time=min_quasi_time, max_quasi_time=max_quasi_time)

    # Step 5: Quasi-space transform
    quasi_time, quasi_spectrum = _quasi_space_transform(freq_selected, magnitude_corrected,
                                                        tukey_alpha=tukey_alpha)

    # Step 6: Apply physical window
    windowed_spectrum = _apply_physical_window(quasi_time, quasi_spectrum, min_quasi_time, max_quasi_time)

    # Step 7: Detect Fabry-Perot peak
    peak_quasi = _detect_fp_peak(quasi_time, windowed_spectrum, snr_threshold, neighbor_exclusion)
    if peak_quasi is None:
        logger.warning("Fabry-Pérot peak detection failed")
        # TODO(replace-migration): collapse to `return replace(data, thickness=ThicknessResult(value=np.nan, method="quasi_space"))`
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
    d_final, n_g_mean = _direct_thickness(peak_quasi,
                                          omega,
                                          H,
                                          freq_start,
                                          freq_end,
                                          delta_time)

    # Step 9: Build result
    thickness_result = ThicknessResult(value=d_final, method="quasi_space")
    # TODO(replace-migration): collapse to `return replace(data, thickness=thickness_result)`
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


def _qs_fp_peak(y: np.ndarray,
                freq: np.ndarray,
                d_trial: float,
                n_lit: float,
                qs_pad: int = 2 ** 16) -> float:
    """
    Amplitude of the Fabry-Perot peak in the quasi-space of a material parameter.

    A linear baseline is removed from y(f), the residual is transformed into
    quasi-space (rFFT over frequency, zero-padded to qs_pad), and the peak amplitude
    is read out in a +-10% window around the expected round-trip delay
    tau_fp = 2 * n_lit * d_trial / c. At the correct thickness the residual FP
    oscillation vanishes, so this amplitude is minimal.

    The observable y may be the refractive index, the extinction coefficient or the
    absorption coefficient. Scheller transforms the material parameter directly; the
    linear detrend applied here removes the constant offset and the smooth dispersion
    slope so their spectral leakage does not reach the FP search window. A first-order
    fit cannot absorb an oscillation, so the FP ripple is left intact.

    Parameters
    ----------
    y: np.ndarray
        Material parameter (n, k or alpha) over the (already masked) frequency range.
        NaNs are dropped.
    freq: np.ndarray
        Frequency axis in (Hz) matching y (already masked).
    d_trial: float
        Trial thickness in (m), sets the expected FP delay.
    n_lit: float
        Literature refractive index used to locate the expected FP delay.
    qs_pad: int
        Zero-padded length of the rFFT. Default 2**16.

    Returns
    -------
    float
        Peak amplitude in the FP search window. Returns np.inf if fewer than 10 valid
        points remain or the window falls outside the quasi-space axis.
    """
    valid = ~np.isnan(y)
    if np.sum(valid) < 10:
        return np.inf
    y_valid = y[valid]
    f = freq[valid]
    coeffs = np.polyfit(f, y_valid, 1)
    y_detrended = y_valid - np.polyval(coeffs, f)
    df = f[1] - f[0]
    qs_amp = np.abs(np.fft.rfft(y_detrended, n=qs_pad))
    tau = np.fft.rfftfreq(qs_pad, d=df)
    tau_fp = 2 * n_lit * d_trial / c
    search = (tau >= tau_fp * 0.9) & (tau <= tau_fp * 1.1)
    if not np.any(search):
        return np.inf
    return np.max(qs_amp[search])


def qs_scheller(data: THzData,
                d_guess: float,
                n_lit: float,
                observable: str = "n",
                freq_range: tuple[float, float] = (0.2e12, 2.0e12),
                n_min: float = 1.3,
                n_max: float = 8.0,
                search_range: float = 0.30,
                qs_pad: int = 2 ** 16,
                rhobeg_frac: float = 0.02,
                maxiter: int = 60,
                config: OptimizationConfig | None = None,
                ) -> THzData:
    """
    Scheller quasi-space thickness extraction. A wrong thickness leaves a residual
    Fabry-Perot oscillation in the extracted material parameter. Transforming that
    parameter into quasi-space concentrates the oscillation into a peak at the round-trip
    delay tau_fp = 2 * n_lit * d / c; the correct thickness minimizes its amplitude.
    COBYLA searches d_guess * (1 +- search_range) for the minimum.

    The observable can be the refractive index, the extinction coefficient or the
    absorption coefficient. Scheller recommends the refractive index, as it is less
    sensitive to amplitude fluctuations, so it is the default here.

    Like the tv_* methods it targets the residual FP ripple left by a wrong thickness, but
    Scheller scores that ripple in the quasi-space of a single material parameter at a
    single, thickness-predicted delay rather than via a broadband total variation of n and
    k. Distinct from extract_thickness_quasi_space, which locates the FP peak in the
    quasi-space of the transfer-function magnitude rather than an extracted parameter.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated (needs FFT results and freq_range).
    d_guess: float
        Initial thickness guess in (m); also the centre of the COBYLA search interval.
    n_lit: float
        Literature refractive index, used to locate the expected FP delay in quasi-space.
    observable: str
        Material parameter transformed into quasi-space: "n" (refractive index, default),
        "k" (extinction coefficient) or "alpha" (absorption coefficient). Scheller
        recommends the refractive index as it is less sensitive to amplitude fluctuations.
    freq_range: tuple[float, float]
        Evaluation band in (Hz). Intersected with the detected usable band
        (data.windowed.freq_range). Default (0.2, 2.0) THz.
    n_min: float
        Minimum expected refractive index (n optimization bound). Default 1.3.
    n_max: float
        Maximum expected refractive index (n optimization bound). Default 8.0.
    search_range: float
        Fractional search range around d_guess. COBYLA searches d_guess * (1 +- search_range).
        Default 0.30 (+-30%). An optimum landing on the interval edge is treated as a failure.
    qs_pad: int
        Zero-padded length of the quasi-space rFFT. Default 2**16.
    rhobeg_frac: float
        COBYLA initial step as a fraction of d_guess. Default 0.02.
    maxiter: int
        Maximum COBYLA iterations. Default 60.
    config: OptimizationConfig | None
        n,k optimization settings used at each trial thickness. Default None builds a
        duvillaret/TNC config with n_bounds=(n_min, n_max), k_bounds=(-0.05, 1.0), freq_step=2.

    Returns
    -------
    THzData
        Data with thickness field populated (value=np.nan if the search failed or hit a boundary).

    Citation
    --------
    M. Scheller, C. Jansen, and M. Koch,
    "Analyzing sub-100-um samples with transmission terahertz time domain spectroscopy,"
    Opt. Commun. 282, 1304-1306 (2009). https://doi.org/10.1016/j.optcom.2008.12.061
    """
    # Validate input
    if data.windowed is None or data.windowed.measured_transfer_function is None:
        raise ValueError("Data must have FFT computed. Run calculate_fft() first.")
    if data.windowed.freq_range is None:
        raise ValueError("Data missing freq_range. Run calculate_fft() first.")
    valid_observables = ("n", "k", "alpha")
    if observable not in valid_observables:
        raise ValueError(f"observable must be one of {valid_observables}, got {observable!r}.")

    # Restrict evaluation band to the intersection with the detected usable band
    f_start_det, f_stop_det = data.windowed.freq_range
    f_lo = max(f_start_det, freq_range[0])
    f_hi = min(f_stop_det, freq_range[1])
    data_sch = replace(data, windowed=replace(data.windowed, freq_range=(f_lo, f_hi)))

    if config is None:
        config = OptimizationConfig(
            error_function="duvillaret",
            optimizer="TNC",
            n_bounds=(n_min, n_max),
            k_bounds=(-0.05, 1.0),
            freq_step=2,
        )

    def objective(x):
        d_val = float(np.ravel(x)[0])
        if d_val <= 0:
            return 1e10
        try:
            data_d = replace(data_sch, thickness=ThicknessResult(value=d_val, method="qs_scheller"))
            data_d = get_initial_refractive_index(data_d)
            # TODO(perf): optimize_refractive_index rebuilds the PathBuilder and re-runs sympy
            # diff+lambdify on EVERY COBYLA trial-d (~15-60 rebuilds per search). oe_thickness avoids
            # this by building H/dH ONCE with the parametric d_solve symbol and passing d as a runtime
            # arg. Refactor qs_scheller to the same build-once pattern (and reuse _optimize_nk_loop with
            # transfer_function_dn) to drop the per-trial-d symbolic cost. Not per-frequency (that is
            # already cached); milliseconds each, but free to remove.
            data_d = optimize_refractive_index(data_d, config=config)
            freq = data_d.windowed.frequency
            fmask = (freq >= f_lo) & (freq <= f_hi)
            y_obs = getattr(data_d.optimized, observable)
            return _qs_fp_peak(y_obs[fmask], freq[fmask], d_val, n_lit, qs_pad)
        except Exception:
            return 1e10

    d_min = d_guess * (1 - search_range)
    d_max = d_guess * (1 + search_range)
    result = minimize(
        objective,
        x0=np.array([d_guess]),
        method="COBYLA",
        constraints=[
            {"type": "ineq", "fun": lambda x: x[0] - d_min},
            {"type": "ineq", "fun": lambda x: d_max - x[0]},
        ],
        options={"rhobeg": d_guess * rhobeg_frac, "maxiter": maxiter, "catol": 1e-12},
    )
    d_final = result.x[0]
    # An optimum resting on the search boundary means the true minimum is outside the bracket (or absent).
    # Report a failure rather than a boundary-pinned thickness.
    at_boundary = (d_final >= d_max - 0.01 * search_range * d_guess or
                   d_final <= d_min + 0.01 * search_range * d_guess)

    if result.success and not at_boundary:
        logger.info(f"Found solution with qs_scheller. "
                    f"Initial: {EngFormatter('m')(d_guess)}, Optimized: {EngFormatter('m')(d_final)}")
        thickness_result = ThicknessResult(value=d_final, method="qs_scheller")
    else:
        reason = "hit search boundary" if at_boundary else "optimizer did not converge"
        logger.warning(f"Finding thickness with qs_scheller failed ({reason}). "
                       f"Initial guess was: {EngFormatter('m')(d_guess)}")
        thickness_result = ThicknessResult(value=np.nan, method="qs_scheller")

    return replace(data, thickness=thickness_result)
