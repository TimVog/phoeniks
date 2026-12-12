import logging

import numpy as np
from scipy.interpolate import CubicSpline

from .._warn import warn
from ..io.result_header import writable
from ..types import InterpolatedData, THzData
from ..utils.filtering import butter_filter
from ..utils.stage_warnings import stage
from ..utils.units import eng

logger = logging.getLogger(__name__)

# Two time steps closer than this, relative, are the same step. A time column written with a
# few significant digits, or a clock a hair off its nominal rate, differs from the nominal step
# by far less, so a measured 33.3333322 fs counts as the 33.3333333 fs a 15 THz grid needs.
SAME_STEP = 1e-6

# Time steps more uneven than this, the typical step over the smallest, are no jitter: a sweep
# slowing down towards its turning points, finer steps around the pulse, or a glitch in the time
# axis. A trace that uneven puts the grid on the step that only FINE_PERCENTILE % of its steps
# undercut, which keeps a finely sampled part unless it is a handful of points.
UNEVEN = 10
FINE_PERCENTILE = 1


def grid_step(time: np.ndarray) -> float:
    """The step a trace asks of the common time grid, in (s): its smallest, or for steps more
    uneven than UNEVEN the FINE_PERCENTILE percentile of its steps."""
    steps = np.diff(time)
    smallest = float(np.min(steps))
    if np.median(steps) > UNEVEN * smallest:
        return float(np.percentile(steps, FINE_PERCENTILE))
    return smallest


def typical_step(time: np.ndarray) -> float:
    """A trace's typical time step in (s), the median of its steps."""
    return float(np.median(np.diff(time)))


@stage
def interpolate(data: THzData, max_frequency: float | None = None, resample: bool = True) -> THzData:
    """
    Interpolate data on general time axis with equidistant steps.

    Parameters
    ----------
    data: THzData
        containing the processing step "cut".
    max_frequency: float | None
        If resample is true and the data is sampled finer than max_frequency needs, low-pass
        filter and resample to it (downsampling). Default None keeps the measured step, as
        extract() and the GUI do without a noise start, see BandwidthConfig.grid_max_frequency().
    resample: bool
        Whether data sampled finer than max_frequency needs is resampled. False keeps the
        measured step.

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

    if max_frequency is None:
        resample = False
    else:
        # As the result file can state it, a few units in the last place at most
        max_frequency = writable(max_frequency, "THz")
    for role, time in (("reference", data.cut.ref_time), ("sample", data.cut.sam_time)):
        steps = np.diff(time)
        if typical_step(time) > UNEVEN * np.min(steps):
            warn(logger, f"The {role}'s time steps are uneven: the smallest {eng('s', np.min(steps))}, "
                         f"the typical {eng('s', typical_step(time))}. The common time grid takes "
                         f"{eng('s', grid_step(time))}, finer than 99 % of its steps.")
    dt_data = min(grid_step(data.cut.ref_time), grid_step(data.cut.sam_time))

    if resample and dt_data < 1 / (2 * max_frequency) * (1 - SAME_STEP):
        dt = 1 / (2 * max_frequency)
        # Anti-alias filter before downsampling, each trace with a filter for its own step
        ref_signal = _low_pass(data.cut.ref_time, data.cut.ref_signal, dt, max_frequency)
        sam_signal = _low_pass(data.cut.sam_time, data.cut.sam_signal, dt, max_frequency)
        # Info rather than a warning: max_frequency is the caller's choice, and above it only
        # noise is expected
        logger.info(
            f"Resampled from {eng('s', dt_data)} to {eng('s', dt)}, keeps "
            f"frequencies up to {eng('Hz', max_frequency)}. Set 'resample'=False or a "
            f"higher 'max_frequency' to keep the measured step."
        )
    else:
        dt = dt_data
        ref_signal = data.cut.ref_signal
        sam_signal = data.cut.sam_signal

    # Counted rather than np.arange(t_min, t_max, dt), which leaves out t_max and, depending on
    # rounding in dt, the last measured point with it. A last point past t_max by rounding
    # alone is put back onto t_max.
    count = int(np.floor((t_max - t_min) / dt + SAME_STEP)) + 1
    general_time = t_min + dt * np.arange(count)
    general_time[-1] = min(general_time[-1], t_max)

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
        max_frequency=float(max_frequency) if resample else None,
    )
    return THzData(raw=data.raw, cut=data.cut, interpolated=interpolated_data)


def _low_pass(time: np.ndarray, signal: np.ndarray, dt_grid: float,
              max_frequency: float) -> np.ndarray:
    """signal low-pass filtered at max_frequency, the filter designed for the trace's own step.
    A trace sampled no finer than the grid holds nothing above max_frequency and is returned
    as it is. Reference and sample can be recorded with different steps, and a filter designed
    for one step cuts at the wrong frequency on the other."""
    dt_own = grid_step(time)
    if dt_own < dt_grid * (1 - SAME_STEP):
        return butter_filter(signal, 1 / dt_own, highcut=max_frequency)
    return signal
