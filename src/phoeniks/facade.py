import contextlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from numbers import Real

import numpy as np

from .config import ExtractionConfig
from .extraction.optimization import OptimizationConfig, optimize_refractive_index
from .io.loader import load
from .io.material import load_material_bytes
from .io.session import _check_file_names, as_input, check_material
from .io.text import Trace
from .preprocessing.echo_analysis import analyze_echoes
from .preprocessing.freq_data import calculate_fft
from .preprocessing.interpolating import interpolate
from .preprocessing.time_domain import cut_time
from .preprocessing.windowing import window
from .thickness.extraction import extract_thickness
from .thickness.refine import refine_thickness
from .types import Layer, LayerStack, Material, ThicknessResult, THzData
from .utils.analytical import get_initial_refractive_index
from .utils.stage_warnings import stage


def _run_window(data: THzData, cfg: ExtractionConfig) -> THzData:
    w = cfg.window
    if (w.window_start is None) != (w.window_end is None):
        raise ValueError("WindowConfig needs both window_start and window_end, or neither for "
                         "the automatic window.")
    if w.window_start is not None and w.window_end is not None:
        return window(data,
                      auto_detect=False,
                      window_start=w.window_start,
                      window_end=w.window_end,
                      t_rolloff=w.t_rolloff)
    return window(data,
                  auto_detect=w.auto_detect,
                  t_rolloff=w.t_rolloff)

def _apply_bandwidth(data: THzData, cfg: ExtractionConfig) -> None:
    if cfg.bandwidth.freq_range is not None:
        data.windowed.freq_range = cfg.bandwidth.freq_range

def _set_thickness(data: THzData, thickness: float | str | None, cfg: ExtractionConfig) -> THzData:
    # Any real number, NumPy's included. A bool is an int to Python and no thickness.
    if isinstance(thickness, Real) and not isinstance(thickness, (bool, np.bool_)):
        if not np.isfinite(thickness) or thickness <= 0:
            raise ValueError(f"thickness must be a positive length in meters, got {thickness!r}.")
        return replace(data, thickness=ThicknessResult(value=float(thickness), method="provided by user"))
    elif isinstance(thickness, str) and thickness == "auto" and cfg.thickness.method == "refine":
        # As the GUI: the local algorithms from quasi-space's seed, and their median. The index
        # range of the echo search bounds the search.
        try:
            found = refine_thickness(data, seed="quasi_space", n_min=cfg.echo.n_min,
                                     n_max=cfg.echo.n_max, n_ambient=cfg.ambient.n,
                                     quasi_space_options={"min_thickness": cfg.thickness.min_thickness,
                                                          "max_thickness": cfg.thickness.max_thickness})
        except ValueError as exc:
            raise ValueError(f"thickness='auto' found no thickness: {exc}") from exc
        if not np.isfinite(found.thickness.value):
            why = f": {found.thickness.reason}" if found.thickness.reason else ""
            raise ValueError(f"thickness='auto' found no thickness{why}. Give the thickness in meters.")
        return found
    elif isinstance(thickness, str) and thickness == "auto":
        # The index range of the echo search bounds the search, as in the GUI
        options = quasi_space_options(cfg) if cfg.thickness.method == "quasi_space" else {}
        found = extract_thickness(data, method=cfg.thickness.method, **options)
        if not np.isfinite(found.thickness.value):
            why = f": {found.thickness.reason}" if found.thickness.reason else ""
            raise ValueError(f"thickness='auto' found no thickness with "
                             f"{cfg.thickness.method}{why}. Give the thickness in meters.")
        return found
    else:
        raise ValueError(f"thickness must be a positive length in meters or 'auto', "
                         f"got {thickness!r}.")

def _to_opt_config(cfg: ExtractionConfig) -> OptimizationConfig:
    return OptimizationConfig(error_function=cfg.optimize.error_function,
                             optimizer=cfg.optimize.optimizer,
                             n_bounds=cfg.optimize.n_bounds,
                             k_bounds=cfg.optimize.k_bounds,
                             freq_step=cfg.optimize.freq_step)

