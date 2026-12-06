import logging

import numpy as np
from matplotlib.ticker import EngFormatter
from scipy.signal import get_window

from .._warn import warn
from ..types import AppliedWindow, InterpolatedData, THzData
from ..utils.signal import find_time_delay
from ..utils.stage_warnings import stage
from .echo_analysis import analyze_echoes

logger = logging.getLogger(__name__)


@stage
def window(
    data: THzData,
    auto_detect: bool = True,
    window_start: float | None = None,
    window_end: float | None = None,
    t_rolloff: float = 5e-12,
    **kwargs,
) -> THzData:
    """Apply window to interpolated time domain data.

    If auto_detect=True:
        - Calls analyze_echoes() to find window suggestions
    If auto_detect=False:
        - Uses provided window_start and window_end parameters

    Parameters
    ----------
    data : THzData
        Data with interpolated field populated
    auto_detect : bool
        If True, use analyze_echoes() to determine window bounds
    window_start : float | None
        Start of 100% region in (s), required if auto_detect=False
    window_end : float | None
        End of 100% region in (s), required if auto_detect=False
    t_rolloff : float
        Roll-off time in (s)
    **kwargs
        Passed to analyze_echoes() if auto_detect=True

    Returns
    -------
    THzData
        Data with windowed field populated
    """
    if data.interpolated is None:
        raise ValueError("Data must have 'interpolated' populated. Run interpolate() first.")

    if auto_detect:
        if data.echoes is None:
            data = analyze_echoes(data, **kwargs)
        window_start = data.echoes.window_start_suggestion
        window_end = data.echoes.window_end_suggestion
    else:
        if window_start is None:
            raise ValueError("'window_start' must be provided when 'auto_detect' is False.")
        if window_end is None:
            raise ValueError("'window_end' must be provided when 'auto_detect' is False.")

    time = data.interpolated.time

    # Calculate delta time between ref and sam main pulse
    delta_time, _, _ = find_time_delay(data.interpolated.time,
                                         data.interpolated.ref_time_signal,
                                         data.interpolated.sam_time_signal)
    dt = data.interpolated.time[1] - data.interpolated.time[0]
    roll_samples = round(delta_time / dt)

    # Calculate Tukey alpha parameter
    # 100% flat region length:
    flat_length = window_end - window_start
    # Total window: rolloff + flat + rolloff
    window_length = 2 * t_rolloff + flat_length
    # Tukey alpha: roll-on = alpha * W / 2 = t_rolloff
    # => alpha = 2 * t_rolloff / W
    alpha = 2 * t_rolloff / window_length

    # Find indices for sam window (including roll-off)
    sam_window_start = window_start - t_rolloff
    start_idx = np.searchsorted(time, sam_window_start)
    # The window's full length in samples, counted on past the end of the trace where it
    # reaches beyond. A window built on what is left instead would be squeezed: its flat part
    # would end early, without a word. Built at full length and cut at the end of the trace,
    # it keeps its flat part, and only the part past the trace is missing.
    window_stop = window_end + t_rolloff
    if window_stop > time[-1]:
        n_points = len(time) - 1 + int(np.ceil((window_stop - time[-1]) / dt)) - start_idx
        missing = window_stop - time[-1]
        if window_end > time[-1]:
            warn(logger, f"The window's flat part reaches {EngFormatter('s')(window_end - time[-1])} "
                           f"past the end of the trace and is cut there, with no roll-off.")
        else:
            warn(logger, f"The window's roll-off reaches {EngFormatter('s')(missing)} past the "
                           f"end of the trace and is cut there. Its flat part is kept.")
    else:
        n_points = np.searchsorted(time, window_stop) - start_idx
    stop_idx = min(len(time), start_idx + n_points)

    # Check if start_window is too early
    if start_idx == 0 and sam_window_start < time[0]:
        raise ValueError("Window starts before time axis")

    # Check if ref window would wrap around
    if start_idx < roll_samples:
        raise ValueError(
            f"Reference window would start before time axis. "
            f"Need {roll_samples} samples margin, but only {start_idx} available. "
            f"Reduce 't_rolloff' or extend time range to the left."
        )

    # Create sam window
    tukey_window = get_window(("tukey", alpha), n_points, fftbins=False)
    sam_window = np.zeros(len(time))
    sam_window[start_idx:stop_idx] = tukey_window[:stop_idx - start_idx]

    # Create ref window by rolling left (earlier in time)
    ref_window = np.roll(sam_window, -roll_samples)

    logger.info(
        f"Window 100% region: {EngFormatter('s')(window_start)} to {EngFormatter('s')(window_end)}"
    )
    logger.info(f"Window roll-off: {EngFormatter('s')(t_rolloff)}")

    windowed_data = InterpolatedData(
        time=time,
        ref_time_signal=data.interpolated.ref_time_signal * ref_window,
        sam_time_signal=data.interpolated.sam_time_signal * sam_window,
        frequency=None,
        circular_frequency=None,
        ref_spectrum=None,
        sam_spectrum=None,
        measured_transfer_function=None,
        freq_range=None,
        applied_window=AppliedWindow(start=window_start, end=window_end, t_rolloff=t_rolloff,
                                     source="algorithm" if auto_detect else "user"),
    )
    return THzData(
        raw=data.raw,
        cut=data.cut,
        interpolated=data.interpolated,
        echoes=data.echoes,
        windowed=windowed_data,
    )


def windowed_delay(data: THzData) -> float:
    """The group delay of the windowed sample pulse behind the windowed reference pulse, in (s).

    The envelope delay of utils.signal.find_time_delay, positive for an index above the ambient index.
    """
    windowed = data.windowed
    return find_time_delay(windowed.time, windowed.ref_time_signal, windowed.sam_time_signal)[0]


def echo_cutoff(data: THzData) -> float:
    """How long after the sample's main pulse an echo can arrive and still be modeled, in (s).

    Up to the window's echo limit, the middle of its trailing roll-off. Windowed data that does
    not record its window reaches to the end of the trace.
    """
    windowed = data.windowed
    peak = windowed.time[np.argmax(np.abs(windowed.sam_time_signal))]
    if windowed.applied_window is None:
        return windowed.time[-1] - peak
    return windowed.applied_window.echo_limit - peak


def echoes_in_window(data: THzData) -> int:
    """How many echoes the model takes: the resolved echoes up to the window's echo limit.

    A thin sample, whose echoes overlap the main pulse and are not resolved one by one, keeps the
    count the echo analysis assumed for it. So does windowed data without a recorded window.
    """
    echoes, applied = data.echoes, data.windowed.applied_window
    if len(echoes.echo_times) == 0 or applied is None:
        return echoes.n_echoes
    return int(np.count_nonzero(echoes.echo_times <= applied.echo_limit))
