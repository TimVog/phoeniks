import logging

import numpy as np
from scipy.constants import c
from scipy.optimize import minimize
from scipy.signal import correlate, find_peaks, hilbert

from ..types import N_AIR, EchoAnalysisDebug, EchoAnalysisResult, THzData
from ..utils.signal import find_time_delay, measure_pulse_width
from ..utils.stage_warnings import stage
from ..utils.units import eng

logger = logging.getLogger(__name__)


def first_echo_delay(delay: float, n: float, n_ambient: float = N_AIR) -> float:
    """How long after the main pulse the first echo arrives, in (s), behind a slab of index n
    that delays the main pulse by delay against the reference. The echo takes the round trip
    2 n d / c, and delay = (n - n_ambient) d / c, so it follows 2 n delay / (n - n_ambient)
    later."""
    return 2 * n * delay / (n - n_ambient)


def _broadened_reference(params, ref_spectrum, freq, n_time):
    """The reference shifted, scaled and convolved with a Gaussian, on the time grid.

    The Gaussian stands for the low-pass the sample applies to the pulse: an absorption that
    grows with frequency broadens the transmitted pulse, and for an absorption growing as f^2
    the amplitude transmission is exactly a Gaussian in frequency. The same broadening applies
    to every satellite the reference carries, so they cancel along with the main pulse.

    Parameters
    ----------
    params: tuple[float, float, float]
        Time shift in (ps), amplitude scale (unitless) and variance of the Gaussian in (ps^2).
        The shifted reference is ref(t + time_shift)
    ref_spectrum: np.ndarray
        rfft of the reference, zero-padded to twice its length so a shift does not wrap around
    freq: np.ndarray
        Frequencies of ref_spectrum in (Hz)
    n_time: int
        Length of the time grid

    Returns
    -------
    np.ndarray
        The model of the transmitted reference in (V)
    """
    time_shift_ps, scale, variance_ps2 = params
    kernel = np.exp(-2 * (np.pi * freq) ** 2 * variance_ps2 * 1e-24)
    shift = np.exp(2j * np.pi * freq * time_shift_ps * 1e-12)
    n_padded = 2 * (len(ref_spectrum) - 1)
    return np.fft.irfft(ref_spectrum * scale * kernel * shift, n_padded)[:n_time]


def _main_pulse_misfit(params, ref_spectrum, freq, sam, main_pulse_mask):
    """Squared difference between the sample and the broadened reference within the main pulse.

    Parameters
    ----------
    params: tuple[float, float, float]
        See _broadened_reference
    ref_spectrum, freq:
        See _broadened_reference
    sam: np.ndarray
        Sample trace in (V)
    main_pulse_mask: np.ndarray
        Array of (bool) marking the main pulse (including wings), the only region the fit compares.
        The reference is a copy of the transmitted main pulse there, while elsewhere the sample
        holds echoes that a fit would try to cancel

    Returns
    -------
    float
        The squared difference relative to the sample's own energy in the main pulse, so the
        optimizer's tolerances mean the same in any unit of the amplitude
    """
    model = _broadened_reference(params, ref_spectrum, freq, len(sam))
    diff = sam[main_pulse_mask] - model[main_pulse_mask]
    return np.sum(diff**2) / np.sum(sam[main_pulse_mask] ** 2)


def _absorption_at_peak(sam, main_pulse_mask, dt, variance, echo_amplitude, n, d, n_ambient):
    """Power absorption coefficient at the main pulse's spectral peak, from the echo and the
    broadening the reference fit found.

    The fit models the sample's effect on the pulse over one pass d as a Gaussian in frequency,
    exp(-2 pi^2 f^2 v) on the field, which is an absorption growing as f^2:
    alpha(f) = 4 pi^2 f^2 v / d in power. The echo has traveled 2d further, so it is compared
    with the main pulse broadened by 2v: what it lost beyond r^2 and that broadening is a part
    flat in frequency. Without broadening this is the plain ratio of echo to main pulse.

    Parameters
    ----------
    sam: np.ndarray
        Sample trace in (V)
    main_pulse_mask: np.ndarray
        Array of (bool) marking the main pulse
    dt: float
        Time step in (s)
    variance: float
        Variance of the fitted Gaussian in (s^2)
    echo_amplitude: float
        Envelope peak of the first echo in the residual in (V)
    n: float
        Index from the echo timing
    d: float
        Thickness from the echo timing in (m)

    Returns
    -------
    tuple[float, float]
        Power absorption coefficient in (1/m) and the frequency it holds for in (Hz), the main
        pulse's spectral peak rounded to 0.1 THz
    """
    main = np.where(main_pulse_mask, sam, 0.0)
    n_padded = 2 * len(sam)
    freq = np.fft.rfftfreq(n_padded, dt)
    spectrum = np.fft.rfft(main, n_padded)
    peak_frequency = freq[1 + np.argmax(np.abs(spectrum[1:]))]
    peak_frequency = max(round(peak_frequency / 1e11), 1) * 1e11

    broadened = np.fft.irfft(spectrum * np.exp(-2 * (np.pi * freq) ** 2 * 2 * variance), n_padded)
    broadened_peak = np.max(np.abs(hilbert(broadened[:len(sam)])))
    r_squared = ((n - n_ambient) / (n + n_ambient)) ** 2
    ratio = echo_amplitude / (r_squared * broadened_peak)
    alpha_flat = -np.log(ratio) / d if 0 < ratio < 1 else 0.0
    alpha_broadening = 4 * np.pi**2 * peak_frequency**2 * variance / d
    return alpha_flat + alpha_broadening, peak_frequency