@dataclass(frozen=True)
class Measurement:
    """One measured trace and what its beam passed through.

    Attributes
    ----------
    trace : Trace | tuple[np.ndarray, np.ndarray]
        (time in (s), signal). phoeniks.io.text.read(path).trace() gives one that carries its
        file, which a saved result then holds in raw/.
    layers : tuple[Layer, ...]
        What the beam passed through besides the ambient medium, in beam order. None for a
        measurement through the ambient medium only, the usual reference. A layer without
        values is a material to be solved, here or by an earlier Solve.
    time_offset : float | None
        Added to the trace's time axis in (s), when the time zero moved, see phoeniks.load.
    cut : tuple[float | None, float | None]
        The part of the trace kept, (start, stop) in (s), see phoeniks.cut_time. Default all.
    name : str | None
        The trace's name in a saved result's raw/, needed for a trace given as arrays. One read
        from a file keeps its file's name.
    """
    trace: Trace | tuple
    layers: tuple[Layer, ...] = ()
    time_offset: float | None = None
    cut: tuple[float | None, float | None] = (None, None)
    name: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "layers", tuple(self.layers or ()))


@dataclass(frozen=True)
class Solve:
    """One material, solved from the transfer function of two measurements, sample over
    reference. The layers named after the material are the ones solved. Every other layer has
    values, or is a material an earlier Solve of the same extract() solved.

    Attributes
    ----------
    material : str
        What is solved: the name of the layers it fills. One result file is written per material.
    reference, sample : Measurement | Trace | tuple
        The two measurements. A bare trace is a measurement through the ambient medium only.
    config : ExtractionConfig | None
        Every setting of the computation. Default None uses ExtractionConfig().
    notes : dict[str, str] | None
        The person's own words for the material's result file, {"temperature": "19.15 °C"}
        for example, written as note_temperature. phoeniks never reads them.
    """
    material: str
    reference: Measurement | Trace | tuple
    sample: Measurement | Trace | tuple
    config: ExtractionConfig | None = None
    notes: dict[str, str] | None = None

    def __post_init__(self):
        # The name also names the result file: refused here rather than after the computation
        check_material(self.material)
        ambient = (self.config or ExtractionConfig()).ambient
        if self.material == ambient.name:
            raise ValueError(f"{self.material} names the ambient medium, whose n the configuration "
                             "gives. Choose another name for the material.")
        for role in ("reference", "sample"):
            value = getattr(self, role)
            if not isinstance(value, Measurement):
                object.__setattr__(self, role, Measurement(value))


class Result:
    """What extract() computed: for each material solved, in the order solved, its THzData.

    With one material the result answers as its THzData does: result.n, result.alpha,
    result.frequency and every other field. With several, take one by name: result["water"].n.
    """

    def __init__(self, solves: tuple[Solve, ...], data: dict[str, THzData], files: dict[str, bytes]):
        object.__setattr__(self, "solves", tuple(solves))
        object.__setattr__(self, "_data", dict(data))
        # The result files a later Solve read, as the bytes it read. save_result writes these.
        object.__setattr__(self, "files", dict(files))

    @property
    def materials(self) -> list[str]:
        return list(self._data)

    def __getitem__(self, material: str) -> THzData:
        if material not in self._data:
            raise KeyError(f"no material {material!r} in this result, it holds {', '.join(self._data)}")
        return self._data[material]

    def _one(self, name: str) -> THzData:
        data = self.__dict__.get("_data", {})
        if len(data) != 1:
            names = list(data)
            raise AttributeError(f"this result holds {', '.join(names)}: take one by name, "
                                 f"result[{names[-1]!r}].{name}")
        return next(iter(data.values()))

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self._one(name), name)

    def __setattr__(self, name: str, value) -> None:
        # What was computed stays as it was computed: another setting is another extract()
        raise AttributeError(f"a Result stays as extract() computed it, {name} is not set on it. "
                             "Compute again with other settings.")

    def __repr__(self) -> str:
        return f"Result({', '.join(self._data)})"


def _material_name(sample: Measurement) -> str:
    """As the GUI names it: the sample file's material line, else its file name, else
    "material"."""
    origin = getattr(sample.trace, "origin", None)
    if origin is None:
        return "material"
    if origin.material:
        return origin.material
    stem = origin.file.rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    return stem or "material"


