import logging

import numpy as np
from matplotlib.ticker import EngFormatter

from ..types import THzData, InterpolatedData

logger = logging.getLogger(__name__)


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
    windowed_data = InterpolatedData(
        time=time,
        ref_time_signal=ref_time_signal,
        sam_time_signal=sam_time_signal,
        frequency=frequency,
        circular_frequency=circular_frequency,
        ref_spectrum=ref_spectrum,
        sam_spectrum=sam_spectrum,
        measured_transfer_function=measured_transfer_function,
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
