from dataclasses import dataclass
from typing import Literal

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
        Global circular frequency (omega=f*2pi), x-axis values (frequency) in frequency domain (rad/s)
    ref_spectrum : np.ndarray | None
        Reference spectrum (interpolated), y-axis values (complex) in frequency domain (V)
    sam_spectrum : np.ndarray | None
        Sample spectrum (interpolated), y-axis values (complex) in frequency domain (V)
    measured_transfer_function : np.ndarray | None
        Measured transfer function (H = sam / ref), y-axis values (complex) in frequency domain
    freq_range : tuple[float, float] | None
        Frequency range of sample's amplitude in frequency domain above the noise floor, start and end frequency in (Hz)
    """
    time: np.ndarray
    ref_time_signal: np.ndarray
    sam_time_signal: np.ndarray
    frequency: np.ndarray | None = None
    circular_frequency: np.ndarray | None = None
    ref_spectrum: np.ndarray | None = None
    sam_spectrum: np.ndarray | None = None
    measured_transfer_function: np.ndarray | None = None
    freq_range: tuple[float, float] | None = None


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
class EchoAnalysisResult:
    """Stores echo analysis results.

    Attributes
    ----------
    has_echo : bool
        Whether the echo analysis detected at least one echo.
    n_echoes : int
        Number of echoes detected (0 if no echo detected).
    echo_times : np.ndarray
        Time location of echoes in (s). Empty array if no echo detected.
    echo_amplitudes : np.ndarray
        Amplitudes of echoes in (V). Empty array if no echo detected.
    window_start_suggestion : float
        Suggested window start time in (s). Covers only main pulse and margin if no echo detected.
    window_end_suggestion : float
        Suggested window end time in (s). Covers only main pulse and margin if no echo detected.
    n : float | None
        Estimated mean refractive index from physical constraints due to echo position and amplitude
    d : float | None
        Estimated thickness in (m) from physical constraints due to echo position and amplitude
    alpha : float | None
        Estimated alpha in (1/m) from physical constraints due to echo position and amplitude
    """
    has_echo: bool
    n_echoes: int
    echo_times: np.ndarray
    echo_amplitudes: np.ndarray
    window_start_suggestion: float
    window_end_suggestion: float
    n: float | None
    d: float | None
    alpha: float | None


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
        Absorption coefficient in (1/cm)
    n_echoes : int
        Number of echoes used in transfer function (0 if no echo detected).
    error_function : str
        Error function used (e.g. "duvillaret")
    optimization_algorithm : str
        Optimizer used (e.g. "TNC")
    """
    n: np.ndarray
    k: np.ndarray
    alpha: np.ndarray
    n_echoes: int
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
class Layer:
    """Defines a single layer in a multi-layer stack.

    Layers with identical names are treated as the same material and share
    optical constants during extraction. This allows modeling symmetric
    geometries like cuvettes (quartz-liquid-quartz) where both quartz
    windows have the same n and k.

    Attributes
    ----------
    name : str
        Material identifier. Layers with identical names share the same n, k.
        Default "sample" for single-layer convenience.
    thickness : float | None
        Layer thickness in (m). Required for multi-layer stacks.
        For single-layer, None enables automatic thickness extraction.
    material : Literal["solve"] | THzData | np.ndarray
        Optical constants specification:
        - "solve": Unknown material, optimize for n and k (default)
        - THzData: Use extracted n, k from previous measurement
        - np.ndarray: User-provided array, shape (len(omega), 2) with columns [n, k]
    """
    name: str = "sample"
    thickness: float | None = None
    material: Literal["solve"] | "THzData" | np.ndarray = "solve"


@dataclass
class LayerStack:
    """Configuration for sample geometry.

    Defines the layer structure for extraction. Layers are ordered in beam
    propagation direction (first layer is where the THz pulse enters).

    For single-layer samples, create a LayerStack with one Layer.
    Thickness can be omitted to enable automatic extraction.

    For multi-layer samples, all thicknesses must be provided.
    Exactly one material type (identified by name) can be marked for solving.

    Attributes
    ----------
    layers : list[Layer]
        Ordered list of layers in beam propagation direction.
    n_ambient : float
        Refractive index of surrounding medium. Default 1.00027 (air at THz frequencies).
    """
    layers: list[Layer]
    n_ambient: float = 1.00027


@dataclass
class THzData:
    """Container for THz-TDS measurement data and processing results.

    Only `raw` is required. Other attributes are populated as
    processing progresses and are None until that stage completes.

    Attributes
    ----------
    raw : TimeDomainData
        Raw time domain data.
    cut : TimeDomainData | None
        Cut time domain data.
    interpolated : InterpolatedData | None
        Interpolated data with shared time/frequency axes.
    echoes : EchoAnalysisResult | None
        Echo analysis results.
    windowed : InterpolatedData | None
        Windowed time domain data based on interpolated data.
    thickness : ThicknessResult | None
        Thickness determination result.
    initial : InitialResult | None
        Initial optical constants from analytical approximation.
    optimized : OptimizedResult | None
        Extracted optical constants after numerical optimization.
    """
    raw: TimeDomainData
    cut: TimeDomainData | None = None
    interpolated: InterpolatedData | None = None
    echoes: EchoAnalysisResult | None = None
    windowed: InterpolatedData | None = None
    thickness: ThicknessResult | None = None
    initial: InitialResult | None = None
    optimized: OptimizedResult | None = None