def _known_layers(solve: Solve, known: dict[str, Material]) -> tuple[list[Layer], list[Layer]]:
    """The sample's and the reference's layers, the solved ones marked, every other one with
    values: its own, those of a material an earlier Solve solved, or, for a layer named like the
    ambient medium (the air in an empty cuvette's gap), the ambient's."""
    ambient = (solve.config or ExtractionConfig()).ambient

    def resolve(layer: Layer, role: str) -> Layer:
        unknown = isinstance(layer.material, str) and layer.material == "solve"
        if layer.name == solve.material:
            if not unknown:
                raise ValueError(f"{role}: {layer.name} is solved here, its layer takes no values.")
            if role == "reference":
                raise ValueError(f"{solve.material} is solved here, so it cannot be a layer of the "
                                 "reference: a reference holds known layers only.")
            return layer
        if layer.name == ambient.name and not unknown:
            # The ambient's own values only: other ones would contradict it in the result file
            values = layer.material
            if not (isinstance(values, np.ndarray) and values.shape == (1, 2)
                    and np.array_equal(values, [[ambient.n, 0.0]])):
                raise ValueError(f"{role}: {layer.name} names the ambient medium, n = {ambient.n!r} "
                                 "and k = 0, and its layer gives other values. Name the layer "
                                 "otherwise, or the ambient: ExtractionConfig(ambient=AmbientConfig("
                                 "name, n)).")
            return layer
        if not unknown:
            return layer
        if layer.name == ambient.name and layer.name not in known:
            return replace(layer, material=np.array([[ambient.n, 0.0]]))
        if layer.name not in known:
            raise ValueError(f"{role}: {layer.name} is not known. Give its values, or solve it "
                             "in a Solve before this one.")
        return replace(layer, material=known[layer.name])
    sample = [resolve(layer, "sample") for layer in solve.sample.layers]
    reference = [resolve(layer, "reference") for layer in solve.reference.layers]
    if not any(layer.name == solve.material for layer in sample):
        raise ValueError(f"no layer of the sample is called {solve.material}, nothing to solve.")
    return sample, reference


def prepare_traces(reference: Measurement, sample: Measurement,
                   config: ExtractionConfig | None = None) -> THzData:
    """Two measurements on one time grid: load, cut, interpolate. The grid resolves
    config.bandwidth.grid_max_frequency(), see BandwidthConfig. The first step of prepare(),
    and the GUI's preprocessing."""
    cfg = config if config is not None else ExtractionConfig()
    reference, sample = (value if isinstance(value, Measurement) else Measurement(value)
                         for value in (reference, sample))
    data = load(reference.trace, sample.trace, reference_time_offset=reference.time_offset,
                sample_time_offset=sample.time_offset)
    data = cut_time(data, start_ref=reference.cut[0], stop_ref=reference.cut[1],
                    start_sam=sample.cut[0], stop_sam=sample.cut[1])
    return interpolate(data, max_frequency=cfg.bandwidth.grid_max_frequency())


def find_echoes(data: THzData, config: ExtractionConfig | None = None) -> THzData:
    """The echo analysis with config's settings, on traces prepare_traces() put on one grid."""
    cfg = config if config is not None else ExtractionConfig()
    return analyze_echoes(data,
                          n_min=cfg.echo.n_min,
                          n_max=cfg.echo.n_max,
                          max_echoes=cfg.echo.max_echoes,
                          main_pulse_half_width=cfg.echo.main_pulse_half_width,
                          n_ambient=cfg.ambient.n)


def prepare_spectrum(data: THzData, config: ExtractionConfig | None = None,
                     report: Callable[[str], None] | None = None) -> THzData:
    """Window, Fourier transform and band with config's settings. The window is config's, else
    the one the echo analysis suggested. report, when given, is called with "windowing" and
    "transforming" as each starts."""
    cfg = config if config is not None else ExtractionConfig()
    if report is not None:
        report("windowing")
    data = _run_window(data, cfg)
    if report is not None:
        report("transforming")
    data = calculate_fft(data, noise_start=cfg.bandwidth.noise_start,
                         freq_min=cfg.bandwidth.freq_min)
    _apply_bandwidth(data, cfg)
    return data


