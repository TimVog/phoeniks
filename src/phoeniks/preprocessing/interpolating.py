import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.interpolate import CubicSpline

from ..types import InterpolatedData, THzData
from ..utils.filtering import butter_filter

logger = logging.getLogger(__name__)


def interpolate(data: THzData, max_frequency: float = 30e12, resample: bool = True) -> THzData:
    """
    Interpolate data on general time axis with equidistant steps.

    Parameters
    ----------
    data: THzData
        containing the processing step "cut".
    max_frequency: float
        If resample is true and data is above max_frequency, resample with max_frequency (i.e. downsampling).
    resample: bool
        Check if sampling rate is too high for typical THz data.

    Returns
    -------
    THzData
        Container with InterpolatedData populated.
    """
    # Input validation
    if not isinstance(data, THzData):
        raise TypeError("'data' must be a THzData dataclass.")
    if data.cut is None:
        raise ValueError("The THzData 'data' does not contain the processing step 'cut'.")

    # Find general begin and end of time range which covers both time axis fully
    t_min = min(min(data.cut.ref_time), min(data.cut.sam_time))
    t_max = max(max(data.cut.ref_time), max(data.cut.sam_time))

    dt_nyquist = 1 / (2 * max_frequency)
    dt_data = min(np.min(np.diff(data.cut.ref_time)), np.min(np.diff(data.cut.sam_time)))

    if dt_data < dt_nyquist and resample:
        dt = dt_nyquist
        # Anti-alias filter before downsampling
        fs_original = 1 / dt_data
        ref_signal = butter_filter(data.cut.ref_signal, fs_original, highcut=max_frequency)
        sam_signal = butter_filter(data.cut.sam_signal, fs_original, highcut=max_frequency)
        logger.warning(
            f"Data supports {EngFormatter('Hz')(1 / (2 * dt_data))} but resampling to {EngFormatter('Hz')(max_frequency)}.\n"
            f"If you expect signal beyond {EngFormatter('Hz')(max_frequency)}, set 'resample'=False or "
            f"increase 'max_frequency' to preserve original resolution.\n"
            f"If you **don't** expect signal beyond {EngFormatter('Hz')(max_frequency)}, this downsampling will accelerate processing."
        )
    else:
        dt = dt_data
        ref_signal = data.cut.ref_signal
        sam_signal = data.cut.sam_signal

    general_time = np.arange(t_min, t_max, dt)

    cs_ref = CubicSpline(data.cut.ref_time, ref_signal)
    cs_sam = CubicSpline(data.cut.sam_time, sam_signal)

    ref_interp = cs_ref(general_time)
    sam_interp = cs_sam(general_time)

    # Cubic splines explodes when used for extrapolation, set values outside original time range to 0.
    ref_interp[
        (general_time < min(data.cut.ref_time)) | (general_time > max(data.cut.ref_time))
    ] = 0
    sam_interp[
        (general_time < min(data.cut.sam_time)) | (general_time > max(data.cut.sam_time))
    ] = 0

    interpolated_data = InterpolatedData(
        time=general_time,
        ref_time_signal=ref_interp,
        sam_time_signal=sam_interp,
        frequency=None,
        circular_frequency=None,
        ref_spectrum=None,
        sam_spectrum=None,
        measured_transfer_function=None,
    )
    return THzData(raw=data.raw, cut=data.cut, interpolated=interpolated_data)
