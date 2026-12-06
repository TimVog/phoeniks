"""The order of a time axis, the same rule for a file and for arrays."""

import logging

import numpy as np

from .._warn import warn

logger = logging.getLogger(__name__)


def ordered(time: np.ndarray, signal: np.ndarray, name: str, position: str = "index",
            first: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """The trace with its time axis increasing strictly, as everything after load() expects.

    A time axis that decreases throughout, as from a scan run backwards, is reversed with a
    warning. Repeated time values, as from an encoder coarser than the step, keep the first of
    each with a warning. A time axis that changes direction, or holds nan, is refused: neither
    has one right reading, and a scan back and forth has to be split or averaged first.

    Parameters
    ----------
    time: np.ndarray
        Time axis in (s).
    signal: np.ndarray
        Signal, as long as time.
    name: str
        Name of the time axis, for the messages.
    position: str
        What a position along the axis is called in the messages, e.g. "data row".
    first: int
        The number of the first position in the messages.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        Time and signal, the time increasing strictly.
    """
    time = np.asarray(time, dtype=float)
    signal = np.asarray(signal)
    if np.any(np.isnan(time)):
        at = int(np.argmax(np.isnan(time))) + first
        raise ValueError(f"{name} holds nan at {position} {at}.")
    steps = np.diff(time)
    increasing, decreasing = steps > 0, steps < 0
    if np.any(increasing) and np.any(decreasing):
        first_way = increasing[np.argmax(increasing | decreasing)]
        turn = int(np.argmax(decreasing if first_way else increasing))
        raise ValueError(f"{name} changes direction at {position} {turn + 1 + first}. A scan "
                         f"back and forth has to be split or averaged first.")
    repeated = steps == 0
    if np.any(repeated):
        at = int(np.argmax(repeated)) + 1 + first
        warn(logger, f"{name} repeats {int(repeated.sum())} time values, the first at "
                       f"{position} {at}. The first value of each is kept.")
        keep = np.r_[True, ~repeated]
        time, signal = time[keep], signal[keep]
    if np.any(decreasing):
        warn(logger, f"{name} decreases throughout, as from a scan run backwards. It is read in "
                       f"reverse order.")
        time, signal = time[::-1], signal[::-1]
    return time, signal