def solve_slab(data: THzData, config: ExtractionConfig | None = None,
               report: Callable[[str], None] | None = None,
               on_frequency: Callable[[int, int, float, float, float], None] | None = None) -> THzData:
    """n and k of a single slab at data.thickness: the initial guess, then the optimizer, with
    config's settings. report, when given, is called with "initial guess" and "optimizing n and
    k" as each starts, on_frequency goes to optimize_refractive_index."""
    cfg = config if config is not None else ExtractionConfig()
    if report is not None:
        report("initial guess")
    data = get_initial_refractive_index(data, n_ambient=cfg.ambient.n)
    if report is not None:
        report("optimizing n and k")
    return optimize_refractive_index(data, config=_to_opt_config(cfg), on_frequency=on_frequency,
                                     n_ambient=cfg.ambient.n)


def quasi_space_options(config: ExtractionConfig) -> dict:
    """The arguments quasi-space takes from config: the echo search's index range bounds its
    search, as in every thickness step, ThicknessConfig narrows it."""
    return {"n_min": config.echo.n_min, "n_max": config.echo.n_max,
            "n_ambient": config.ambient.n,
            "min_thickness": config.thickness.min_thickness,
            "max_thickness": config.thickness.max_thickness}


def prepare(reference: Measurement, sample: Measurement, config: ExtractionConfig | None = None,
            echoes: bool = True) -> THzData:
    """Two measurements through the pipeline up to the transfer function and its band: load, cut,
    interpolate, echo analysis, window, Fourier transform. What extract() and cuvette_gap() run
    before they solve, and the GUI step by step. echoes=False leaves out the echo analysis, for
    a window given in config and a search that does not time echoes, as cuvette_gap's: it reads
    |H| alone."""
    cfg = config if config is not None else ExtractionConfig()
    data = prepare_traces(reference, sample, cfg)
    if echoes:
        data = find_echoes(data, cfg)
    return prepare_spectrum(data, cfg)


@stage(name="extract")
def _run(solve: Solve, known: dict[str, Material]) -> THzData:
    """The THzData of one Solve: the pipeline from load() to the n, k extraction."""
    cfg = solve.config if solve.config is not None else ExtractionConfig()
    sample_layers, reference_layers = _known_layers(solve, known)
    data = prepare(solve.reference, solve.sample, cfg)

    if len(sample_layers) == 1 and not reference_layers:
        # A single slab: its thickness given, or found by config.thickness ("auto")
        thickness = sample_layers[0].thickness
        data = _set_thickness(data, "auto" if thickness is None else thickness, cfg)
        data = solve_slab(data, cfg)
    else:
        for layer in sample_layers + reference_layers:
            if layer.thickness is None:
                raise ValueError(f"layer {layer.name} has no thickness: in a stack every layer needs "
                                 "one. A single slab can find its own.")
        # The start values for the material's whole thickness in the sample
        start = sum(layer.thickness for layer in sample_layers if layer.name == solve.material)
        data = replace(data, thickness=ThicknessResult(value=start, method="start values"))
        data = get_initial_refractive_index(data, n_ambient=cfg.ambient.n)
        data = optimize_refractive_index(
            data, layer_stack=LayerStack(sample_layers, n_ambient=cfg.ambient.n),
            reference_stack=LayerStack(reference_layers, n_ambient=cfg.ambient.n) if reference_layers else None,
            max_echoes=cfg.echo.max_echoes, config=_to_opt_config(cfg), n_ambient=cfg.ambient.n)
    data.config = cfg
    return data


