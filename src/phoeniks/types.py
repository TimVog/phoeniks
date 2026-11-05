import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np

from .config import ExtractionConfig
from .utils.provenance import provenance

# The optional result columns, in the order they are written, with their column label
CSV_COLUMNS = {"alpha": "alpha (1/cm)", "k": "k"}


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
class QuasiSpaceDebug:
    """What quasi-space looked at, for showing where it found the Fabry-Perot peak.

    Attributes
    ----------
    quasi_time : np.ndarray
        Quasi-space axis in (s), up to 1.5 times the end of the search range
    spectrum : np.ndarray
        Magnitude of the quasi-space transform of the baseline-corrected |H|, over the whole
        quasi_time axis. The peak is detected on this spectrum masked to search.
    search : tuple[float, float]
        Quasi-time range in (s) the peak was searched in, from the n bounds
    peak : float | None
        Quasi-time of the detected peak in (s), None when no peak passed the gates
    """
    quasi_time: np.ndarray
    spectrum: np.ndarray
    search: tuple[float, float]
    peak: float | None


@dataclass
class ThicknessResult:
    """Stores thickness results.

    Attributes
    ----------
    value : float
        Thickness in (m)
    method : str
        Used method to calculate thickness
    trials : list[tuple[float, float]] | None
        Every thickness a local algorithm tried, in order, as (d in (m), cost), for showing
        how it got there. None for a thickness that was not searched.
    debug : QuasiSpaceDebug | None
        The quasi-space spectrum and the peak found in it, from quasi_space. None otherwise.
    reason : str
        Why there is no value, for value nan from refine_single. Empty otherwise.
    members : dict[str, ThicknessResult] | None
        For a median from refine_thickness, the result of each method in it, by name, those
        without a value included. None otherwise.
    """
    value: float
    method: str
    trials: list[tuple[float, float]] | None = None
    debug: QuasiSpaceDebug | None = None
    reason: str = ""
    members: dict[str, "ThicknessResult"] | None = None

