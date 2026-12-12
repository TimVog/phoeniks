import logging
from functools import partial

import numpy as np
from scipy.ndimage import median_filter

from .._warn import warn
from ..config import FREQ_MIN
from ..types import InterpolatedData, THzData
from ..utils.stage_warnings import stage
from ..utils.units import eng
from .interpolating import SAME_STEP, typical_step

logger = logging.getLogger(__name__)

# An artifact coherent over the whole trace, pickup at one frequency, fills one bin of the
# spectrum and leaks into the bins beside it. A running median over this many bins, three on
# either side, removes it and returns a monotonic edge of the spectrum point by point unchanged.
SPUR_BINS = 7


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
    idx = idx.reshape(-1, 2)
    return idx

def _largest_contiguous(condition: np.ndarray, frequency: np.ndarray
                        ) -> tuple[float | None, float | None]:
    """Return (f_start, f_stop) of the largest contiguous True region."""
    regions = _contiguous_regions(condition)
    if len(regions) == 0:
        return None, None
    lengths = regions[:, 1] - regions[:, 0]
    best = np.argmax(lengths)
    return frequency[regions[best, 0]], frequency[regions[best, 1] - 1]


def _ref_spectrum_fwhm(frequency: np.ndarray, ref_spectrum: np.ndarray
                       ) -> tuple[float, float, float]:
    """FWHM of |S_ref| by walking left/right from peak to half-max.

    Returns (fwhm_hz, f_left_hz, f_right_hz).
    """
    amp = np.abs(ref_spectrum)
    peak_idx = np.argmax(amp)
    half_max = amp[peak_idx] / 2

    left = peak_idx
    while left > 0 and amp[left] > half_max:
        left -= 1
    right = peak_idx
    while right < len(amp) - 1 and amp[right] > half_max:
        right += 1

    return frequency[right] - frequency[left], frequency[left], frequency[right]


def _noise_mask(frequency: np.ndarray, noise_start: float | None) -> np.ndarray:
    """The frequencies the noise floor is read from: noise_start up to the top of the spectrum,
    or its upper half when noise_start is None."""
    if noise_start is None:
        noise_start = frequency[-1] / 2
    if not 0 < noise_start < frequency[-1]:
        raise ValueError(f"noise_start {eng('Hz', noise_start)} must lie inside the "
                         f"spectrum, which ends at {eng('Hz', frequency[-1])}.")
    return frequency >= noise_start


def signal_top(data: THzData) -> float:
    """The highest frequency in (Hz) where a trace's amplitude spectrum still reaches half its
    own peak, -6 dB, the higher of the two traces. Up to there the signal is certainly strong,
    whatever the noise floor looks like, so the noise cannot be read below it. Read on the
    common time grid, before any window and without zero padding, after a running median over
    SPUR_BINS bins: a narrow artifact high up does not count, and an absorption line, lowering
    the spectrum only, does not either."""
    if data.interpolated is None:
        raise ValueError("The THzData 'data' does not contain the processing step 'interpolated'.")
    time = data.interpolated.time
    frequency = np.fft.rfftfreq(len(time), (time[-1] - time[0]) / (len(time) - 1))
    top = 0.0
    for signal in (data.interpolated.ref_time_signal, data.interpolated.sam_time_signal):
        amplitude = median_filter(np.abs(np.fft.rfft(signal)), size=SPUR_BINS, mode="nearest")
        top = max(top, float(frequency[np.nonzero(amplitude >= amplitude.max() / 2)[0][-1]]))
    return top


def check_noise_start(data: THzData, noise_start: float) -> str | None:
    """noise_start, f_n in (Hz), against the traces on their common grid. Raises ValueError at
    or above the highest frequency they hold, where no noise is left to read. Returns a warning
    below signal_top(), where the noise level is read partly from the signal, else None."""
    if data.interpolated is None:
        raise ValueError("The THzData 'data' does not contain the processing step 'interpolated'.")
    time = data.interpolated.time
    nyquist = 1 / (2 * (time[-1] - time[0]) / (len(time) - 1))
    if not noise_start > 0:
        raise ValueError(f"f_n = {noise_start / 1e12:.3g} THz: the noise start has to be a "
                         "positive frequency.")
    if not noise_start < nyquist:
        raise ValueError(f"f_n = {noise_start / 1e12:.3g} THz leaves no noise to read: it has to "
                         f"lie below {nyquist / 1e12:.3g} THz, the highest frequency these traces "
                         "hold.")
    floor = signal_top(data)
    if noise_start < floor:
        return (f"f_n = {noise_start / 1e12:.3g} THz lies below {floor / 1e12:.3g} THz, where the "
                "spectrum is still above half its peak. The noise level is read partly from the "
                "signal, so it comes out too high and the usable band too narrow.")
    return None


