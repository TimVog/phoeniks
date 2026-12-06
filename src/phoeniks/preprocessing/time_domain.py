import logging

import numpy as np
from matplotlib.ticker import EngFormatter

from ..types import THzData, TimeDomainData
from ..utils.stage_warnings import stage

logger = logging.getLogger(__name__)


def _slice_array(
    time: np.ndarray, signal: np.ndarray, start: float | None, stop: float | None, name: str
) -> tuple[np.ndarray, np.ndarray]:
    """Slice time/signal arrays between start and stop, both included."""
    new_signal = signal[np.argsort(time)]
    new_time = time[np.argsort(time)]
    if start is not None and stop is not None and start >= stop:
        raise ValueError(f"start={EngFormatter('s')(start)} of '{name}' has to lie before its "
                         f"stop={EngFormatter('s')(stop)}.")
    if start is not None:
        if start < np.min(new_time):
            logger.info(
                f"start={EngFormatter('s')(start)} is before the data range "
                f"({EngFormatter('s')(np.min(new_time))}). Clipping to start of data."
            )
            start_idx = np.zeros(1, dtype=int)
        elif start > np.max(new_time):
            raise ValueError(
                f"start={EngFormatter('s')(start)} is outside the time array of '{name}'\n"
                f"which is specified from {EngFormatter('s')(np.min(time))} to "
                f"{EngFormatter('s')(np.max(time))}."
            )
        else:
            start_idx = np.array([np.searchsorted(new_time, start, side="left")])
    else:
        start_idx = np.zeros(1, dtype=int)
    if stop is not None:
        if stop > np.max(new_time):
            logger.info(
                f"stop={EngFormatter('s')(stop)} is after the data range "
                f"({EngFormatter('s')(np.max(new_time))}). Clipping to end of data."
            )
            stop_idx = np.array([len(new_time)])
        elif stop < np.min(new_time):
            raise ValueError(
                f"stop={EngFormatter('s')(stop)} is outside the time array of '{name}'\n"
                f"which is specified from {EngFormatter('s')(np.min(time))} to "
                f"{EngFormatter('s')(np.max(time))}."
            )
        else:
            # Past the last point at or before stop, which may be the last point itself
            stop_idx = np.array([np.searchsorted(new_time, stop, side="right")])
    else:
        stop_idx = np.array([len(time)])
    return new_time[start_idx[0] : stop_idx[0]], new_signal[start_idx[0] : stop_idx[0]]


@stage
def cut_time(
    data: THzData,
    start: float | None = None,
    stop: float | None = None,
    start_ref: float | None = None,
    stop_ref: float | None = None,
    start_sam: float | None = None,
    stop_sam: float | None = None,
) -> THzData:
    """This function cuts the reference and sample traces.
    You can either specify a global start/stop time
    **OR**
    a specific (different) start stop time for reference and sample trace separately.

    Parameters
    ----------
    data: THzData
        containing the processing step "raw".
    start: float
        specifying the global start time in (s).
    stop: float
        specifying the global stop time in (s).
    start_ref: float
        specifying the reference start time in (s).
    stop_ref: float
        specifying the reference stop time in (s).
    start_sam: float
        specifying the sample start time in (s).
    stop_sam: float
        specifying the sample stop time in (s).

    Returns
    -------
    THzData
        Container with cut TimeDomainData populated.
    """
    # Input validation
    if not isinstance(data, THzData):
        raise TypeError("'data' must be a THzData dataclass.")
    if not hasattr(data, "raw"):
        raise ValueError("The THzData 'data' does not contain the processing step 'raw'.")
    if start is not None and ((start_ref is not None) or (start_sam is not None)):
        raise ValueError(
            "You need to either specify a global start value 'start', "
            "or a separate start value for reference and sample trace called 'start_ref' and 'start_sam', "
            "but you cannot specify 'start' AND ('start_ref' or 'start_sam')."
        )
    if stop is not None and ((stop_ref is not None) or (stop_sam is not None)):
        raise ValueError(
            "You need to either specify a global stop value 'stop', "
            "or a separate start value for reference and sample trace called 'stop_ref' and 'stop_sam', "
            "but you cannot specify 'stop' AND ('stop_ref' or 'stop_sam')."
        )
    all_params = [start, stop, start_ref, stop_ref, start_sam, stop_sam]
    if all_params.count(None) == len(all_params):
        logger.info("No start/stop values were specified, return the data untouched.")
        return THzData(raw=data.raw, cut=data.raw)
    # Cut data according to given start/stop values
    # A separate value where one is given, else the global one. 0 s is a time like any other,
    # so "given" means not None.
    def given(own, common):
        return own if own is not None else common

    ref_time, ref_signal = _slice_array(data.raw.ref_time, data.raw.ref_signal,
                                        given(start_ref, start), given(stop_ref, stop), "ref")
    sam_time, sam_signal = _slice_array(data.raw.sam_time, data.raw.sam_signal,
                                        given(start_sam, start), given(stop_sam, stop), "sam")
    cut_data = TimeDomainData(
        ref_time=ref_time,
        ref_signal=ref_signal,
        sam_time=sam_time,
        sam_signal=sam_signal,
    )
    return THzData(raw=data.raw, cut=cut_data)