def _echo_template(main_model, main_pulse_mask, variance, passes, dt):
    """The expected shape of an echo: the fitted main pulse, broadened by `passes` more passes.

    The reference fit models one pass through the sample as a Gaussian of variance v in
    frequency. Echo k crosses the sample 2k more times than the main pulse, so its shape is the
    main pulse convolved with that Gaussian 2k more times, a variance of 2k v. The template spans
    the main pulse range, the same range the fit compared.

    Parameters
    ----------
    main_model: np.ndarray
        The broadened reference fitted to the sample's main pulse in (V)
    main_pulse_mask: np.ndarray
        Array of (bool) marking the main pulse range
    variance: float
        Variance of the fitted Gaussian in (s^2)
    passes: int
        Additional passes through the sample, 2k for echo k
    dt: float
        Time step in (s)

    Returns
    -------
    np.ndarray
        The template in (V), as long as the main pulse range
    """
    main = np.where(main_pulse_mask, main_model, 0.0)
    n_padded = 2 * len(main)
    freq = np.fft.rfftfreq(n_padded, dt)
    kernel = np.exp(-2 * (np.pi * freq) ** 2 * passes * variance)
    broadened = np.fft.irfft(np.fft.rfft(main, n_padded) * kernel, n_padded)[:len(main)]
    inside = np.flatnonzero(main_pulse_mask)
    return broadened[inside[0]:inside[-1] + 1]


def _template_match(residual, template):
    """Shape score and amplitude of the template at every position along the residual.

    The score is the correlation coefficient between the template and the stretch of residual
    it covers, between -1 and 1 and independent of height: 1 is an exact copy of the template.
    The amplitude is the envelope of the template's least-squares scale along the residual,
    given as the envelope peak of the scaled template, so it compares with envelope peaks of the
    main pulse. Its peak times the echo by its group delay, as find_time_delay times the main
    pulse: the scale itself follows the carrier, and on a dispersive sample the carrier and the
    envelope of an echo travel at different speeds.

    Parameters
    ----------
    residual: np.ndarray
        Sample minus the fitted reference in (V)
    template: np.ndarray
        Expected echo shape in (V), see _echo_template

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        Score and amplitude envelope in (V) for the template starting at index j of the
        residual, for j = 0 ... len(residual) - len(template)
    """
    x = np.nan_to_num(residual)
    m = len(template)
    centered = template - template.mean()
    unit = centered / np.linalg.norm(centered)
    sums = np.cumsum(np.r_[0.0, x])
    squares = np.cumsum(np.r_[0.0, x**2])
    stretch_sum = sums[m:] - sums[:-m]
    stretch_squares = squares[m:] - squares[:-m]
    spread = np.sqrt(np.maximum(stretch_squares - stretch_sum**2 / m, 1e-300))
    score = correlate(x, unit, mode="valid") / spread
    scale = correlate(x, template, mode="valid") / np.dot(template, template)
    envelope_peak = np.max(np.abs(hilbert(np.r_[template, np.zeros(m)])))
    return score, np.abs(hilbert(scale)) * envelope_peak


def _refine_peak(values, index):
    """Sub-sample position of a local maximum from the parabola through it and its neighbors,
    as a fractional index."""
    if 0 < index < len(values) - 1:
        y0, y1, y2 = values[index - 1], values[index], values[index + 1]
        denom = y0 - 2 * y1 + y2
        if denom < 0:
            return index + 0.5 * (y0 - y2) / denom
    return float(index)