def default_noise_start(data: THzData) -> float:
    """Where the noise floor is read from when no noise_start is given, in (Hz): halfway up to
    the highest frequency the traces' typical time step resolves, and never below signal_top().
    For traces with even steps that is halfway up the spectrum of the common time grid. With
    uneven steps the grid follows the finer ones, and above what the typical step resolves the
    spectrum holds mostly interpolation, too little noise to read. The GUI shows this value as
    its default."""
    if data.interpolated is None:
        raise ValueError("The THzData 'data' does not contain the processing step 'interpolated'.")
    time = data.interpolated.time
    step = (time[-1] - time[0]) / (len(time) - 1)
    if data.cut is not None:
        typical = min(typical_step(data.cut.ref_time), typical_step(data.cut.sam_time))
        if typical > step * (1 + SAME_STEP):
            step = typical
    halfway = 1 / (2 * step) / 2
    return max(halfway, signal_top(data))


def _detect_snr_band(frequency: np.ndarray, ref_spectrum: np.ndarray,
                     sam_spectrum: np.ndarray, snr_min: float = 3.0,
                     noise_start: float | None = None
                     ) -> tuple[float | None, float | None]:
    """SNR-based bandwidth: |S_sam| > snr_min * noise floor.

    Noise floor = max(|S_ref|) from noise_start to f_max, by default the upper half
    [f_max/2, f_max]. That band must hold no signal, only instrument noise.
    """
    noise_mask = _noise_mask(frequency, noise_start)
    noise_floor = np.max(np.abs(ref_spectrum[noise_mask]))
    condition = np.abs(sam_spectrum) > snr_min * noise_floor
    return _largest_contiguous(condition, frequency)


def _detect_gd_smoothness(frequency: np.ndarray,
                          transfer_function: np.ndarray,
                          ref_spectrum: np.ndarray,
                          delta_time: float,
                          snr_min: float = 3.0,
                          noise_start: float | None = None,
                          ) -> tuple[float | None, float | None]:
    """GD-smoothness bandwidth: local STD of group delay in adaptive window.

    The group delay dφ/dω of the transfer function is locally smooth where
    the signal is good, and wildly fluctuating in the noise region. A sliding
    window computes local STD, which is then compared to a threshold derived
    from two calibration regions:

      - Signal calibration: FWHM of |S_ref| → guaranteed good signal
      - Noise calibration:  [noise_start, f_max], by default [f_max/2, f_max]

    Threshold = geometric mean: sqrt(STD_signal * STD_noise).
    No arbitrary weighting — on a log scale this is exactly the midpoint.

    Window size adapts to sample thickness via the time delay between ref
    and sam pulses:

      window = clip(1/Δt, 25 GHz, FWHM/3)

    Small Δt means thin sample → large Fabry-Perot FSR → need wider window
    to average over the FP oscillations in GD. The lower bound (25 GHz)
    covers thick samples where FP fringes are dense. The upper bound
    (FWHM/3) prevents edge effects that occur when the window approaches
    the scale of the spectral envelope itself.
    """
    phase = np.unwrap(np.angle(transfer_function))
    df = frequency[1] - frequency[0]
    dw = 2 * np.pi * df
    group_delay = np.gradient(phase, dw)

    # Adaptive window: clip(1/Δt, 25 GHz, FWHM/3)
    fwhm_hz, fwhm_left, fwhm_right = _ref_spectrum_fwhm(frequency, ref_spectrum)
    window_max_ghz = fwhm_hz * 1e-9 / snr_min
    abs_dt = abs(delta_time)
    if abs_dt < 1e-15:
        win_ghz = window_max_ghz
    else:
        win_ghz = float(np.clip(1e-9 / abs_dt, 25.0, window_max_ghz))
    window_pts = max(int(win_ghz * 1e9 / df), 10)

    # Local STD in sliding window
    n = len(group_delay)
    half_w = window_pts // 2
    local_std = np.empty(n)
    for i in range(n):
        lo = max(0, i - half_w)
        hi = min(n, i + half_w + 1)
        local_std[i] = np.std(group_delay[lo:hi])

    # Calibration: signal (FWHM) and noise ([noise_start, f_max])
    fwhm_mask = (frequency >= fwhm_left) & (frequency <= fwhm_right)
    std_signal = np.median(local_std[fwhm_mask])

    noise_mask = _noise_mask(frequency, noise_start)
    std_noise = np.median(local_std[noise_mask])

    threshold = np.sqrt(std_signal * std_noise)

    smooth_mask = local_std < threshold
    return _largest_contiguous(smooth_mask, frequency)


