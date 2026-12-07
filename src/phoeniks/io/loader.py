import logging

import numpy as np
from matplotlib.ticker import EngFormatter

from .._warn import warn
from ..types import THzData, TimeDomainData
from ..utils.stage_warnings import stage
from .text import Trace
from .time_axis import ordered

logger = logging.getLogger(__name__)


@stage
def load(
    reference: tuple[np.ndarray, np.ndarray] | Trace,
    sample: tuple[np.ndarray, np.ndarray] | Trace,
    reference_time_offset: float | None = None,
    sample_time_offset: float | None = None,
) -> THzData:
    """Load the (averaged) reference and sample trace, each as (time in s, signal).

    Typically the time spans picoseconds to hundreds of picoseconds. The signal is in (V) or
    arbitrary units. A trace read with phoeniks.io.text (TraceFile.trace()) carries the file it
    came from, and a saved result keeps that file. A trace given as arrays is kept as given.

    Parameters
    ----------
    reference, sample: tuple[np.ndarray, np.ndarray] | Trace
        The trace's time axis in (s) and its signal.
    reference_time_offset, sample_time_offset: float | None
        Added to the trace's time axis in (s), when the time zero moved between the two
        measurements: a delay line moved by dx shifts it by 2 dx / c when a retroreflector
        passes the beam twice. Recorded in the result file. Default None, no shift.

    Returns
    -------
    THzData
        Container with raw TimeDomainData populated.
    """
    given = {}
    for role, trace in (("reference", reference), ("sample", sample)):
        if len(trace) != 2:
            raise ValueError(f"{role} must be a pair (time in s, signal), got {len(trace)} items.")
        time, signal = (np.array(values).ravel() for values in trace)
        given[role] = Trace(time.astype(float), signal, getattr(trace, "origin", None))
    reference_light_time, reference_signal = (values.copy() for values in given["reference"])
    sample_light_time, sample_signal = (values.copy() for values in given["sample"])
    for name, offset in (("reference_time_offset", reference_time_offset),
                         ("sample_time_offset", sample_time_offset)):
        if offset is not None and not np.isfinite(offset):
            raise ValueError(f"{name} must be a finite time in (s), got {offset!r}.")
    if reference_time_offset is not None:
        reference_light_time = reference_light_time + float(reference_time_offset)
    if sample_time_offset is not None:
        sample_light_time = sample_light_time + float(sample_time_offset)
    _check_consistent_length(
        reference_light_time, reference_signal, "reference_light_time", "reference_signal"
    )
    _check_consistent_length(
        sample_light_time, sample_signal, "sample_light_time", "sample_signal"
    )
    reference_light_time, reference_signal = ordered(
        reference_light_time, reference_signal, "reference_light_time")
    sample_light_time, sample_signal = ordered(
        sample_light_time, sample_signal, "sample_light_time")
    raw_data = TimeDomainData(
        ref_time=reference_light_time,
        ref_signal=reference_signal,
        sam_time=sample_light_time,
        sam_signal=sample_signal,
        ref_time_offset=None if reference_time_offset is None else float(reference_time_offset),
        sam_time_offset=None if sample_time_offset is None else float(sample_time_offset),
        ref_given=given["reference"],
        sam_given=given["sample"],
    )
    data = THzData(raw=raw_data)
    _check_min_length(data.raw.ref_time, "reference_light_time")
    _check_seconds(data.raw.ref_time, "reference")
    _check_duration(data.raw.ref_time, "reference_light_time")

    _check_min_length(data.raw.sam_time, "sample_light_time")
    _check_seconds(data.raw.sam_time, "sample")
    _check_duration(data.raw.sam_time, "sample_light_time")
    return data


def _check_seconds(light_time: np.ndarray, role: str, max_duration: float = 1e-6) -> None:
    """Refuses a time axis that cannot be in seconds. A THz trace spans picoseconds to a few
    nanoseconds; times given in ps or fs, or a delay in mm, span seconds or more when read as
    seconds, and would be computed into nonsense."""
    total_duration = float(np.max(light_time) - np.min(light_time))
    if total_duration > max_duration:
        raise ValueError(
            f"the {role}'s time axis spans {total_duration:g} s, far longer than any THz trace. "
            "phoeniks takes the time in seconds: multiply times in ps by 1e-12 and in fs by 1e-15, "
            "and convert a delay in mm to light time first.")


def _check_duration(light_time: np.ndarray, name: str, max_duration: float = 2e-9) -> None:
    """Checks if the duration of the time axis is suspiciously long (maybe wrong scaling factor or unit).

    Parameters
    ----------
    light_time: np.ndarray
        Time axis in (s).
    name: str
        Name of the time axis.
    max_duration: float
        Max. duration which is common for most THz-TDS
    """
    total_duration = np.max(light_time) - np.min(light_time)
    if total_duration > max_duration:
        warn(logger,
            f"The total duration of your {name} is {EngFormatter('s')(total_duration)}, "
            f"which is untypical for THz-Time Domain Spectroscopy traces. Are you sure that you entered "
            f"the light-time (typically picosecond scale) and not spatial delay (in millimeter)?"
        )


def _check_min_length(light_time: np.ndarray, name_time: str, min_length: int = 5) -> None:
    """Checks if there are enough samples available for processing.

    Parameters
    ----------
    light_time: np.ndarray
        Time axis in (s).
    name_time: str
        Name of the time axis.
    min_length: int
        Minimum number of samples required for processing.
    """
    if len(light_time) < min_length:
        raise ValueError(f"{name_time} is less than {min_length} samples long. Cannot proceed!")


def _check_consistent_length(
    light_time: np.ndarray, signal: np.ndarray, name_time: str, name_signal: str
) -> None:
    """Checks if the length of time and signal axis are equal.

    Parameters
    ----------
    light_time: np.ndarray
        Time axis in (s).
    signal: np.ndarray
        Signal axis in (V).
    name_time: str
        Name of the time axis.
    name_signal: str
        Name of the signal axis.
    """
    if len(light_time) != len(signal):
        raise ValueError(
            f"{name_time} and {name_signal} are not equal in their array length. Cannot proceed!"
        )