def extract(*solves, thickness: float | str | None = None, material: str | None = None,
            config: ExtractionConfig | None = None, notes: dict[str, str] | None = None,
            reference=None, sample=None) -> Result:
    """The refractive index and absorption of one or more materials.

    Short form, for a single slab: extract(reference, sample, thickness=..., material=...).
    reference and sample are traces, each (time in (s), signal), for example
    phoeniks.io.text.read(path).trace(), or Measurements of them for a name, time offset or cut. thickness is the slab's in (m), or "auto" to find it with
    config.thickness.method. material names the slab's material; default the sample file's
    material line, else its file name, else "material". notes are the person's own words for the
    result file, see Solve.

    General form: extract(Solve(...), Solve(...), ...). Each Solve names one material and the two
    measurements it is solved from, see Solve and Measurement. They run in the order given, and a
    material solved earlier is known to the later ones: it is written as a result file on the
    full grid, and read back from those bytes, so a saved result derives again bit for bit. A
    cuvette is two Solves: its windows from the empty cuvette against air, then the liquid from
    the filled cuvette against the empty one.

    Save the result with phoeniks.save_result: one zip with the inputs and every result file,
    from which anyone can derive the result again. result.n and result.alpha are there to plot.

    Returns
    -------
    Result
        One THzData per material. With one, the result answers as that THzData:
        result.n, result.alpha, result.k, result.frequency, result.thickness.
    """
    if reference is not None or sample is not None:
        solves = (reference, sample, *solves)
    if solves and not all(isinstance(solve, Solve) for solve in solves):
        if len(solves) != 2 or any(isinstance(solve, Solve) for solve in solves):
            raise ValueError("extract() takes Solves, or a reference and a sample trace with "
                             "thickness= for a single slab.")
        if thickness is None:
            raise ValueError("a single slab needs thickness=, in (m), or 'auto' to find it.")
        # A trace, or a Measurement for its name, time offset or cut
        reference_given, sample_given = (value if isinstance(value, Measurement) else Measurement(value)
                                         for value in solves)
        if sample_given.layers:
            raise ValueError("the short form is a single slab, its layer comes from thickness=. "
                             "For layers, use Solve.")
        name = material or _material_name(sample_given)
        if isinstance(thickness, str) and thickness != "auto":
            raise ValueError(f"thickness must be a positive length in meters or 'auto', "
                             f"got {thickness!r}.")
        slab = Layer(name, None if isinstance(thickness, str) else thickness)
        solves = (Solve(name, reference_given, replace(sample_given, layers=(slab,)), config, notes),)
    elif thickness is not None or material is not None or config is not None or notes is not None:
        raise ValueError("thickness=, material=, config= and notes= belong to the short form. With "
                         "Solves, each Solve takes its own.")
    else:
        # reference and sample name the measurements of a single slab. With Solves a measurement
        # is one of several, the empty cuvette say, and a trace given as arrays names itself
        for solve in solves:
            for role in ("reference", "sample"):
                measurement = getattr(solve, role)
                if getattr(measurement.trace, "origin", None) is None and measurement.name is None:
                    raise ValueError(f"{solve.material}: its {role} is given as arrays without a name. "
                                     "With Solves, name each such trace, Measurement(trace, name=...), "
                                     "for the file the saved result keeps it in.")
    if not solves:
        raise ValueError("nothing to extract: give Solves, or a reference and a sample trace.")

    names = [solve.material for solve in solves]
    if len(set(names)) != len(names):
        raise ValueError(f"a material is solved once per extract(), got {names}")
    _check_file_names(names)
    # Which materials a later Solve reads: those are written now, on the full grid
    read_later = {layer.name for solve in solves[1:]
                  for layer in (*solve.sample.layers, *solve.reference.layers)
                  if layer.name in names and layer.name != solve.material}
    known: dict[str, Material] = {}
    data: dict[str, THzData] = {}
    files: dict[str, bytes] = {}
    for solve in solves:
        result = _run(solve, known)
        data[solve.material] = result
        if solve.material in read_later:
            if any(isinstance(layer.material, Material) and layer.material.file in files
                   for layer in result.optimized.layer_stack.layers):
                raise ValueError(f"{solve.material} uses a material solved in this extract(), and a "
                                 "later Solve uses it in turn. Chains of three are not supported yet.")
            # Its file names the inputs as a session will keep them, where it can already
            inputs = {}
            for role in ("reference", "sample"):
                measurement = getattr(solve, role)
                # Unnamed arrays: save_result says what to do, should it come to that
                with contextlib.suppress(ValueError):
                    inputs |= as_input(measurement.trace, measurement.name, role).keys(role)
            content = result._to_csv(None, material=solve.material, columns=("alpha", "k"),
                                    full_grid=True, header_extra=inputs, notes=solve.notes)
            name = f"{solve.material}.csv"
            files[name] = content
            known[solve.material] = load_material_bytes(content, name)
    return Result(tuple(solves), data, files)