def _detect_frequency_band(
    frequency: np.ndarray,
    ref_spectrum: np.ndarray,
    sam_spectrum: np.ndarray,
    transfer_function: np.ndarray,
    delta_time: float,
    snr_min: float = 3.0,
    noise_start: float | None = None,
) -> tuple[float, float]:
    """Detect usable frequency band via intersection of two criteria.

    A) GD smoothness — local STD of group delay must stay below a threshold
       calibrated from the signal (FWHM) and noise ([noise_start, f_max]) regions.
    B) SNR floor — sample amplitude must exceed snr_min * noise floor.

    The intersection A ∩ B is used. If it is narrower than the ref spectrum
    FWHM (indicating a likely failure of the GD criterion), falls back to
    SNR-only.

    Parameters
    ----------
    frequency : np.ndarray
        Frequency axis in Hz
    ref_spectrum : np.ndarray
        Reference spectrum (complex)
    sam_spectrum : np.ndarray
        Sample spectrum (complex)
    transfer_function : np.ndarray
        Measured transfer function H = sam / ref (complex)
    delta_time : float
        Time delay between reference and sample main pulse peaks (s).
        Used to adapt the GD smoothing window for thin samples.
    snr_min : float
        Minimum SNR factor (default 3). Used for both the SNR floor
        threshold and the GD window upper cap (FWHM / snr_min).
    noise_start : float | None
        Frequency in Hz from which up to the top of the spectrum only noise is expected.
        None uses the upper half of the spectrum.

    Returns
    -------
    tuple[float, float]
        (start_freq, stop_freq) in Hz
    """
    fwhm_hz, _, _ = _ref_spectrum_fwhm(frequency, ref_spectrum)

    snr_start, snr_stop = _detect_snr_band(
        frequency, ref_spectrum, sam_spectrum, snr_min, noise_start
    )
    gd_start, gd_stop = _detect_gd_smoothness(
        frequency, transfer_function, ref_spectrum, delta_time, snr_min, noise_start
    )

    # Intersect A ∩ B
    starts = [x for x in [gd_start, snr_start] if x is not None]
    stops = [x for x in [gd_stop, snr_stop] if x is not None]
    start_freq, stop_freq = None, None
    if starts and stops:
        start_freq = max(starts)
        stop_freq = min(stops)
        if start_freq >= stop_freq:
            start_freq, stop_freq = None, None

    # Fallback: if combined band is narrower than FWHM, GD criterion likely
    # failed (e.g. extreme sample). Use SNR-only.
    if start_freq is None or (stop_freq - start_freq) < fwhm_hz:
        if snr_start is not None:
            warn(logger, "GD smoothness criterion too restrictive, "
                           "falling back to SNR-only bandwidth.")
            start_freq, stop_freq = snr_start, snr_stop
        else:
            # No frequency where the sample clears the noise floor: there is nothing to
            # extract, and a band made up here would only hide that
            raise ValueError("No usable frequency band: the sample's amplitude stands three "
                             "times above the noise floor at no frequency. Check that the "
                             "sample trace holds a signal.")

    fmt = partial(eng, "Hz")
    logger.info(f"Detected frequency band: {fmt(start_freq)} to "
                f"{fmt(stop_freq)} ({fmt(stop_freq - start_freq)} range)")

    return start_freq, stop_freq