@dataclass
class EchoAnalysisDebug:
    """Intermediate data from echo analysis, stored for diagnostic plotting.

    Fields are split into two groups. The slope-walk fields (sam_envelope through
    pulse_width) are always available. The echo-search fields (residual through
    rejected_peaks) are None for thin samples where echoes overlap with the main
    pulse and no search is performed.

    Attributes
    ----------
    sam_envelope : np.ndarray
        Hilbert envelope of the full sample signal (V)
    sam_slope : np.ndarray
        Absolute gradient of the sample envelope (V/sample)
    sam_slope_threshold : float
        Slope threshold used for extent detection (V/sample).
        max(sam_slope_noise_floor, slope_fraction * peak_envelope).
    sam_slope_noise_floor : float
        Noise floor estimate for the slope: 3 * median(sam_slope) (V/sample)
    sam_left_idx : int
        Left boundary index from slope-walk extent detection on sample
    sam_right_idx : int
        Right boundary index from slope-walk extent detection on sample
    ref_margin : float
        Margin derived from reference pulse extent, used for echo tail padding (s)
    pulse_width : float
        Measured FWHM of the reference pulse (s)
    sam_peak_time : float
        Time position of the sample main pulse peak (s)
    delta_time : float
        Time delay between reference and sample main pulse peaks (s)
    residual : np.ndarray | None
        Sample minus scaled and shifted reference in time domain (V).
        Suppresses the main pulse to reveal echoes.
    envelope : np.ndarray | None
        Hilbert envelope of the residual in the echo search region (V)
    time_search : np.ndarray | None
        Time axis for the echo search region (s)
    search_start : float | None
        Start of the echo search window, determined by n_max (s)
    search_end_first : float | None
        End of the first-echo search window, determined by n_min (s)
    search_end_full : float | None
        End of the full search window covering max_echoes (s)
    optimal_time_shift : float | None
        Fitted time shift aligning reference to sample main pulse (s)
    optimal_scale : float | None
        Fitted amplitude scale factor for reference-to-sample alignment (unitless)
    optimal_broadening : float | None
        FWHM of the fitted Gaussian the reference is convolved with to match the sample's main
        pulse (s)
    main_pulse_mask : np.ndarray | None
        Boolean mask excluding the main pulse region during echo search
    expected_spacing : float | None
        Expected time between subsequent echoes, derived from first echo (s)
    rejected_peaks : list | None
        Information about echo candidates that failed validation checks
    noise_floor : float | None
        Median Hilbert envelope of the residual where no signal is expected, the SNR reference
        for every echo (V)
    noise_range : tuple[float, float] | None
        Start and end of the stretch before the main pulse the noise floor was measured on (s).
        None when that stretch was too short and the whole trace was used instead.
    match_time : np.ndarray | None
        Echo times the first echo's template was matched at (s)
    match_score : np.ndarray | None
        Shape score of the first echo's template at match_time, the correlation coefficient
        between template and residual, from -1 to 1
    """
    sam_envelope: np.ndarray
    sam_slope: np.ndarray
    sam_slope_threshold: float
    sam_slope_noise_floor: float
    sam_left_idx: int
    sam_right_idx: int
    ref_margin: float
    pulse_width: float
    sam_peak_time: float
    delta_time: float
    residual: np.ndarray | None = None
    envelope: np.ndarray | None = None
    time_search: np.ndarray | None = None
    search_start: float | None = None
    search_end_first: float | None = None
    search_end_full: float | None = None
    optimal_time_shift: float | None = None
    optimal_scale: float | None = None
    optimal_broadening: float | None = None
    main_pulse_mask: np.ndarray | None = None
    expected_spacing: float | None = None
    rejected_peaks: list | None = None
    noise_floor: float | None = None
    noise_range: tuple[float, float] | None = None
    match_time: np.ndarray | None = None
    match_score: np.ndarray | None = None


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
        Estimated power absorption coefficient in (1/m) at alpha_frequency, from the echo
        amplitude and the broadening of the main pulse against the reference
    alpha_frequency : float | None
        Frequency alpha holds for in (Hz): the main pulse's spectral peak, rounded to 0.1 THz
    debug : EchoAnalysisDebug | None
        Intermediate data for diagnostic plotting. None for thin samples where
        echoes overlap with the main pulse and no search is performed.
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
    alpha_frequency: float | None = None
    debug: EchoAnalysisDebug | None = None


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
    config : ExtractionConfig | None
        Extraction configuration of the process pipeline.
    """
    raw: TimeDomainData
    cut: TimeDomainData | None = None
    interpolated: InterpolatedData | None = None
    echoes: EchoAnalysisResult | None = None
    windowed: InterpolatedData | None = None
    thickness: ThicknessResult | None = None
    initial: InitialResult | None = None
    optimized: OptimizedResult | None = None
    config: ExtractionConfig | None = None

    @property
    def n(self) -> np.ndarray:
        if self.optimized is None:
            raise AttributeError("Data not yet optimized. Run extract() or optimize_refractive_index().")
        return self.optimized.n

    @property
    def k(self) -> np.ndarray:
        if self.optimized is None:
            raise AttributeError("Data not yet optimized. Run extract() or optimize_refractive_index().")
        return self.optimized.k

    @property
    def alpha(self) -> np.ndarray:
        if self.optimized is None:
            raise AttributeError("Data not yet optimized. Run extract() or optimize_refractive_index().")
        return self.optimized.alpha

    @property
    def frequency(self) -> np.ndarray:
        if self.windowed is None or self.windowed.frequency is None:
            raise AttributeError("Data not yet windowed. Run extract() or calculate_fft().")
        return self.windowed.frequency

    @property
    def freq_thz(self) -> np.ndarray:
        return self.frequency / 1e12

    @property
    def freq_range(self) -> tuple[float, float] | None:
        # (lo, hi) in (Hz). The largest contiguous valid band.
        if self.windowed is None:
            raise AttributeError("No frequency band yet. Run extract() or calculate_fft().")
        return self.windowed.freq_range

    @property
    def thickness_m(self) -> float:
        if self.thickness is None:
            raise AttributeError("Thickness not yet determined. Run extract_thickness() or pass thickness to extract().")
        return self.thickness.value


    @property
    def adapted_grid(self) -> tuple[int, float]:
        """(step, spacing in Hz) of the frequency grid at the measurement's own resolution.

        The zero-padded FFT samples the spectrum more densely than the trace resolves. The
        trace's length T sets the resolution 1/T, and step is the largest whole number of
        computed frequencies that fits into it, so every step-th computed frequency spans
        spacing = step * (computed spacing) <= 1/T. The windowed trace keeps the measured
        time axis, so its span is the trace's length.
        """
        if self.windowed is None or self.windowed.frequency is None:
            raise AttributeError("Data not yet windowed. Run extract() or calculate_fft().")
        time, frequency = self.windowed.time, self.windowed.frequency
        computed = frequency[1] - frequency[0]
        step = max(1, int((1.0 / (time[-1] - time[0])) // computed))
        return step, float(step * computed)

    def to_csv(self, path, *, columns: tuple[str, ...] = ("alpha",), full_grid: bool = False,
               header_extra: dict | None = None) -> Path:
        """Write the result in the valid band as text, the settings in a key = value header.

        Frequency and n are always written. columns adds "alpha" (power absorption
        coefficient, 1/cm) and "k", in that order. The rows sit on the adapted grid, every
        step-th computed frequency (see adapted_grid), or on every computed frequency with
        full_grid. Values are written as computed, at repr.
        """
        unknown = set(columns) - set(CSV_COLUMNS)
        if unknown:
            raise ValueError(f"unknown column(s) {sorted(unknown)}, choose from {list(CSV_COLUMNS)}")
        chosen = [name for name in CSV_COLUMNS if name in columns]
        prov = provenance()

        deps = ", ".join(f"{name} {ver}" for name, ver in prov["dependencies"].items())
        # When the file was written, in UTC, so a file read anywhere names the same moment
        created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines = [f"engine = {prov['summary']}", f"created = {created}",
                 f"dependencies = {deps}"]
        if self.config is not None:
            o = self.config.optimize
            lines += [f"error_function = {o.error_function}",
                      f"optimizer = {o.optimizer}",
                      f"n_bounds = {o.n_bounds}",
                      f"k_bounds = {o.k_bounds}"]
        # In mm, the unit calipers read and the GUI asks for. repr is the shortest text that
        # reads back to the same float, so nothing is rounded beyond the unit conversion.
        lines += [f"thickness = {float(self.thickness_m) * 1e3!r} mm",
                  f"thickness_method = {self.thickness.method}"]
        if header_extra is not None:
            lines += [f"{key} = {value}" for key, value in header_extra.items()]
        step, spacing = self.adapted_grid
        if full_grid:
            step, spacing = 1, float(self.frequency[1] - self.frequency[0])
            lines.append(f"frequency_grid = full, {spacing / 1e9!r} GHz")
        else:
            lines.append(f"frequency_grid = adapted, {spacing / 1e9!r} GHz, "
                         f"1 in {step} computed frequencies")
        if "alpha" in chosen:
            lines.append("alpha = power absorption coefficient, alpha = 4 * pi * f * k / c")
        # Same layout as the input files, so phoeniks.io.text reads a result back by name
        lines.append("columns = " + ", ".join(["frequency (THz)", "n"]
                                              + [CSV_COLUMNS[name] for name in chosen]))

        # Trim to the valid band: keep in-band rows (incl. in-band NaN), drop out-of-band
        fr = self.windowed.freq_range
        mask = ((self.frequency >= fr[0]) & (self.frequency <= fr[1])) if fr is not None \
               else np.ones(len(self.frequency), dtype=bool)
        rows = np.flatnonzero(mask)[::step]
        values = [self.freq_thz, self.n] + [getattr(self, name) for name in chosen]
        with open(path, "w", encoding="utf-8", newline="") as fh:
            for line in lines:
                fh.write(f"# {line}\n")
            writer = csv.writer(fh, lineterminator="\n")
            for i in rows:
                writer.writerow([column[i] for column in values])
        return Path(path)

