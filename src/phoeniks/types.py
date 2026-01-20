from dataclasses import dataclass

import numpy as np


@dataclass
class TimeDomainData:
    """Stores raw data loaded from file.

    Attributes
    ----------
    ref_time : np.ndarray
        Reference trace, x-axis values (time) in light time (s)
    ref_signal : np.ndarray
        Reference trace, y-axis values (amplitude) in time domain (V)
    sam_time : np.ndarray
        Sample trace, x-axis values (time) in light time (s)
    sam_signal : np.ndarray
        Sample trace, y-axis values (amplitude) in time domain (V)
    """
    ref_time: np.ndarray
    ref_signal: np.ndarray
    sam_time: np.ndarray
    sam_signal: np.ndarray


@dataclass
class InterpolatedData:
    """Stores interpolated data in time and frequency domain.

    Attributes
    ----------
    time : np.ndarray
        Global interpolated light time, x-axis values (time) in (s)
    ref_time_signal : np.ndarray
        Reference trace (interpolated), y-axis values (amplitude) in time domain (V)
    sam_time_signal : np.ndarray
        Sample trace (interpolated), y-axis values (amplitude) in time domain (V)
    frequency : np.ndarray | None
        Global interpolated frequency, x-axis values (frequency) in frequency domain (Hz)
    circular_frequency : np.ndarray | None
        Global circular frequency (ω=f*2pi), x-axis values (frequency) in frequency domain (rad/s)
    ref_spectrum : np.ndarray | None
        Reference spectrum (interpolated), y-axis values (complex) in frequency domain (V)
    sam_spectrum : np.ndarray | None
        Sample spectrum (interpolated), y-axis values (complex) in frequency domain (V)
    measured_transfer_function : np.ndarray | None
        Measured transfer function (H = sam / ref), y-axis values (complex) in frequency domain
    """

    time: np.ndarray
    ref_time_signal: np.ndarray
    sam_time_signal: np.ndarray
    frequency: np.ndarray | None = None
    circular_frequency: np.ndarray | None = None
    ref_spectrum: np.ndarray | None = None
    sam_spectrum: np.ndarray | None = None
    measured_transfer_function: np.ndarray | None = None


@dataclass
class ThicknessResult:
    """Stores thickness results.

    Attributes
    ----------
    value : float
        Thickness in (m)
    method : str
        Used method to calculate thickness
    """

    value: float
    method: str


@dataclass
class OptimizedResult:
    """Stores the extraction results obtained by numerical optimization.

    Attributes
    ----------
    n : np.ndarray
        Real part of refractive index
    k : np.ndarray
        Imaginary part of refractive index (extinction coefficient)
    alpha : np.ndarray
        Absorption coefficient in (cm^-1)
    model : str
        Transfer function model used (e.g. "3_echoes", "infinite")
    error_function : str
        Error function used (e.g. "duvillaret")
    optimization_algorithm : str
        Optimizer used (e.g. "TNC")
    """
    n: np.ndarray
    k: np.ndarray
    alpha: np.ndarray
    model: str
    error_function: str
    optimization_algorithm: str


@dataclass
class InitialResult:
    """Stores the initial (non-optimized) extraction results obtained by analytical approximation.

    Attributes
    ----------
    n : np.ndarray
        Real part of refractive index
    k : np.ndarray
        Extinction coefficient
    alpha : np.ndarray
        Absorption coefficient in (1/cm)
    phase_offset : int | None
        Number of 2pi offsets applied during phase correction if activated
    """
    n: np.ndarray
    k: np.ndarray
    alpha: np.ndarray
    phase_offset: int | None = None

@dataclass
class THzData:
    """Container dataclass for the THz-TDS processing pipeline.

    Only `raw` is required. Other attributes are populated as
    processing progresses and are None until that stage completes.

    Attributes
    ----------
    raw : TimeDomainData
        Raw time domain data.
    cut : TimeDomainData | None
        Cut time domain data.
    interpolated: InterpolatedData | None
        Interpolated data with shared time/frequency axes.
    windowed: InterpolatedData | None
        Windowed time domain data based on interpolated data.
    thickness: ThicknessResult | None
        Thickness determination result.
    initial: InitialResult | None
        Initial optical constants with approximate analytical formula.
    optimized: OptimizedResult | None
        Extracted optical constants after numerical optimization.
    """

    raw: TimeDomainData
    cut: TimeDomainData | None = None
    interpolated: InterpolatedData | None = None
    windowed: InterpolatedData | None = None
    thickness: ThicknessResult | None = None
    initial: InitialResult | None = None
    optimized: OptimizedResult | None = None
