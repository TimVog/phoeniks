import logging

import numpy as np
from matplotlib.ticker import EngFormatter

from ..types import THzData, TimeDomainData
from .time_axis import ordered

logger = logging.getLogger(__name__)


def load(
    reference_light_time: np.ndarray,
    reference_signal: np.ndarray,
    sample_light_time: np.ndarray,
    sample_signal: np.ndarray,
    reference_time_offset: float | None = None,
    sample_time_offset: float | None = None,
) -> THzData:
    """Load 1-D arrays of the (averaged) reference and sample trace with their associated time axis in light_time (s).
    Typically, the light_time range is from picoseconds to hundreds of picoseconds. The signal is in (V) or other,
    arbitrary units, and shows the signal in time domain.

    Parameters
    ----------
    reference_light_time: np.ndarray
        Reference trace time axis (s)
    reference_signal: np.ndarray
        Reference trace amplitude (V)
    sample_light_time: np.ndarray
        Sample trace time axis (s)
    sample_signal: np.ndarray
        Sample trace amplitude (V)
    reference_time_offset, sample_time_offset: float | None
        Added to the trace's time axis in (s), when the time zero moved between the two
        measurements: a delay line moved by dx shifts it by 2 dx / c when a retroreflector
        passes the beam twice. Recorded in the result file. Default None, no shift.

    Returns
    -------
    THzData
        Container with raw TimeDomainData populated.
    """
    reference_light_time = np.array(reference_light_time, dtype=float).ravel()
    reference_signal = np.array(reference_signal).ravel()
    sample_light_time = np.array(sample_light_time, dtype=float).ravel()
    sample_signal = np.array(sample_signal).ravel()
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
    )
    data = THzData(raw=raw_data)
    _check_min_length(data.raw.ref_time, "reference_light_time")
    _check_duration(data.raw.ref_time, "reference_light_time")

    _check_min_length(data.raw.sam_time, "sample_light_time")
    _check_duration(data.raw.sam_time, "sample_light_time")
    return data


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
        logger.warning(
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