def _extract_first_echo(
    score_window: np.ndarray,
    amplitude_window: np.ndarray,
    time_window: np.ndarray,
    sam_peak_time: float,
    sam_peak_amplitude: float,
    delta_time: float,
    ref_peak_amplitude: float,
    noise_floor: float,
    pulse_width: float,
    max_echoes: int = 5,
    snr_threshold: float = 5.0,
    consistency_tolerance: float = 0.5,
    n_ambient: float = N_AIR,
) -> dict:
    """Detect first echo and extract optical constants if valid.

    The candidates are the local maxima of the template's shape score inside the first-echo
    window whose amplitude clears the noise floor. The best-shaped one is taken, unless an
    earlier candidate at a whole fraction of its delay is stronger: echo k of a sample arrives
    at k times the first echo's delay and is weaker, so a well-shaped match at tau with a stronger
    one at tau/k marks echo k, and the one at tau/k is the first echo.

    Parameters
    ----------
    score_window: np.ndarray
        Shape score of the echo template over the first echo search window, see _template_match
    amplitude_window: np.ndarray
        Amplitude of the echo template there in (V)
    time_window: np.ndarray
        Echo times the window covers in (s)
    sam_peak_time: float
        Location of the main pulse in sam in (s)
    sam_peak_amplitude: float
        Amplitude of the main pulse in sam in (V)
    delta_time: float
        Time difference between the main pulse in ref and sam in (s)
    ref_peak_amplitude: float
        Amplitude of the main pulse in ref in (V)
    noise_floor: float
        Median Hilbert envelope of the residual where no signal is expected in (V)
    pulse_width: float
        FWHM of the reference pulse in (s), the tolerance for a delay at tau/k
    max_echoes: int
        Highest echo order the delay fractions tau/k are tested for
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
            - score: float (shape score of the match)
            - n: float (refractive index)
            - d: float (thickness in m)
            - alpha: float (power absorption coefficient in 1/m)
            - r_squared: float (Fresnel reflection coefficient squared)
            - expected_echo_spacing: float (s)
            - expected_next_echo_amplitude: float (V)
    """
    # Empty window check
    if len(score_window) == 0:
        return {"has_echo": False, "reason": "Window outside time range"}

    # Relative to the sample's peak, so the test means the same in any unit of the amplitude
    if noise_floor <= 1e-12 * abs(sam_peak_amplitude):
        return {"has_echo": False, "reason": "Noise floor effectively zero (masked region?)"}

    # A value on the window's first or last point is the flank of a match outside it
    peaks, _ = find_peaks(score_window)
    if len(peaks) == 0:
        return {"has_echo": False, "reason": "No peak inside the first-echo window"}
    snr = amplitude_window[peaks] / noise_floor
    candidates = peaks[snr > snr_threshold]

    logger.info(
        f"First echo window:\t{eng('s', time_window[0])} to {eng('s', time_window[-1])}"
    )
    logger.debug(f"Noise floor:\t\t{noise_floor:.4f}")

    # Check 1: SNR threshold
    if len(candidates) == 0:
        return {"has_echo": False, "reason": f"SNR too low ({snr.max():.1f} <= {snr_threshold})"}

    chosen = candidates[np.argmax(score_window[candidates])]
    tau = time_window[chosen] - sam_peak_time
    for k in range(max_echoes, 1, -1):
        near = candidates[np.abs(time_window[candidates] - sam_peak_time - tau / k) <= pulse_width / 2]
        stronger = near[amplitude_window[near] > amplitude_window[chosen]]
        if len(stronger):
            logger.info(f"Match at {eng('s', time_window[chosen])} is echo {k}, a stronger "
                        f"match sits at 1/{k} of its delay")
            chosen = stronger[np.argmax(score_window[stronger])]
            break

    # Timed by the amplitude envelope, whose peak lies within half a pulse width of the best
    # shape match
    near = np.flatnonzero(np.abs(time_window - time_window[chosen]) <= pulse_width / 2)
    chosen_shape = chosen
    chosen = near[np.argmax(amplitude_window[near])]
    max_amplitude = amplitude_window[chosen]
    position = _refine_peak(amplitude_window, chosen)
    max_time = float(np.interp(position, np.arange(len(time_window)), time_window))
    match_score = float(score_window[chosen_shape])
    snr = max_amplitude / noise_floor
    logger.debug(f"Best match:\t\t{max_amplitude:.4f} at {eng('s', max_time)}, "
                 f"score {match_score:.3f}")
    logger.info(f"SNR:\t\t\t{snr:.1f}")

    # Check 2: Below main pulse amplitude
    if max_amplitude > sam_peak_amplitude:
        return {
            "has_echo": False,
            "reason": f"Peak {max_amplitude:.3f} exceeds main pulse {sam_peak_amplitude:.3f}",
        }

    # Derive optical constants from echo timing
    tau_echo = max_time - sam_peak_time
    # tau = 2 n d / c and delta_time = (n - n_ambient) d / c, the sample replacing ambient
    n = n_ambient * tau_echo / (tau_echo - 2 * abs(delta_time))
    d = abs(delta_time) * c / (n - n_ambient)
    r_squared = ((n - n_ambient) / (n + n_ambient)) ** 2

    # Check 3: an index at or below the ambient one
    if n <= n_ambient:
        return {"has_echo": False, "reason": f"Derived n={n:.2f} <= {n_ambient:g} (unphysical)"}

    # Field attenuation coefficient from the echo amplitude: the echo travels 2d further than the
    # main pulse, so echo / main = r^2 * exp(-2 * alpha_field * d). The power absorption
    # coefficient the library reports elsewhere is 2 * alpha_field.
    expected_echo_fresnel = sam_peak_amplitude * r_squared
    actual_ratio = max_amplitude / expected_echo_fresnel
    if 0 < actual_ratio < 1:
        alpha = -np.log(actual_ratio) / (2 * d)
    else:
        alpha = 0.0

    # Check 4: Physics consistency via transmission
    fresnel_transmission = 4 * n * n_ambient / (n + n_ambient) ** 2
    predicted_sam = ref_peak_amplitude * fresnel_transmission * np.exp(-alpha * d)
    consistency_ratio = sam_peak_amplitude / predicted_sam

    logger.debug(f"Consistency check:\tmeasured/predicted = {consistency_ratio:.2f}")

    is_consistent = (1 - consistency_tolerance) <= consistency_ratio <= (1 + consistency_tolerance)
    if not is_consistent:
        return {
            "has_echo": False,
            "reason": f"Physics inconsistent (ratio={consistency_ratio:.2f}, "
            f"expected {1 - consistency_tolerance:.1f}-{1 + consistency_tolerance:.1f})",
        }

    # Valid echo - compute remaining values and return
    expected_echo_spacing = 2 * n * d / c
    expected_next_echo_amplitude = max_amplitude * r_squared * np.exp(-2 * alpha * d)

    logger.info(f"Valid echo detected at {eng('s', max_time)}")
    logger.info(f"Derived n={n:.3f}, d={d * 1e6:.1f} µm, alpha={2 * alpha / 100:.1f} 1/cm")
    logger.debug(f"Expected echo spacing:\t{eng('s', expected_echo_spacing)}")

    return {
        "has_echo": True,
        "reason": "Valid echo",
        "echo_time": max_time,
        "echo_amplitude": max_amplitude,
        "score": match_score,
        "n": n,
        "d": d,
        "alpha": 2 * alpha,
        "r_squared": r_squared,
        "expected_echo_spacing": expected_echo_spacing,
        "expected_next_echo_amplitude": expected_next_echo_amplitude,
    }


