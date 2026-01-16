import logging

import numpy as np
from scipy.signal import sosfiltfilt, butter
from matplotlib.ticker import EngFormatter

logger = logging.getLogger(__name__)

def butter_filter(trace: np.ndarray,
                   sampling_frequency: float,
                   lowcut: float | None = None,
                   highcut: float | None = None,
                   order: int = 5) -> np.ndarray:
    """
    Applies a butterworth filter for low-, high- or bandpass applications.

    Parameters
    ----------
    trace: np.ndarray
        trace to be filtered.
    sampling_frequency: float
        Sampling frequency (trace must have equidistant timesteps).
    lowcut: float | None
        If lowcut should be applied, can be given as float.
    highcut: float | None
        If highcut should be applied, can be given as float.
    order: int
        Filter order.

    Returns
    -------
    np.ndarray
        Filtered trace.
    """
    sos = _butter_coeff(sampling_frequency, lowcut, highcut, order=order)
    y = sosfiltfilt(sos, trace, padtype=None)
    return y


def _butter_coeff(sampling_frequency: float,
                  lowcut: float | None = None,
                  highcut: float | None = None,
                  order: int = 5) -> np.ndarray:
    """
    Creates coefficients for a butterworth filter.

    Parameters
    ----------
    sampling_frequency: float
        Sampling frequency (trace must have equidistant timesteps).
    lowcut: float | None
        If lowcut should be applied, can be given as float.
    highcut: float | None
        If highcut should be applied, can be given as float.
    order: int
        Filter order.

    Returns
    -------
    np.ndarray
        Second-order sections representation of the IIR filter.
    """
    nyquist_frequency = 0.5 * sampling_frequency
    if highcut is not None and highcut > nyquist_frequency:
        logger.warning(f"{EngFormatter('Hz')(highcut)} > Nyquist-frequency ({EngFormatter('Hz')(nyquist_frequency)}), "
              "ignoring parameter.")
        highcut = None
    if lowcut is not None and highcut is not None:
        # Bandpass filter
        if lowcut > highcut:
            raise ValueError(
                f"Lowcut is bigger than highcut! {EngFormatter('Hz')(lowcut)} > {EngFormatter('Hz')(highcut)}")
        low = lowcut / nyquist_frequency
        high = highcut / nyquist_frequency
        sos = butter(order, [low, high], analog=False, btype='band', output='sos')
    elif highcut is not None:
        # Low pass filter
        low = highcut / nyquist_frequency
        sos = butter(order, low, analog=False, btype='low', output='sos')
    elif lowcut is not None:
        # High pass filter
        high = lowcut / nyquist_frequency
        sos = butter(order, high, analog=False, btype='high', output='sos')
    else:
        raise NotImplementedError("Lowcut and highcut need to be specified either with a frequency or 'None'.")
    return sos