@stage
def calculate_fft(data: THzData,
                  n: int | None = None,
                  noise_start: float | None = None,
                  freq_min: float | None = FREQ_MIN) -> THzData:
    """Compute FFT of windowed time domain signals.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated
    n: int | None
        FFT size. If None, uses 2**16 or next power of 2 above signal length + 1 exponent
        for zero-padding (whichever is larger)
    noise_start: float | None
        Frequency in (Hz) from which up to the top of the spectrum only noise is expected, at least
        where the signal ends. The noise floor for the band detection is read there. None uses
        default_noise_start(). A value at or above the highest frequency of the traces is refused,
        one below signal_top() warned of, see check_noise_start().
    freq_min: float | None
        Lowest frequency, the usable band starts no lower than this, in (Hz). Default FREQ_MIN,
        0.2 THz.
        None keeps the detected start. The band never holds the 0 Hz bin.

    Returns
    -------
    THzData
        Data with frequency fields populated in windowed
    """
    if data.windowed is None:
        raise ValueError("Data must have 'windowed' populated. Run window() first.")

    time = data.windowed.time
    ref_time_signal = data.windowed.ref_time_signal
    sam_time_signal = data.windowed.sam_time_signal

    # Determine FFT size
    if n is None:
        min_n = 2 ** 16  # Minimum for good frequency resolution / phase unwrapping
        # At least 2x zero-padding (the +1 exponent) for signals exceeding min_n
        signal_based_n = 2 ** (int(np.ceil(np.log2(len(time)))) + 1)
        n = max(min_n, signal_based_n)
        if n > min_n:
            logger.info(f"Signal length ({len(time)}) requires n={n} (2**{int(np.log2(n))})")

    dt = (time[-1] - time[0]) / (len(time) - 1)
    frequency = np.fft.rfftfreq(n, dt)
    circular_frequency = 2 * np.pi * frequency

    ref_spectrum = np.fft.rfft(ref_time_signal, n=n)
    sam_spectrum = np.fft.rfft(sam_time_signal, n=n)

    measured_transfer_function = sam_spectrum / ref_spectrum

    default = noise_start is None
    if default and data.interpolated is not None:
        noise_start = default_noise_start(data)
    elif not default and data.interpolated is not None:
        problem = check_noise_start(data, noise_start)
        if problem is not None:
            warn(logger, problem)

    # Detect usable frequency range (GD smoothness ∩ SNR floor)
    delta_time = data.echoes.debug.delta_time if data.echoes else 0.0
    freq_range = _detect_frequency_band(
        frequency, ref_spectrum, sam_spectrum,
        measured_transfer_function, delta_time, noise_start=noise_start,
    )
    start, stop = freq_range
    if freq_min is not None and start < freq_min:
        if freq_min >= stop:
            raise ValueError(f"The lowest frequency {eng('Hz', freq_min)} lies above "
                             f"the detected band, which ends at {eng('Hz', stop)}.")
        start = freq_min
    # The 0 Hz bin carries no information about the sample, and the algorithms divide by frequency
    freq_range = (max(start, frequency[1]), stop)

    windowed_data = InterpolatedData(
        time=time,
        ref_time_signal=ref_time_signal,
        sam_time_signal=sam_time_signal,
        frequency=frequency,
        circular_frequency=circular_frequency,
        ref_spectrum=ref_spectrum,
        sam_spectrum=sam_spectrum,
        measured_transfer_function=measured_transfer_function,
        freq_range=freq_range,
        applied_window=data.windowed.applied_window,
        fft_length=int(n),
        noise_from=float(frequency[-1] / 2 if noise_start is None else noise_start),
        noise_from_default=default,
        freq_min=None if freq_min is None else float(freq_min),
    )
    df = (frequency[-1] - frequency[0]) / (len(frequency) - 1)
    logger.info(f"FFT computed with n={n}, df={eng('Hz', df)}, range: 0 to {eng('Hz', frequency[-1])}")

    return THzData(
        raw=data.raw,
        cut=data.cut,
        interpolated=data.interpolated,
        echoes=data.echoes,
        windowed=windowed_data,
    )