def _find_all_echoes(
    scores: dict,
    amplitudes: dict,
    match_time: np.ndarray,
    first_echo_time: float,
    first_echo_amplitude: float,
    expected_spacing: float,
    pulse_width: float,
    noise_floor: float,
    snr_threshold: float = 3.0,
    max_echoes: int = 5,
) -> dict:
    """Find additional echoes using time-gating from first echo.
    Returns all echoes (including the first one).

    Echo i is the strongest match of its own template, the main pulse broadened by 2i passes,
    within one pulse width of where the spacing puts it. With the position known, the template's
    amplitude envelope decides and times it: a weak echo keeps its height, while its shape score
    can lose to a noise wiggle of similar shape.

    Parameters
    ----------
    scores: dict
        Shape score of the template of echo i over match_time, keyed by i, see _template_match
    amplitudes: dict
        Amplitude of that template in (V), keyed by i
    match_time: np.ndarray
        Echo times the scores and amplitudes hold for in (s)
    first_echo_time: float
        Location of the first echo in sam in (s)
    first_echo_amplitude: float
        Amplitude of the first echo in sam in (V)
    expected_spacing: float
        Time difference between subsequent echoes in sam in (s)
    pulse_width: float
        Width of the pulse in ref (assuming for all pulses and echoes same pulse width) in (s)
    noise_floor: float
        Median Hilbert envelope of the residual where no signal is expected in (V)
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
    logger.debug(
        f"Echo 1: {eng('s', first_echo_time)}, amplitude {first_echo_amplitude:.4f}"
    )
    rejected_peaks = []
    current_amplitude = first_echo_amplitude

    for i in range(2, max_echoes + 1):
        expected_time = first_echo_time + (i - 1) * expected_spacing
        window_mask = (match_time >= expected_time - pulse_width) & (match_time <= expected_time + pulse_width)

        if not np.any(window_mask):
            rejected_peaks.append(
                {
                    "echo_num": i,
                    "expected_time": expected_time,
                    "time": None,
                    "amplitude": None,
                    "snr": None,
                    "reason": "outside time range",
                }
            )
            break

        inside = np.flatnonzero(window_mask)
        best = inside[np.argmax(amplitudes[i][inside])]
        max_amplitude = amplitudes[i][best]
        max_time = float(np.interp(_refine_peak(amplitudes[i], best), np.arange(len(match_time)),
                                   match_time))

        snr = max_amplitude / noise_floor

        # Check validity
        reason = None
        if snr < snr_threshold:
            reason = f"SNR too low ({snr:.1f} < {snr_threshold})"
        elif max_amplitude >= current_amplitude:
            reason = f"amplitude not decaying ({max_amplitude:.4f} >= {current_amplitude:.4f})"

        if reason:
            logger.debug(f"Echo {i}: Rejected at {eng('s', max_time)} - {reason}")
            rejected_peaks.append(
                {
                    "echo_num": i,
                    "expected_time": expected_time,
                    "time": max_time,
                    "amplitude": max_amplitude,
                    "snr": snr,
                    "reason": reason,
                }
            )
            break
        logger.debug(
            f"Echo {i}: {eng('s', max_time)}, amplitude {max_amplitude:.4f}, SNR={snr:.1f}"
        )
        echoes_t.append(max_time)
        echoes_a.append(max_amplitude)
        current_amplitude = max_amplitude

    return {
        "echo_times": np.array(echoes_t),
        "echo_amplitudes": np.array(echoes_a),
        "n_echoes": len(echoes_t),
        "rejected_peaks": rejected_peaks,
    }


def _residual_noise_floor(time, residual, main_pulse_start, pulse_width, edge_fraction=0.02,
                          min_length_factor=10):
    """Median Hilbert envelope of the residual before the main pulse, where only noise is expected.

    The stretch runs from edge_fraction of the trace (the very edge can be tapered or distorted)
    to the start of the main-pulse mask. The median within the echo search window would count the
    echoes themselves as noise, which hides the echo train of a high-index sample.

    Parameters
    ----------
    time: np.ndarray
        Time axis in (s)
    residual: np.ndarray
        Sample minus shifted and scaled reference in (V), NaN where the shifted reference is undefined
    main_pulse_start: float
        Start of the main-pulse mask in (s)
    pulse_width: float
        FWHM of the reference pulse in (s)
    edge_fraction: float
        Share of the trace skipped at its start
    min_length_factor: float
        Shortest usable stretch in multiples of pulse_width

    Returns
    -------
    tuple[float, float, float] | None
        Noise floor in (V) and the start and end of the stretch in (s), or None when the stretch
        is shorter than min_length_factor * pulse_width
    """
    start = time[int(edge_fraction * len(time))]
    stretch = (time >= start) & (time < main_pulse_start) & np.isfinite(residual)
    if not np.any(stretch):
        return None
    stretch_time = time[stretch]
    if stretch_time[-1] - stretch_time[0] < min_length_factor * pulse_width:
        return None
    noise_floor = float(np.median(np.abs(hilbert(residual[stretch]))))
    return noise_floor, float(stretch_time[0]), float(stretch_time[-1])


def _slope_walk(slope, peak_idx, direction, slope_threshold, patience):
    """Walk from peak on slope array, stop when slope stays below threshold for patience samples.

    Returns the index of the last sample where slope exceeded the threshold.
    """
    step = -1 if direction == "left" else +1
    limit = 0 if direction == "left" else len(slope) - 1
    flat_count = 0
    boundary = peak_idx

    i = peak_idx + step
    while (direction == "left" and i >= limit) or (direction == "right" and i <= limit):
        if slope[i] < slope_threshold:
            flat_count += 1
            if flat_count >= patience:
                break
        else:
            flat_count = 0
            boundary = i
        i += step

    return boundary


def _estimate_signal_extent(time, signal, pulse_width, slope_fraction=0.001, patience_factor=2,
                             max_extent_pulse_widths=4.0):
    """Estimate signal extent via slope walk on Hilbert envelope gradient.

    Computes the absolute gradient of the Hilbert envelope, then walks left
    and right from the peak stopping when the slope stays below
    slope_fraction * peak for patience samples.

    Parameters
    ----------
    time : np.ndarray
        Time axis in seconds.
    signal : np.ndarray
        Time-domain signal.
    pulse_width : float
        FWHM of reference pulse in seconds.
    slope_fraction : float
        Slope threshold as fraction of peak envelope per sample (0.001 = 0.1%).
    patience_factor : float
        Patience in FWHM units. Use 0 for single-pulse (ref), >=2 for sam with echoes.
    max_extent_pulse_widths : float
        Hard cap on main-pulse extent as a multiple of pulse_width. Prevents the
        slope walk from engulfing nearby FP echoes (high-index sample, 1st FP at ~10·pulse_width).

    Returns
    -------
    left_idx : int
        Left boundary index.
    right_idx : int
        Right boundary index.
    slope : np.ndarray
        Absolute gradient of the envelope (V/sample).
    slope_threshold : float
        Threshold used for the walk (V/sample).
    slope_noise_floor : float
        Noise floor estimate: 3 * median(slope) (V/sample).
        Threshold is floored to this value for low-SNR robustness.
    """
    dt = np.mean(np.diff(time))
    envelope = np.abs(hilbert(signal))
    peak_idx = np.argmax(envelope)

    slope = np.abs(np.gradient(envelope))

    slope_noise_floor = 3.0 * np.median(slope)
    slope_threshold = max(slope_noise_floor, slope_fraction * envelope[peak_idx])
    patience = max(1, int(patience_factor * pulse_width / dt))

    left_idx = _slope_walk(slope, peak_idx, "left", slope_threshold, patience)
    right_idx = _slope_walk(slope, peak_idx, "right", slope_threshold, patience)

    # TODO(echo-detection session): slope-walk engulfs the 1st FP echo for high-n,
    # thin samples where FP delay ~ pulse_width (e.g. a high-index sample → 1st FP
    # at ~10·pulse_width, but slope never dipped below threshold in between).
    # Quick fix: hard cap extent to ±max_extent_pulse_widths·pulse_width from peak.
    # Revisit with a better metric (envelope local min, curvature, adaptive threshold).
    max_offset = max(1, int(max_extent_pulse_widths * pulse_width / dt))
    left_idx = max(left_idx, peak_idx - max_offset)
    right_idx = min(right_idx, peak_idx + max_offset)

    return left_idx, right_idx, slope, slope_threshold, slope_noise_floor


@stage
def analyze_echoes(
    data: THzData,
    n_min: float = 1.3,
    n_max: float = 8.0,
    max_echoes: int = 5,
    main_pulse_half_width: float = 2.0,
    n_ambient: float = N_AIR,
) -> THzData:
    """Detect echoes in sam trace, extract optical constants and provide window suggestions.

    Parameters
    ----------
    data: THzData
        THzData object containing the sub-object 'interpolated', having time, ref, sam traces
    n_min: float
        Minimum refractive index determining max. search window to look for echoes
    n_max: float
        Maximum refractive index determining min. search window to look for echoes
    max_echoes: int
        For how many echoes it is searched for
    main_pulse_half_width: float
        The main pulse extent is the sample peak +- main_pulse_half_width * FWHM of the
        reference pulse. Must be positive. Default 2.0
    n_ambient: float
        Refractive index of the ambient medium, which the sample replaces in the beam
        path. Default N_AIR, dry air.

    Returns
    -------
    THzData
        Contains new object 'echoes' of type EchoAnalysisResult
    """
    if data.interpolated is None:
        raise ValueError("Data must have 'interpolated' populated. Run interpolate() first.")
    if main_pulse_half_width <= 0:
        raise ValueError(f"'main_pulse_half_width' must be positive, got {main_pulse_half_width}.")
    time = data.interpolated.time
    ref = data.interpolated.ref_time_signal
    sam = data.interpolated.sam_time_signal

    pulse_width = measure_pulse_width(time, ref)
    logger.info(f"Measured pulse width:\t{eng('s', pulse_width)}.")

    delta_time, _, sam_peak_time = find_time_delay(time, ref, sam)
    # Override sam_peak_time with Hilbert-envelope peak (sub-sample, parabolic).
    # find_time_delay returns argmax(|signal|) which sits at the strongest signed
    # lobe of a single-cycle pulse, offset from the envelope peak by ~quarter
    # carrier period (~0.15 ps for ~1.7 THz centroid). This mismatch makes
    # τ_echo = echo_times[k] - sam_peak_time (echoes use envelope peaks)
    # apples-to-oranges and biases the echo-derived n,d. Surfaced on a high-index sample.
    sam_envelope_full = np.abs(hilbert(sam))
    _i = int(np.argmax(sam_envelope_full))
    if 1 <= _i < len(sam_envelope_full) - 1:
        y0, y1, y2 = sam_envelope_full[_i-1], sam_envelope_full[_i], sam_envelope_full[_i+1]
        denom = 2.0 * (2.0 * y1 - y0 - y2)
        delta = (y0 - y2) / denom if abs(denom) > 1e-30 else 0.0
        dt_grid = float(time[1] - time[0])
        sam_peak_time = float(time[_i] + delta * dt_grid)
    else:
        sam_peak_time = float(time[_i])
    # Peak amplitudes as envelope peaks, like the echo amplitudes they are compared with
    sam_peak_amplitude = float(sam_envelope_full[_i])
    logger.info(f"Delta time between ref peak and sam peak is: {eng('s', delta_time)}.")
    if delta_time < 0:
        raise ValueError(
            "Sample peak should come after reference peak (causality), "
            "hence delta time should be positive.\n"
            "Did you inverse the time axis?"
        )

    # Estimate signal extents using slope walk on Hilbert envelope
    ref_left_idx, _, _, _, _ = _estimate_signal_extent(time, ref, pulse_width, patience_factor=1)
    ref_peak_idx_env = np.argmax(np.abs(hilbert(ref)))
    ref_margin = time[ref_peak_idx_env] - time[ref_left_idx]

    _, _, sam_slope, sam_slope_threshold, sam_slope_noise_floor = _estimate_signal_extent(time, sam, pulse_width)
    sam_envelope = np.abs(hilbert(sam))
    # Main-pulse extent = +- main_pulse_half_width * FWHM of the reference pulse (default 2),
    # centered on the sample main peak. The reference pulse is echo-free, so this brackets the
    # transmitted pulse without the sample slope walk risking engulfing a nearby echo (high-index
    # samples), and without over-masking a resolvable echo on a thin sample. The slope arrays
    # above are kept for diagnostics only.
    main_pulse_half = main_pulse_half_width * pulse_width
    # Last sample at or before the left edge, so the range covers peak - main_pulse_half itself
    sam_left_idx = max(0, int(np.searchsorted(time, sam_peak_time - main_pulse_half, side="right")) - 1)
    sam_right_idx = int(min(len(time) - 1, np.searchsorted(time, sam_peak_time + main_pulse_half)))
    sam_extent_left = time[sam_left_idx]
    sam_extent_right = time[sam_right_idx]
    # Causality: sam signal can't precede ref noise boundary
    if sam_extent_left < time[ref_left_idx]:
        sam_extent_left = time[ref_left_idx]

    dt = np.mean(np.diff(time))
    patience_samples = max(1, int(2 * pulse_width / dt))
    floored = sam_slope_threshold == sam_slope_noise_floor
    logger.info(
        f"Slope walk params:\t\tthreshold={sam_slope_threshold:.4e} "
        f"(noise floor={sam_slope_noise_floor:.4e}"
        f"{', FLOORED' if floored else ''}), "
        f"patience={patience_samples} samples "
        f"({eng('s', patience_samples * dt)})"
    )
    logger.info(
        f"Signal extent (slope walk):\t{eng('s', sam_extent_left)} to "
        f"{eng('s', sam_extent_right)} "
        f"(width: {eng('s', sam_extent_right - sam_extent_left)})"
    )

    # Thin = the echo cannot be resolved from the main pulse. Evaluate where the first echo
    # arrives at the expected index n_avg = (n_min+n_max)/2: an echo expected inside the main
    # pulse range leaves nothing to search. One expected just beyond it is searched, and the
    # echo found decides (below).
    n_avg = 0.5 * (n_min + n_max)
    echo_sep = first_echo_delay(abs(delta_time), n_avg, n_ambient)
    resolution_factor = main_pulse_half_width
    if echo_sep < resolution_factor * pulse_width:
        logger.info(
            f"Thin sample detected: echo separation "
            f"{eng('s', echo_sep)} < {resolution_factor}x "
            f"pulse_width={eng('s', pulse_width)}. "
            f"Echoes unresolvable, assuming n_echoes={max_echoes}."
        )
        debug = EchoAnalysisDebug(
            sam_envelope=sam_envelope,
            sam_slope=sam_slope,
            sam_slope_threshold=sam_slope_threshold,
            sam_slope_noise_floor=sam_slope_noise_floor,
            sam_left_idx=sam_left_idx,
            sam_right_idx=sam_right_idx,
            ref_margin=ref_margin,
            pulse_width=pulse_width,
            sam_peak_time=sam_peak_time,
            delta_time=delta_time,
        )
        data_echoes = EchoAnalysisResult(
            has_echo=True,
            n_echoes=max_echoes,
            echo_times=np.array([]),
            echo_amplitudes=np.array([]),
            window_start_suggestion=sam_extent_left,
            window_end_suggestion=sam_extent_right,
            n=None,
            d=None,
            alpha=None,
            debug=debug,
            n_range=(float(n_min), float(n_max)),
            max_echoes=int(max_echoes),
            main_pulse_half_width=float(main_pulse_half_width),
        )
        return THzData(
            raw=data.raw,
            cut=data.cut,
            interpolated=data.interpolated,
            echoes=data_echoes,
        )

    main_pulse_mask = (time >= sam_extent_left) & (time <= sam_extent_right)
    logger.info(
        f"Masked region:\t\t{eng('s', sam_extent_left)} to "
        f"{eng('s', sam_extent_right)}"
    )
    # Fit the reference to the sample's main pulse: shift, scale and the variance of a Gaussian
    # broadening, in picoseconds so the optimizer sees numbers of order one.
    # Sign convention: the model is ref(t + time_shift), so to align ref with sam features
    # (which arrive +delta_time later) we need time_shift ≈ -delta_time. The variance starts
    # from the broadening the pulse widths imply, widths adding in quadrature.
    ref_spectrum = np.fft.rfft(ref, 2 * len(ref))
    freq = np.fft.rfftfreq(2 * len(ref), dt)
    sam_width = measure_pulse_width(time, sam)
    variance_start = max(0.0, sam_width**2 - pulse_width**2) / (8 * np.log(2)) * 1e24
    initial_guess_scaled = np.array([-delta_time * 1e12, 0.5, variance_start])
    bounds_scaled = [
        (-(delta_time + pulse_width) * 1e12, -(delta_time - pulse_width) * 1e12),
        (0.0, 1.0),
        (0.0, None),
    ]
    opt_result = minimize(
        _main_pulse_misfit,
        initial_guess_scaled,
        args=(ref_spectrum, freq, sam, main_pulse_mask),
        method="L-BFGS-B",
        bounds=bounds_scaled,
    )

    optimal_time_shift = opt_result.x[0] * 1e-12  # Convert back to seconds
    optimal_scale = opt_result.x[1]
    optimal_broadening = 2 * np.sqrt(2 * np.log(2) * opt_result.x[2]) * 1e-12  # FWHM in (s)
    logger.info(f"Optimal time shift:\t\t{eng('s', optimal_time_shift)}.")
    logger.info(f"Optimal scale:\t\t{optimal_scale:.3f}.")
    logger.info(f"Optimal broadening:\t\t{eng('s', optimal_broadening)} FWHM.")

    # Create noise suppressed sam trace, where echoes should be more clear and artifacts suppressed
    residual = sam - _broadened_reference(opt_result.x, ref_spectrum, freq, len(sam))
    # We can know from physical constraints and reasonable ranges of refractive index,
    # in which time window echoes should appear
    # First echo window (single echo)
    # The first echo at n_max arrives earliest, at n_min latest
    earliest = first_echo_delay(abs(delta_time), n_max, n_ambient)
    latest = first_echo_delay(abs(delta_time), n_min, n_ambient)

    search_start = sam_peak_time + earliest
    search_end_full = sam_peak_time + latest * max_echoes
    search_end_first = sam_peak_time + latest

    # Check if either max. expected echo position or end of the time trace
    # determine end of the search window
    search_end = min(search_end_full, time.max())
    search_mask = (time >= search_start) & (time <= search_end)
    time_search = time[search_mask]

    # Envelope over the whole residual, cut to the search window afterwards: an echo that begins
    # before the window start keeps its true envelope peak. The main pulse is zeroed in the envelope only.
    envelope_residual = np.abs(hilbert(np.nan_to_num(residual)))
    envelope_full = envelope_residual.copy()
    envelope_full[main_pulse_mask] = 0.0
    envelope_hilbert = envelope_full[search_mask]

    logger.info(f"Sample main pulse amplitude: {sam_peak_amplitude:.4f}")
    ref_peak_amplitude = np.max(np.abs(hilbert(ref)))

    # One noise floor for the first echo and the ones after it, measured before the main pulse.
    # Fallback for a trace that starts too close to the pulse: the median over the whole trace
    # except the edges. Main pulse and echoes take a small share of it, so the median reads
    # somewhat high, but far less than within the first-echo window full of echoes.
    noise = _residual_noise_floor(time, residual, sam_extent_left, pulse_width)
    if noise is not None:
        noise_floor, noise_start, noise_end = noise
        noise_range = (noise_start, noise_end)
        logger.info(
            f"Noise floor:\t\t{noise_floor:.4g} from {eng('s', noise_start)} to "
            f"{eng('s', noise_end)}"
        )
    else:
        edge = int(0.02 * len(time))
        whole = np.isfinite(residual)
        whole[:edge] = False
        whole[len(time) - edge:] = False
        noise_floor = float(np.median(envelope_residual[whole]))
        noise_range = None
        logger.info(
            f"Noise floor:\t\t{noise_floor:.4g}, median over the whole trace: "
            f"the trace before the main pulse is shorter than 10 pulse widths"
        )
    # The echoes are matched against templates of their expected shape: the fitted main pulse,
    # broadened by the extra passes, over the main pulse range. A template starting at index j
    # of the residual lines up with an echo delayed by time[j] - time[start of the range]
    # against the main pulse.
    variance = opt_result.x[2] * 1e-24
    main_model = sam - residual
    range_start = time[np.flatnonzero(main_pulse_mask)[0]]
    scores, amplitudes = {}, {}
    for k in range(1, max_echoes + 1):
        scores[k], amplitudes[k] = _template_match(
            residual, _echo_template(main_model, main_pulse_mask, variance, 2 * k, dt))
    match_time = sam_peak_time + time[:len(scores[1])] - range_start
    first_match = (match_time >= search_start) & (match_time <= search_end_first)
    echo_result = _extract_first_echo(
        scores[1][first_match],
        amplitudes[1][first_match],
        match_time[first_match],
        sam_peak_time,
        sam_peak_amplitude,
        delta_time,
        ref_peak_amplitude,
        noise_floor,
        pulse_width,
        max_echoes=max_echoes,
        snr_threshold=5.0,
        consistency_tolerance=0.5,
        n_ambient=n_ambient,
    )

    # Main pulse and echo each span the main pulse range, so a first echo found closer than twice
    # its half width overlaps the main pulse: the reference fit took in part of it and its timing
    # runs early. Such a sample is thin, like one whose echo is expected inside the range.
    if echo_result["has_echo"] and echo_result["echo_time"] - sam_peak_time < 2 * main_pulse_half:
        logger.info(
            f"Thin sample detected: first echo at {eng('s', echo_result['echo_time'] - sam_peak_time)} "
            f"overlaps the main pulse (< {2 * main_pulse_half_width}x pulse_width). "
            f"Echoes unresolvable, assuming n_echoes={max_echoes}."
        )
        echo_result = {"has_echo": True, "reason": "First echo overlaps the main pulse"}
        alpha_frequency = None
        all_echoes = {"echo_times": np.array([]), "echo_amplitudes": np.array([]),
                      "n_echoes": max_echoes, "rejected_peaks": []}
    elif echo_result["has_echo"]:
        all_echoes = _find_all_echoes(
            scores,
            amplitudes,
            match_time,
            echo_result["echo_time"],
            echo_result["echo_amplitude"],
            echo_result["expected_echo_spacing"],
            pulse_width,
            noise_floor,
            snr_threshold=3.0,
            max_echoes=max_echoes,
        )
        logger.info(
            f"First echo at:\t{eng('s', echo_result['echo_time'])}, amplitude: {echo_result['echo_amplitude']:.3f}"
        )
        logger.info(
            f"Relative to main pulse:\t{100 * echo_result['echo_amplitude'] / sam_peak_amplitude:.1f}%"
        )
        logger.info(f"Total echoes found: {all_echoes['n_echoes']}")
        # The alpha the amplitude check used assumes one alpha for all frequencies. Reported
        # is the one at the spectral peak, with the broadening accounted for.
        alpha, alpha_frequency = _absorption_at_peak(
            sam, main_pulse_mask, dt, opt_result.x[2] * 1e-24,
            echo_result["echo_amplitude"], echo_result["n"], echo_result["d"], n_ambient)
        echo_result["alpha"] = alpha
        logger.info(f"Absorption at {alpha_frequency / 1e12:.1f} THz:\t{alpha / 100:.2f} 1/cm")
    else:
        alpha_frequency = None
        all_echoes = {"echo_times": np.array([]), "echo_amplitudes": np.array([]), "n_echoes": 0,
                      "rejected_peaks": []}
        logger.info(f"No echo detected: {echo_result['reason']}")
    # Determine window start suggestion
    window_start_suggestion = sam_extent_left
    # Determine window end suggestion
    n_echoes = all_echoes["n_echoes"]
    if len(all_echoes["echo_times"]) > 0:
        last_echo_time = all_echoes["echo_times"][-1]
        window_end_suggestion = last_echo_time + ref_margin
    else:
        # No resolved echo, so the window ends after the main pulse
        window_end_suggestion = sam_extent_right
    debug = EchoAnalysisDebug(
        sam_envelope=sam_envelope,
        sam_slope=sam_slope,
        sam_slope_threshold=sam_slope_threshold,
        sam_slope_noise_floor=sam_slope_noise_floor,
        sam_left_idx=sam_left_idx,
        sam_right_idx=sam_right_idx,
        ref_margin=ref_margin,
        pulse_width=pulse_width,
        sam_peak_time=sam_peak_time,
        delta_time=delta_time,
        residual=residual,
        envelope=envelope_hilbert,
        time_search=time_search,
        search_start=search_start,
        search_end_first=search_end_first,
        search_end_full=search_end_full,
        optimal_time_shift=optimal_time_shift,
        optimal_scale=optimal_scale,
        optimal_broadening=optimal_broadening,
        main_pulse_mask=main_pulse_mask,
        expected_spacing=echo_result.get("expected_echo_spacing"),
        rejected_peaks=all_echoes["rejected_peaks"],
        noise_floor=noise_floor,
        noise_range=noise_range,
        match_time=match_time,
        match_score=scores[1],
    )
    data_echoes = EchoAnalysisResult(has_echo=echo_result["has_echo"],
                                     n_echoes=n_echoes,
                                     echo_times=all_echoes["echo_times"],
                                     echo_amplitudes=all_echoes["echo_amplitudes"],
                                     window_start_suggestion=window_start_suggestion,
                                     window_end_suggestion=window_end_suggestion,
                                     n=echo_result.get("n"),
                                     d=echo_result.get("d"),
                                     alpha=echo_result.get("alpha"),
                                     alpha_frequency=alpha_frequency,
                                     debug=debug,
                                     n_range=(float(n_min), float(n_max)),
                                     max_echoes=int(max_echoes),
                                     main_pulse_half_width=float(main_pulse_half_width))
    data = THzData(raw=data.raw,
                   cut=data.cut,
                   interpolated=data.interpolated,
                   echoes=data_echoes)
    return data
