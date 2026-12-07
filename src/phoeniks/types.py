import csv
import io
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np

from .config import N_AIR, ExtractionConfig
from .io.result_header import (
    FORMAT,
    NOTE,
    RECORD,
    check,
    check_entry,
    exact,
    is_core,
    selecting,
    selecting_span,
    shortest,
    writable,
)
from .io.text import Trace
from .utils.provenance import provenance

# The optional result columns, in the order they are written, with their column label
CSV_COLUMNS = {"alpha": "alpha (1/cm)", "k": "k"}

AMBIENT_NAME = "air"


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
    ref_time_offset, sam_time_offset : float | None
        The shift already added to the time axis in (s), None when none was given.
    ref_given, sam_given : Trace | None
        The traces exactly as given to load(), before the shift and the ordering, with the file
        they came from when they were read from one. What a saved result keeps in raw/.
    """
    ref_time: np.ndarray
    ref_signal: np.ndarray
    sam_time: np.ndarray
    sam_signal: np.ndarray
    ref_time_offset: float | None = None
    sam_time_offset: float | None = None
    ref_given: "Trace | None" = None
    sam_given: "Trace | None" = None


@dataclass(frozen=True)
class AppliedWindow:
    """The window window() applied to the sample trace, in the sample's time.

    Attributes
    ----------
    start : float
        Start of the flat part in (s)
    end : float
        End of the flat part in (s)
    t_rolloff : float
        Length of the roll-off on each side of the flat part in (s)
    source : str | None
        "algorithm" when window() took the echo analysis's suggestion, "user" when it was given
        the flat part.
    """
    start: float
    end: float
    t_rolloff: float
    source: str | None = None

    @property
    def echo_limit(self) -> float:
        """The latest time an echo counts as inside the window, in (s): the middle of the
        roll-off after the flat part, where the window has fallen to half. An echo in the
        roll-off is damped, not removed, so it is neither fully in nor fully out, and half is
        where it stops counting."""
        return self.end + self.t_rolloff / 2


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
    applied_window : AppliedWindow | None
        The window applied to the traces, set on the windowed data only
    max_frequency : float | None
        The max_frequency interpolate() was called with, in (Hz): traces sampled finer were
        resampled to it. None when interpolate() did not resample.
    fft_length : int | None
        The length calculate_fft() transformed the traces at, zero-padded. Set on the windowed
        data only, as the three below.
    noise_from : float | None
        The frequency in (Hz) the noise floor of the band detection was read from up.
    noise_from_default : bool
        Whether noise_from was calculate_fft()'s default, the upper half of the spectrum.
    freq_min : float | None
        The lowest frequency the band could start at, in (Hz). None for no such limit.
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
    applied_window: AppliedWindow | None = None
    max_frequency: float | None = None
    fft_length: int | None = None
    noise_from: float | None = None
    noise_from_default: bool = False
    freq_min: float | None = None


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
    n_range : tuple[float, float] | None
        The index range analyze_echoes() searched echoes for, n_min to n_max.
    max_echoes : int | None
        The most echoes it looked for.
    main_pulse_half_width : float | None
        The half width of the main pulse's mask, in FWHM of the reference pulse.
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
    n_range: tuple[float, float] | None = None
    max_echoes: int | None = None
    main_pulse_half_width: float | None = None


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
    layer_stack : LayerStack | None
        The stack the transfer function was built from, which the result file describes.
        None for a result not computed by optimize_refractive_index.
    reference_stack : LayerStack | None
        The known layers the reference was measured through. None for the ambient medium.
    n_bounds, k_bounds : tuple[float, float] | None
        The bounds n and k were searched in. None for a result not computed by
        optimize_refractive_index.
    freq_step : int | None
        Every freq_step-th frequency of the band was computed, the others are NaN. None for a
        result not computed by optimize_refractive_index.
    model_paths, model_reference_paths : int | None
        How many paths through the layers the transfer function sums, for the sample's stack and
        for the reference stack (None without one).
    amplitude_cutoff, amplitude_frequency, time_cutoff : float | None
        What pruned the paths: a path whose estimated field amplitude at amplitude_frequency (Hz),
        relative to the pulse entering the stack, lies below amplitude_cutoff, or which arrives
        more than time_cutoff (s) after the direct path, is left out. time_cutoff None for no
        limit.
    start_filter_n : float | None
        The index whose fringe period low-pass filtered the start values. None when they were
        not filtered.
    """
    n: np.ndarray
    k: np.ndarray
    alpha: np.ndarray
    n_echoes: int
    error_function: str
    optimization_algorithm: str
    layer_stack: "LayerStack | None" = None
    reference_stack: "LayerStack | None" = None
    n_bounds: tuple[float, float] | None = None
    k_bounds: tuple[float, float] | None = None
    freq_step: int | None = None
    model_paths: int | None = None
    model_reference_paths: int | None = None
    amplitude_cutoff: float | None = None
    amplitude_frequency: float | None = None
    time_cutoff: float | None = None
    start_filter_n: float | None = None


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
    thickness : float | None
        The thickness in (m) the start values were computed for.
    phase_range : tuple[float, float] | None
        The frequencies in (Hz) the phase offset was chosen in. None without phase correction.
    """
    n: np.ndarray
    k: np.ndarray
    alpha: np.ndarray
    phase_offset: int | None = None
    thickness: float | None = None
    phase_range: tuple[float, float] | None = None


class FoundThickness(float):
    """A thickness in (m) that an algorithm found in two measurements, such as a cuvette's gap
    from the empty cuvette against air. It is a number like any other, and a Layer takes it as
    its thickness. A result file then says it was found, how, and from which measurements.

    Attributes
    ----------
    method : str
        How it was found, as the result file states it.
    reference, sample : Trace | None
        The two traces it was found from.
    """

    def __new__(cls, value: float, method: str, reference=None, sample=None):
        found = super().__new__(cls, value)
        found.method, found.reference, found.sample = method, reference, sample
        return found

    def moved_to(self, value: float) -> "FoundThickness":
        """The same finding at value, a few units in the last place away (see writable)."""
        return FoundThickness(value, self.method, self.reference, self.sample)

    def __reduce__(self):
        return (FoundThickness, (float(self), self.method, self.reference, self.sample))


@dataclass
class Material:
    """A material's n and k by increasing frequency, and where they came from.

    Attributes
    ----------
    frequency, n, k : np.ndarray
        Frequency in (Hz), n and k at it.
    source : dict[str, str]
        How a material from the user's own file was read, the source_ keys of its translation.
    file, sha256 : str | None
        The phoeniks file the material was loaded from and the checksum of its bytes, set by
        load_material. data holds those bytes, which a saved result copies into raw/. A result file names a known material by them, so a material without
        them, computed or read from the user's own file, cannot stand in one.
    """
    frequency: np.ndarray
    n: np.ndarray
    k: np.ndarray
    source: dict[str, str] = field(default_factory=dict)
    file: str | None = None
    sha256: str | None = None
    data: bytes = field(default=b"", repr=False)

    def rows(self) -> np.ndarray:
        """Rows of (frequency in Hz, n, k)."""
        return np.column_stack([self.frequency, self.n, self.k])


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
        Material identifier. Layers with identical names share the same n, k. No default: the
        name says which material a layer is, and a Solve fills the layers named after its material.
    thickness : float | None
        Layer thickness in (m). Required for multi-layer stacks.
        For single-layer, None enables automatic thickness extraction.
    material : Literal["solve"] | Material | np.ndarray | THzData
        Optical constants specification:
        - "solve": Unknown material, optimize for n and k (default)
        - Material: A known material per frequency, loaded from its file with
          phoeniks.io.material.load_material. The one form of a known material per frequency a
          result can be saved with, as the file and its checksum come with it.
        - np.ndarray: A known material, constant over frequency as one row [[n, k]], shape (1, 2),
          or per frequency as rows of (frequency in Hz, n, k), shape (M, 3), increasing frequency
        - THzData: n and k from an earlier extraction, at the frequencies it computed them
        Per frequency, n and k are interpolated linearly. Outside the frequencies they are given
        at, the model is NaN: no extrapolation. Rows and an earlier extraction compute, but a
        result computed with them cannot be saved: save the material and load it from its file.
    """
    name: str
    thickness: float | None = None
    material: Literal["solve"] | Material | np.ndarray | "THzData" = "solve"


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
        Refractive index of the ambient medium. Default N_AIR, dry air (see there).
    """
    layers: list[Layer]
    n_ambient: float = N_AIR


_LAYER_KEY = re.compile(r"(reference|sample)_layer([1-9][0-9]*)_\w+")


def _stack_keys(material: str, ambient: str, n_ambient: float, stacks: dict,
                known_files: dict[str, str]) -> tuple[dict, dict]:
    """The layer keys of each role and the known materials, for a result from layer stacks.

    Known materials are numbered as they first appear in the beam, the sample's layers before
    the reference's, the ambient medium last unless a layer already named it."""
    known: dict[str, dict[str, str]] = {}

    def register(name: str, given, where: str) -> None:
        if name == material:
            raise ValueError(f"{where}: {name} is the computed material, its layer has to be solved for")
        if isinstance(given, np.ndarray) and given.shape == (1, 2):
            entry = {"n": repr(float(given[0, 0])), "k": repr(float(given[0, 1]))}
        elif not isinstance(given, Material) or given.sha256 is None:
            # Rows or an earlier extraction from memory: nothing says which file holds them
            raise ValueError(f"{where}: the known material {name} is given per frequency without "
                             "its file. Save it, and load it from its file with load_material.")
        elif name not in known_files:
            raise ValueError(f"{where}: say where {name}'s file {given.file} is kept: known_files="
                             "{name: path from the session folder}.")
        else:
            # The checksum is that of the bytes the material was loaded from
            entry = {"file": known_files[name], "sha256": given.sha256}
        if name in known and known[name] != entry:
            raise ValueError(f"{where}: {name} is known twice, with different values")
        known.setdefault(name, entry)

    layers: dict[str, dict[str, str]] = {"reference": {}, "sample": {}}
    for role in ("sample", "reference"):
        stack = stacks[role]
        for number, layer in enumerate(stack.layers if stack is not None else [], start=1):
            solved = isinstance(layer.material, str) and layer.material == "solve"
            name = material if solved else layer.name
            if not solved:
                register(name, layer.material, f"{role} layer {number}")
            if layer.thickness is None:
                raise ValueError(f"{role} layer {number} has no thickness")
            layers[role] |= {f"{role}_layer{number}_material": name,
                             f"{role}_layer{number}_thickness": exact(layer.thickness, "mm"),
                             f"{role}_layer{number}_thickness_source": "user"}
            if isinstance(layer.thickness, FoundThickness):
                # Found by an algorithm, cuvette_gap for example: it says how
                layers[role] |= {f"{role}_layer{number}_thickness_source": "algorithm",
                                 f"{role}_layer{number}_thickness_method": layer.thickness.method}
    register(ambient, np.array([[n_ambient, 0.0]]), "the ambient medium")
    known_keys: dict[str, str] = {}
    for number, (name, entry) in enumerate(known.items(), start=1):
        known_keys[f"known_material{number}"] = name
        known_keys |= {f"known_material{number}_{field}": value for field, value in entry.items()}
    known_keys["ambient"] = ambient
    return layers, known_keys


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
    warnings: list[str] = field(default_factory=list)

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

    def _stage_settings(self, used: "OptimizedResult | None") -> dict[str, str]:
        """What each stage of the pipeline was called with, as the data recorded it, written
        also at its default: with these and the raw files the result can be derived again."""
        # Who called the pipeline. The GUI says so in header_extra, the numbers do not depend on it
        settings: dict[str, str] = {"interface": "Python"}
        grid = self.windowed.frequency if self.windowed is not None else None
        span = lambda low, high, unit: f"{float(low)!r} to {float(high)!r}{unit}"  # noqa: E731
        if self.cut is not None:
            # The span each trace kept. cut_time() with these bounds keeps exactly these points.
            for role, short in (("reference", "ref"), ("sample", "sam")):
                time = getattr(self.cut, f"{short}_time")
                settings[f"time_cut_{role}"] = span(np.min(time), np.max(time), " s")
        if self.interpolated is not None:
            maximum = self.interpolated.max_frequency
            settings["max_frequency"] = "none" if maximum is None else exact(maximum, "THz")
        echoes = self.echoes
        if echoes is None:
            settings |= {"echo_n_range": "none", "max_echoes": "none",
                         "echo_main_pulse_half_width": "none"}
        elif echoes.n_range is not None:
            settings |= {"echo_n_range": span(*echoes.n_range, ""),
                         "max_echoes": str(int(echoes.max_echoes)),
                         "echo_main_pulse_half_width": repr(float(echoes.main_pulse_half_width))}
        windowed = self.windowed
        if windowed is not None and windowed.fft_length is not None:
            # These two only select frequencies of the grid, so they are written as the
            # shortest number that selects the same ones
            settings |= {"fft_length": str(int(windowed.fft_length)),
                         "noise_from": selecting(windowed.noise_from, grid, "THz", "low"),
                         "noise_from_source": "default" if windowed.noise_from_default else "user",
                         "freq_min": ("none" if windowed.freq_min is None
                                      else selecting(windowed.freq_min, grid, "THz", "low"))}
        initial = self.initial
        if initial is not None and initial.thickness is not None:
            settings["start_thickness"] = exact(initial.thickness, "mm")
            settings["start_phase_range"] = ("none" if initial.phase_range is None
                                             else selecting_span(*initial.phase_range, grid, "THz"))
        if used is not None and used.n_bounds is not None:
            settings["start_filter_n"] = ("none" if used.start_filter_n is None
                                          else repr(float(used.start_filter_n)))
            settings["freq_step"] = str(int(used.freq_step))
        return settings

    def _to_csv(self, path, *, material: str = "material", columns: tuple[str, ...] = ("alpha",),
               full_grid: bool = False, header_extra: dict | None = None,
               known_files: dict[str, str] | None = None,
               notes: dict[str, str] | None = None) -> Path | bytes:
        """Write the result in the valid band as text, how it was computed in a key = value
        header that follows the result file format (see phoeniks.io.result_header). Internal:
        phoeniks.save_result writes results, together with their inputs.

        material names what the columns describe, the material of the sample's layer.
        Frequency and n are always written. columns adds "alpha" (power absorption
        coefficient, 1/cm) and "k", in that order. The rows sit on the adapted grid, every
        step-th computed frequency (see adapted_grid), or on every computed frequency with
        full_grid. Values are written as computed, at repr. With path None, the file's bytes are
        returned instead of written.

        header_extra adds keys of the format the caller knows: reference_ and sample_ keys
        about the input files join the inputs, a <role>_layerK_ key replaces the one written
        here (where a thickness came from, for example), and a record key phoeniks writes, such
        as window_source, joins the settings. A key the format does not have is refused.

        notes are the caller's own words, {"temperature": "19.15 °C"} for example. They are
        written last, as note_temperature = 19.15 °C, and phoeniks never reads them. A name is
        lowercase letters, digits and _, a value one line of text.

        Every value is one line that reads as it is (see phoeniks.io.result_header.check_entry).

        A result from layer stacks (optimize_refractive_index with a layer_stack of several layers
        or a reference_stack) writes each stack's layers. The layers solved for carry material,
        every other layer is a known material under its name. A known material given per
        frequency is a Material loaded from its file with load_material, which carries the
        checksum of the bytes computed with. Where that file is kept in the session folder only
        the caller knows: known_files maps its name to the path from the session folder.
        """
        unknown = set(columns) - set(CSV_COLUMNS)
        if unknown:
            raise ValueError(f"unknown column(s) {sorted(unknown)}, choose from {list(CSV_COLUMNS)}")
        material = material.strip()
        if not material:
            raise ValueError("the material needs a name")
        # The ambient medium, as the extraction was configured
        ambient = self.config.ambient.name if self.config is not None else AMBIENT_NAME
        if material == ambient:
            raise ValueError(f"{ambient} names the ambient medium, choose another name "
                             "for the material")
        stack = self.optimized.layer_stack if self.optimized is not None else None
        reference_stack = self.optimized.reference_stack if self.optimized is not None else None
        stacked = reference_stack is not None or (stack is not None and len(stack.layers) != 1)
        # The index the model was computed with. The name above has to be that medium's
        n_ambient = stack.n_ambient if stack is not None else N_AIR
        named_n = self.config.ambient.n if self.config is not None else N_AIR
        if n_ambient != named_n:
            raise ValueError(f"the ambient medium was computed with n = {n_ambient!r}, but "
                             f"{ambient} has n = {named_n!r}. Name the medium in the data's "
                             f"config, ExtractionConfig(ambient=AmbientConfig(name, n))")
        chosen = [name for name in CSV_COLUMNS if name in columns]
        prov = provenance()

        deps = ", ".join(f"{name} {ver}" for name, ver in prov["dependencies"].items())
        # When the file was written, in UTC, so a file read anywhere names the same moment
        created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        head = {"format": str(FORMAT), "material": material, "engine": prov["summary"],
                "created": created, "dependencies": deps}

        # In mm, the unit calipers read and the GUI asks for. repr is the shortest text that
        # reads back to the same float, so nothing is rounded beyond the unit conversion.
        if stacked:
            layers, known_keys = _stack_keys(material, ambient, n_ambient,
                                             {"reference": reference_stack, "sample": stack},
                                             known_files or {})
        else:
            provided = self.thickness.method == "provided by user"
            layers = {"reference": {}, "sample": {
                "sample_layer1_material": material,
                # The thickness the model was computed with, made writable before it was used
                "sample_layer1_thickness": exact(stack.layers[0].thickness if stack is not None
                                                 else self.thickness_m, "mm"),
                "sample_layer1_thickness_source": "user" if provided else "algorithm"}}
            if not provided:
                layers["sample"]["sample_layer1_thickness_method"] = self.thickness.method
            known_keys = {"known_material1": ambient,
                          "known_material1_n": repr(float(n_ambient)),
                          "known_material1_k": repr(0.0),
                          "ambient": ambient}

        # What the extraction ran with, as the result recorded it, so a file written from a
        # script says it as well as one from the GUI. A result built by hand falls back on
        # the config.
        settings = {}
        o, used = (self.config.optimize if self.config is not None else None), self.optimized
        error_function = used.error_function if used is not None else getattr(o, "error_function", None)
        optimizer = used.optimization_algorithm if used is not None else getattr(o, "optimizer", None)
        bounds = [used.n_bounds if used is not None and used.n_bounds is not None
                  else getattr(o, "n_bounds", None),
                  used.k_bounds if used is not None and used.k_bounds is not None
                  else getattr(o, "k_bounds", None)]
        if error_function is not None:
            settings["error_function"] = error_function
        if optimizer is not None:
            settings["optimizer"] = optimizer
        for key, pair in zip(("n_bounds", "k_bounds"), bounds, strict=True):
            if pair is not None:
                # float(), because the repr of a NumPy scalar is np.float64(...), not a number
                settings[key] = f"{float(pair[0])!r} to {float(pair[1])!r}"
        if used is not None and used.n_echoes is not None:
            # The echoes the transfer function holds: those inside the window
            settings["model_echoes"] = str(int(used.n_echoes))
        if used is not None and used.model_paths is not None:
            # A reader can count its own paths against these
            settings["model_paths"] = str(int(used.model_paths))
            if used.model_reference_paths is not None:
                settings["model_reference_paths"] = str(int(used.model_reference_paths))
            settings["path_amplitude_cutoff"] = repr(float(used.amplitude_cutoff))
            settings["path_amplitude_frequency"] = exact(writable(used.amplitude_frequency, "THz"), "THz")
            if used.time_cutoff is not None:
                settings["path_time_cutoff"] = f"{float(used.time_cutoff)!r} s"
        window_applied = self.windowed.applied_window if self.windowed is not None else None
        if window_applied is not None:
            # The flat part on the sample. The reference's window is the same one shifted by
            # the delay between the two pulses.
            settings |= {"window_start": f"{float(window_applied.start)!r} s",
                         "window_end": f"{float(window_applied.end)!r} s",
                         "window_rolloff": f"{float(window_applied.t_rolloff)!r} s"}
            if window_applied.source is not None:
                settings["window_source"] = window_applied.source
        if self.windowed is not None and self.windowed.freq_range is not None:
            # Written so that it selects the frequencies the extraction ran at
            settings["band"] = selecting_span(*self.windowed.freq_range, self.windowed.frequency, "THz")
        settings |= self._stage_settings(used)

        inputs = {"reference": {}, "sample": {}}
        for key, value in (header_extra or {}).items():
            value = str(value)
            if key.startswith("note_"):
                raise ValueError(f"{key}: notes are given in notes, without note_")
            layer_key = _LAYER_KEY.fullmatch(key)
            if layer_key:
                role, number = layer_key.group(1), layer_key.group(2)
                if f"{role}_layer{number}_material" not in layers[role]:
                    raise ValueError(f"{key}: the {role} has no layer{number}")
                layers[role][key] = value
            elif key.startswith(("reference_", "sample_")):
                inputs[key.split("_", 1)[0]][key] = value
            elif key in head or key in known_keys or is_core(key):
                raise ValueError(f"{key} is written by _to_csv itself")
            else:
                settings[key] = value
        # How far each input's time axis was shifted: as given to load(), else 0 s
        for role, short in (("reference", "ref"), ("sample", "sam")):
            offset = getattr(self.raw, f"{short}_time_offset", None) if self.raw is not None else None
            inputs[role].setdefault(f"{role}_time_offset", f"{float(offset or 0.0)!r} s")
            inputs[role].setdefault(f"{role}_time_offset_source", "default" if offset is None else "user")
        for role, role_layers in layers.items():
            for key in [k for k in role_layers if k.endswith("_thickness_source")]:
                if role_layers[key] != "algorithm":
                    role_layers.pop(key.replace("_source", "_method"), None)
            # A key given in header_extra stands with its layer, in the format's field order
            fields = ("material", "thickness", "thickness_source", "thickness_method",
                      "thickness_file", "thickness_sha256")
            layers[role] = dict(sorted(role_layers.items(), key=lambda item: (
                int(_LAYER_KEY.fullmatch(item[0]).group(2)),
                fields.index(item[0].split("_", 2)[2]) if item[0].split("_", 2)[2] in fields else len(fields))))

        # With freq_step the extraction computed every freq_step-th frequency only. The rows are
        # taken from those, the adapted grid counted in them, so no row is a skipped NaN.
        freq_step = (used.freq_step if used is not None and used.freq_step is not None
                     else self.config.optimize.freq_step if self.config is not None else 1)
        adapted, _ = self.adapted_grid
        per_row = 1 if full_grid else max(1, adapted // freq_step)
        step = freq_step * per_row
        spacing = step * float(self.frequency[1] - self.frequency[0])
        settings |= {"frequency_grid": "full" if full_grid else "adapted",
                     "frequency_grid_spacing": shortest(spacing, "GHz"),
                     "frequency_grid_step": str(step)}
        if "alpha" in chosen:
            settings["alpha"] = "power absorption coefficient, alpha = 4 * pi * f * k / c"
        # In the order the format lists them, whoever gave them
        settings = dict(sorted(settings.items(), key=lambda item: RECORD.index(item[0])
                               if item[0] in RECORD else len(RECORD)))
        # Same layout as the input files, so phoeniks.io.text reads a result back by name
        settings["columns"] = ", ".join(["frequency (THz)", "n"]
                                        + [CSV_COLUMNS[name] for name in chosen])
        note_keys = {f"note_{name}": str(value) for name, value in (notes or {}).items()}
        entries = (head | inputs["reference"] | layers["reference"] | inputs["sample"]
                   | layers["sample"] | known_keys | settings | note_keys)
        for key, value in entries.items():
            problems = check_entry(key, value)
            if key in note_keys and not NOTE.fullmatch(key):
                problems = [f"note {key[5:]!r}: a note's name is lowercase letters, digits and _"]
            if problems:
                raise ValueError(problems[0])
        lines = [f"{key} = {value}" for key, value in entries.items()]
        # header_extra passes what only the caller knows. It cannot add a key or a value the
        # format does not have: the header is checked as phoeniks's own tests check it.
        problems = check("\n".join(f"# {line}" for line in lines), known_only=True)
        if problems:
            raise ValueError("the header does not follow the result file format: " + "; ".join(problems))

        # Trim to the valid band: keep in-band rows (incl. in-band NaN), drop out-of-band
        fr = self.windowed.freq_range
        mask = ((self.frequency >= fr[0]) & (self.frequency <= fr[1])) if fr is not None \
               else np.ones(len(self.frequency), dtype=bool)
        rows = np.flatnonzero(mask)[::freq_step][::per_row]
        values = [self.n] + [getattr(self, name) for name in chosen]
        text = io.StringIO()
        for line in lines:
            text.write(f"# {line}\n")
        writer = csv.writer(text, lineterminator="\n")
        for i in rows:
            # The shortest number that reads back to the computed frequency where one does
            writer.writerow([shortest(self.frequency[i], "THz").split(" ")[0]]
                            + [column[i] for column in values])
        if path is None:
            return text.getvalue().encode("utf-8")
        Path(path).write_bytes(text.getvalue().encode("utf-8"))
        return Path(path)

