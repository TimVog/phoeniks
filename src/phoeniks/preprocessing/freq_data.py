import logging

import numpy as np
from matplotlib.ticker import EngFormatter

from ..types import THzData, InterpolatedData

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

def _detect_frequency_band(frequency: np.ndarray, sam_freq: np.ndarray) -> tuple[float, float]:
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

def calculate_fft(data: THzData, n: int | None = None) -> THzData:
    """Compute FFT of windowed time domain signals.

    Parameters
    ----------
    data: THzData
        Data with windowed field populated
    n: int | None
        FFT size. If None, uses 2**16 or next power of 2 above signal length + 1 exponent
        for zero-padding (whichever is larger)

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

    # Detect frequency range where sam's amplitude spectrum is above the noise floor
    freq_range = _detect_frequency_band(frequency, sam_spectrum)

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
    )
    df = (frequency[-1] - frequency[0]) / (len(frequency) - 1)
    logger.info(f"FFT computed with n={n}, df={EngFormatter('Hz')(df)}, range: 0 to {EngFormatter('Hz')(frequency[-1])}")

    return THzData(
        raw=data.raw,
        cut=data.cut,
        interpolated=data.interpolated,
        echoes=data.echoes,
        windowed=windowed_data,
    )
